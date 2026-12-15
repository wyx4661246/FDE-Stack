import json
import os
import uuid
from typing import Any, Dict, List, Optional

import httpx

from .database import get_conn, now_iso, rows_to_list
from .llm_client import embed_texts, resolve_embed_config
from .resilience import CB_QDRANT

ACL_RANK = {"L1": 1, "L2": 2, "L3": 3, "L4": 4}
QDRANT_URL = os.getenv("AETHER_QDRANT_URL", "").strip().rstrip("/")
KB_COLLECTION = os.getenv("AETHER_QDRANT_COLLECTION", "aether_kb_chunks")
WIKI_COLLECTION = os.getenv("AETHER_WIKI_COLLECTION", "aether_wiki_pages")
_NS = uuid.UUID("a37e2026-0001-4000-8000-ae7e2d000001")


def qdrant_enabled() -> bool:
    return bool(QDRANT_URL and resolve_embed_config()["api_key"])


def _chunk_text(text: str, max_chars: int = 420) -> List[str]:
    paras = [p.strip() for p in text.split("\n") if p.strip()]
    chunks: List[str] = []
    buf = ""
    for p in paras:
        if len(buf) + len(p) + 1 <= max_chars:
            buf = f"{buf}\n{p}".strip()
        else:
            if buf:
                chunks.append(buf)
            buf = p[:max_chars]
    if buf:
        chunks.append(buf)
    return chunks or [text[:max_chars]]


def _point_uuid(key: str) -> str:
    return str(uuid.uuid5(_NS, key))


async def ensure_collections() -> bool:
    if not qdrant_enabled():
        return False
    dim = resolve_embed_config()["dim"]
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            for col in (KB_COLLECTION, WIKI_COLLECTION):
                r = await client.get(f"{QDRANT_URL}/collections/{col}")
                if r.status_code == 404:
                    cr = await client.put(
                        f"{QDRANT_URL}/collections/{col}",
                        json={"vectors": {"size": dim, "distance": "Cosine"}},
                    )
                    cr.raise_for_status()
                # Create payload indexes for fast pre-retrieval filtering
                for field, schema in (("status", "keyword"), ("acl_rank", "integer"), ("doc_id", "keyword")):
                    await client.put(
                        f"{QDRANT_URL}/collections/{col}/index",
                        json={"field_name": field, "field_schema": schema},
                    )
        return True
    except Exception:
        return False


def _build_wiki_markdown(doc: Dict[str, Any]) -> str:
    """Compiles a clean structured LLM-Wiki entry from an authoritative KB document."""
    conflict_note = ""
    if doc["status"] == "SUPERSEDED":
        conflict_note = f"已废止：被 {doc.get('superseded_by') or '新版本'} 替代，检索前已物理隔离。"
    elif doc["doc_code"] == "DOC-POL-2026-03":
        conflict_note = "已替代 2023 旧规（DOC-POL-2023-14 ¥600/晚 → 现行 ¥450/晚）。"
    elif doc["doc_code"] == "DOC-PRC-2026-08":
        conflict_note = "跨页合并表头已结构化还原，L4 底价列强制按身份脱敏。"

    lines = [
        f"# {doc['title']} ({doc['doc_code']})",
        f"- 分类：{doc['category']} | 生效日：{doc['effective_date']} | 密级：{doc['acl_level']} | 状态：{doc['status']}",
        f"- 核心摘要：{doc.get('summary') or doc['raw_content'][:180]}",
    ]
    if conflict_note:
        lines.append(f"- 版本与冲突治理：{conflict_note}")
    lines.append(f"\n## 原文要点\n{doc['raw_content'][:900]}")
    return "\n".join(lines), conflict_note


async def index_document_to_qdrant_and_wiki(doc: Dict[str, Any]) -> Dict[str, Any]:
    """
    Indexes a KB document into:
    1) PostgreSQL/SQLite `wiki_pages` table
    2) Isolated Qdrant `aether_kb_chunks` (chunk vectors with status & acl_rank metadata)
    3) Isolated Qdrant `aether_wiki_pages` (compiled Wiki summary vector)
    """
    compiled_md, conflict_note = _build_wiki_markdown(doc)
    wiki_id = f"wiki-{doc['id']}"
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO wiki_pages(id, doc_id, doc_code, title, category, acl_level, status, compiled_md, conflict_note, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title, category=excluded.category, acl_level=excluded.acl_level,
                status=excluded.status, compiled_md=excluded.compiled_md, conflict_note=excluded.conflict_note,
                updated_at=excluded.updated_at
            """,
            (
                wiki_id,
                doc["id"],
                doc["doc_code"],
                doc["title"],
                doc["category"],
                doc["acl_level"],
                doc["status"],
                compiled_md,
                conflict_note,
                now_iso(),
            ),
        )

    if not qdrant_enabled():
        return {"qdrant_indexed": False, "chunks": 0, "wiki_id": wiki_id}

    chunks = _chunk_text(f"{doc['title']}\n{doc.get('summary','')}\n{doc['raw_content']}")
    texts_to_embed = chunks + [compiled_md[:1200]]
    vecs = await embed_texts(texts_to_embed)
    if not vecs or len(vecs) != len(texts_to_embed):
        return {"qdrant_indexed": False, "chunks": 0, "wiki_id": wiki_id}

    acl_rank = ACL_RANK.get(doc["acl_level"], 2)
    chunk_points = []
    for i, (ch, vec) in enumerate(zip(chunks, vecs[:-1])):
        chunk_points.append(
            {
                "id": _point_uuid(f"chunk:{doc['id']}:{i}"),
                "vector": vec,
                "payload": {
                    "doc_id": doc["id"],
                    "doc_code": doc["doc_code"],
                    "title": doc["title"],
                    "category": doc["category"],
                    "doc_type": doc["doc_type"],
                    "status": doc["status"],
                    "acl_level": doc["acl_level"],
                    "acl_rank": acl_rank,
                    "effective_date": doc["effective_date"],
                    "location": f"Qdrant Chunk #{i + 1}",
                    "text": ch,
                },
            }
        )

    wiki_point = {
        "id": _point_uuid(f"wiki:{doc['id']}"),
        "vector": vecs[-1],
        "payload": {
            "wiki_id": wiki_id,
            "doc_id": doc["id"],
            "doc_code": doc["doc_code"],
            "title": doc["title"],
            "category": doc["category"],
            "status": doc["status"],
            "acl_level": doc["acl_level"],
            "acl_rank": acl_rank,
            "conflict_note": conflict_note,
            "text": compiled_md[:1000],
        },
    }

    try:
        async with httpx.AsyncClient(timeout=12.0) as client:
            r1 = await client.put(
                f"{QDRANT_URL}/collections/{KB_COLLECTION}/points?wait=true",
                json={"points": chunk_points},
            )
            r1.raise_for_status()
            r2 = await client.put(
                f"{QDRANT_URL}/collections/{WIKI_COLLECTION}/points?wait=true",
                json={"points": [wiki_point]},
            )
            r2.raise_for_status()
        return {"qdrant_indexed": True, "chunks": len(chunk_points), "wiki_id": wiki_id}
    except Exception:
        return {"qdrant_indexed": False, "chunks": 0, "wiki_id": wiki_id}


async def sync_all_documents_to_qdrant() -> Dict[str, Any]:
    """Ensures isolated Qdrant collections exist and syncs core enterprise KB documents + Wiki pages."""
    with get_conn() as conn:
        docs = rows_to_list(
            conn.execute(
                "SELECT * FROM kb_documents WHERE doc_type != 'opensource_corpus' ORDER BY created_at DESC"
            ).fetchall()
        )
        os_docs = rows_to_list(
            conn.execute(
                "SELECT * FROM kb_documents WHERE doc_type = 'opensource_corpus' ORDER BY created_at DESC LIMIT 4"
            ).fetchall()
        )
    target_docs = docs + os_docs

    ok = await ensure_collections()
    indexed_docs = 0
    total_chunks = 0
    for d in target_docs:
        res = await index_document_to_qdrant_and_wiki(d)
        if res.get("qdrant_indexed"):
            indexed_docs += 1
            total_chunks += res.get("chunks", 0)
            with get_conn() as conn:
                conn.execute("UPDATE kb_chunks SET qdrant_synced = 1 WHERE doc_id = ?", (d["id"],))
    return {
        "qdrant_enabled": qdrant_enabled(),
        "collections_ready": ok,
        "docs_total": len(target_docs),
        "docs_indexed": indexed_docs,
        "chunks_indexed": total_chunks,
    }


async def update_doc_lifecycle_in_qdrant(doc_id: str, status: Optional[str], acl_level: Optional[str]) -> bool:
    """Real-time metadata sync to Qdrant + wiki_pages when admin toggles ACTIVE/SUPERSEDED or L1..L4."""
    updates: Dict[str, Any] = {}
    if status:
        updates["status"] = status
    if acl_level:
        updates["acl_level"] = acl_level
        updates["acl_rank"] = ACL_RANK.get(acl_level, 2)

    if updates:
        with get_conn() as conn:
            if status and acl_level:
                conn.execute(
                    "UPDATE wiki_pages SET status = ?, acl_level = ?, updated_at = ? WHERE doc_id = ?",
                    (status, acl_level, now_iso(), doc_id),
                )
                conn.execute(
                    "UPDATE kb_chunks SET status = ?, acl_level = ? WHERE doc_id = ?",
                    (status, acl_level, doc_id),
                )
            elif status:
                conn.execute(
                    "UPDATE wiki_pages SET status = ?, updated_at = ? WHERE doc_id = ?",
                    (status, now_iso(), doc_id),
                )
                conn.execute(
                    "UPDATE kb_chunks SET status = ? WHERE doc_id = ?",
                    (status, doc_id),
                )
            elif acl_level:
                conn.execute(
                    "UPDATE wiki_pages SET acl_level = ?, updated_at = ? WHERE doc_id = ?",
                    (acl_level, now_iso(), doc_id),
                )
                conn.execute(
                    "UPDATE kb_chunks SET acl_level = ? WHERE doc_id = ?",
                    (acl_level, doc_id),
                )

    if not qdrant_enabled() or not updates:
        return False

    flt = {"must": [{"key": "doc_id", "match": {"value": doc_id}}]}
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            for col in (KB_COLLECTION, WIKI_COLLECTION):
                await client.post(
                    f"{QDRANT_URL}/collections/{col}/points/payload?wait=true",
                    json={"payload": updates, "filter": flt},
                )
        return True
    except Exception:
        return False


async def search_qdrant(
    query: str,
    user_rank: int,
    collection: str = KB_COLLECTION,
    limit: int = 3,
    active_only: bool = True,
) -> List[Dict[str, Any]]:
    """
    Executes REAL Qdrant Cosine Vector Search with native Pre-Retrieval RBAC + Lifecycle filters!
    """
    if not qdrant_enabled():
        return []
    ok_q, _ = CB_QDRANT.allow_request()
    if not ok_q:
        return []
    vecs = await embed_texts([query])
    if not vecs:
        return []
    must: List[Dict[str, Any]] = [{"key": "acl_rank", "range": {"lte": user_rank}}]
    if active_only:
        must.append({"key": "status", "match": {"value": "ACTIVE"}})
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.post(
                f"{QDRANT_URL}/collections/{collection}/points/search",
                json={
                    "vector": vecs[0],
                    "limit": limit,
                    "with_payload": True,
                    "filter": {"must": must},
                },
            )
            resp.raise_for_status()
            CB_QDRANT.record_success()
            hits = resp.json().get("result", [])
            return [
                {
                    "score": round(float(h.get("score", 0.0)), 4),
                    **(h.get("payload") or {}),
                }
                for h in hits
            ]
    except Exception as exc:
        CB_QDRANT.record_failure(type(exc).__name__)
        return []


async def get_qdrant_status() -> Dict[str, Any]:
    if not QDRANT_URL:
        return {"connected": False, "url": "", "kb_points": 0, "wiki_points": 0}
    try:
        async with httpx.AsyncClient(timeout=4.0) as client:
            kb_r = await client.get(f"{QDRANT_URL}/collections/{KB_COLLECTION}")
            wk_r = await client.get(f"{QDRANT_URL}/collections/{WIKI_COLLECTION}")
            kb_pts = kb_r.json().get("result", {}).get("points_count", 0) if kb_r.status_code == 200 else 0
            wk_pts = wk_r.json().get("result", {}).get("points_count", 0) if wk_r.status_code == 200 else 0
            return {
                "connected": kb_r.status_code == 200,
                "url": QDRANT_URL,
                "kb_collection": KB_COLLECTION,
                "wiki_collection": WIKI_COLLECTION,
                "kb_points": kb_pts,
                "wiki_points": wk_pts,
                "embed_model": resolve_embed_config()["model"],
            }
    except Exception as exc:
        return {"connected": False, "error": type(exc).__name__, "kb_points": 0, "wiki_points": 0}
