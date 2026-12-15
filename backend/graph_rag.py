import json
import re
import time
from typing import Any, Dict, List, Optional, Set, Tuple

from .database import get_conn, is_pg, rows_to_list

ACL_RANK = {"L1": 1, "L2": 2, "L3": 3, "L4": 4}

REL_LABELS = {
    "HAS_MANUAL": "配套说明书",
    "HAS_COMPONENT": "核心部件",
    "TRIGGERS_FAULT": "关联故障码",
    "CAUSED_BY": "根因部件",
    "FIXED_BY_SOP": "排查 SOP",
    "REPLACED_BY_PART": "替换备件",
    "COVERED_BY_POLICY": "适用质保/规范",
    "ORDERED_MODEL": "采购机型",
    "APPLIED_IN": "适用行业工艺",
    "SUPERSEDES": "版本替代废止",
}

ENTITY_TYPE_LABELS = {
    "Product": "设备型号",
    "Component": "核心部件",
    "FaultCode": "故障代码",
    "SparePart": "原厂备件",
    "Manual": "技术说明书",
    "Policy": "制度/质保",
    "Order": "ERP 订单",
    "IndustryApp": "行业工艺",
    "ConfidentialDoc": "绝密文档(L4)",
}

COMPONENT_KEYWORDS = [
    (["igbt", "功率模块", "逆变模块", "驱动板"], "COMP-IGBT-450A"),
    (["散热", "风机", "风扇", "过温"], "COMP-FAN-HD"),
    (["主控板", "控制板", "主板"], "COMP-MCU-V4"),
    (["电容", "母线电容", "电解电容"], "COMP-CAP-BUS"),
    (["霍尔", "电流传感器"], "COMP-HALL-CUR"),
    (["编码器", "23位", "电池"], "COMP-ENC-23BIT"),
    (["ethercat", "总线子卡", "同步丢帧"], "COMP-ECAT-PHY"),
    (["电抗器"], "COMP-DC-CHOKE"),
    (["预充", "缓冲继电器", "接触器"], "COMP-RLY-SOFT"),
    (["24v电源", "开关电源"], "COMP-PSU-24V"),
    (["5g", "通信模组", "sim"], "COMP-MODEM-5G"),
]


def _allowed_acls(role_level: str) -> List[str]:
    rank = ACL_RANK.get(role_level, 1)
    return [lvl for lvl, r in ACL_RANK.items() if r <= rank]


def build_search_tokens(text: str) -> str:
    """
    Deterministic tokenizer for BOTH PostgreSQL GIN `to_tsvector('simple', ...)` and SQLite FTS5 `unicode61`:
    - Normalizes hyphens/dots inside engineering identifiers (INV-75K-PRO -> inv_75k_pro, P02.11 -> p02_11)
    - Emits exact ASCII/numeric tokens + CJK 2-char bigrams for high-precision Chinese inverted indexing.
    """
    if not text:
        return ""
    low = text.lower()
    raw_codes = re.findall(r"[a-z]{1,6}[-_.][a-z0-9\-_.]+|[a-z]\d{2}(?:\.\d{2})?|0x[0-9a-f]+", low)
    norm_codes = [re.sub(r"[^a-z0-9]+", "_", c).strip("_") for c in raw_codes if len(c) >= 2]
    words = re.findall(r"[a-z0-9]{2,}", low)
    # Also catch decimal numbers like 18.0 -> 18_0
    decs = [m.replace(".", "_") for m in re.findall(r"\d+\.\d+", low)]
    cjk = re.findall(r"[\u4e00-\u9fff]", low)
    bigrams = [cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)]
    tokens = list(dict.fromkeys(norm_codes + words + decs + bigrams))
    return " ".join(tokens[:220])


def _extract_query_index_terms(query: str) -> List[str]:
    low = query.lower()
    raw_codes = re.findall(r"[a-z]{1,6}[-_.][a-z0-9\-_.]+|[a-z]\d{2}(?:\.\d{2})?|0x[0-9a-f]+", low)
    norm_codes = [re.sub(r"[^a-z0-9]+", "_", c).strip("_") for c in raw_codes if len(c) >= 2]
    # Also catch E01..E32 inside Chinese strings without spaces
    faults = re.findall(r"e(?:0[1-9]|[12]\d|3[0-2])", low)
    words = [w for w in re.findall(r"[a-z0-9]{2,}", low) if w not in ("the", "and", "for")]
    decs = [m.replace(".", "_") for m in re.findall(r"\d+\.\d+", low)]
    cjk = re.findall(r"[\u4e00-\u9fff]", low)
    # Filter ultra-generic Chinese stop bigrams so OR postings stay ultra-selective
    stop_bg = {"请问", "多少", "什么", "怎么", "可以", "有没有", "是否", "如何", "我们", "你们", "这个", "那个", "一下", "帮我", "现在", "需要", "还是", "里的", "的是", "一天", "一个"}
    bigrams = [cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1) if (cjk[i] + cjk[i + 1]) not in stop_bg]
    return list(dict.fromkeys(norm_codes + faults + decs + words + bigrams))[:16]


def get_inverted_index_engine_name() -> str:
    return "PostgreSQL GIN (to_tsvector)" if is_pg() else "SQLite FTS5 (BM25 倒排索引)"


def extract_query_entities(query: str, role_level: str = "L2", order_ref: str = "") -> List[Dict[str, Any]]:
    """
    Identifies anchor KG entities mentioned in the customer query (Product models, Fault codes E01..E32,
    Order IDs, Spare SKUs, Components) under strict Pre-Traversal RBAC filtering.
    """
    q_up = query.upper()
    q_low = query.lower()
    allowed = set(_allowed_acls(role_level))

    candidate_ids: List[str] = []

    # 1. Explicit Order IDs in query or conversation context
    ord_matches = re.findall(r"ORD-\d{4}-\d+", q_up)
    if order_ref and order_ref.upper().startswith("ORD-") and any(
        k in query for k in ["订单", "我买", "上周", "在保", "质保", "免费", "发货", "备机", "产线", "我的"]
    ):
        if order_ref.upper() not in ord_matches:
            ord_matches.append(order_ref.upper())
    for om in ord_matches:
        candidate_ids.append(f"ORD-{om}")

    # 2. Explicit Fault Codes E01..E32
    for fm in re.findall(r"\b(E\d{2})\b", q_up):
        candidate_ids.append(f"FAULT-{fm}")
    # Also catch Chinese context + E04/E08 without word boundary (e.g., "报E08故障")
    for fm in re.findall(r"(E(?:0[1-9]|[12]\d|3[0-2]))", q_up):
        if f"FAULT-{fm}" not in candidate_ids:
            candidate_ids.append(f"FAULT-{fm}")

    # 3. Explicit Spare Part SKUs
    for sm in re.findall(r"(SP-[A-Z0-9\-]+)", q_up):
        candidate_ids.append(sm)

    # 4. Component keywords
    for kws, cid in COMPONENT_KEYWORDS:
        if any(k in q_low for k in kws):
            candidate_ids.append(cid)

    # 5. Match against DB Product models & Entity names
    with get_conn() as conn:
        all_ents = rows_to_list(conn.execute("SELECT * FROM kg_entities").fetchall())

    ent_by_id = {e["id"]: e for e in all_ents if e["acl_level"] in allowed}

    for e in ent_by_id.values():
        if e["entity_type"] == "Product":
            props = json.loads(e["props_json"] or "{}")
            model = str(props.get("model", "")).upper()
            if model and model in q_up:
                candidate_ids.append(e["id"])
        elif e["entity_type"] == "IndustryApp":
            # Match industry keywords (e.g., 起重/行车/空压机/锂电/光伏/数控/注塑/水务)
            short_tokens = [t for t in re.findall(r"[\u4e00-\u9fff]{2,}", e["name"]) if t not in ("工艺", "与", "机械")]
            if any(t in query for t in short_tokens[:3]):
                candidate_ids.append(e["id"])
        elif e["entity_type"] == "Policy":
            if ("放电" in query or "36v" in q_low or "安全红线" in query) and "SAF" in e["id"]:
                candidate_ids.append(e["id"])
            elif ("ce" in q_low or "rohs" in q_low or "出口" in query or "认证" in query or "hs" in q_low) and "CMP" in e["id"]:
                candidate_ids.append(e["id"])
            elif ("上门" in query or "工时" in query or "调试费" in query) and "SRV-2026" in e["id"]:
                candidate_ids.append(e["id"])
            elif ("返点" in query or "代理" in query or "授信" in query) and "CHN-2026" in e["id"]:
                candidate_ids.append(e["id"])

    seen: Set[str] = set()
    matched: List[Dict[str, Any]] = []
    for cid in candidate_ids:
        if cid in ent_by_id and cid not in seen:
            seen.add(cid)
            e = dict(ent_by_id[cid])
            e["props"] = json.loads(e.get("props_json") or "{}")
            matched.append(e)
    return matched


def traverse_multihop(
    seed_entities: List[Dict[str, Any]],
    role_level: str = "L2",
    max_hops: int = 2,
    max_nodes: int = 24,
) -> Dict[str, Any]:
    """
    Executes real SQL WITH RECURSIVE multi-hop traversal over kg_edges (PostgreSQL & SQLite compatible),
    strictly enforcing Pre-Traversal RBAC (`acl_level IN allowed`) at every hop.
    """
    t0 = time.perf_counter()
    if not seed_entities:
        return {"nodes": [], "edges": [], "paths": [], "hop_count": 0, "latency_ms": 0.0}

    allowed = _allowed_acls(role_level)
    seed_ids = [e["id"] for e in seed_entities[:5]]
    ph_seed = ",".join("?" for _ in seed_ids)
    ph_acl = ",".join("?" for _ in allowed)

    # SQLite & PostgreSQL portable recursive CTE over directed + reverse edges
    sql = f"""
    WITH RECURSIVE graph_walk(node_id, depth, via_edge, from_id, rel_type) AS (
        SELECT id, 0, '', '', ''
        FROM kg_entities
        WHERE id IN ({ph_seed}) AND acl_level IN ({ph_acl})
        UNION ALL
        SELECT
            CASE WHEN e.src_id = gw.node_id THEN e.dst_id ELSE e.src_id END AS next_id,
            gw.depth + 1,
            e.id,
            gw.node_id,
            e.rel_type
        FROM graph_walk gw
        JOIN kg_edges e ON (e.src_id = gw.node_id OR (e.dst_id = gw.node_id AND gw.depth = 0))
        JOIN kg_entities target ON target.id = (CASE WHEN e.src_id = gw.node_id THEN e.dst_id ELSE e.src_id END)
        WHERE gw.depth < ?
          AND target.acl_level IN ({ph_acl})
          AND (CASE WHEN e.src_id = gw.node_id THEN e.dst_id ELSE e.src_id END) != gw.from_id
    )
    SELECT node_id, MIN(depth) AS min_depth
    FROM graph_walk
    GROUP BY node_id
    ORDER BY min_depth ASC
    LIMIT ?
    """
    params = tuple(seed_ids) + tuple(allowed) + (max_hops,) + tuple(allowed) + (max_nodes,)

    with get_conn() as conn:
        walked = rows_to_list(conn.execute(sql, params).fetchall())
        if not walked:
            return {"nodes": [], "edges": [], "paths": [], "hop_count": 0, "latency_ms": round((time.perf_counter() - t0) * 1000, 1)}

        depth_map = {r["node_id"]: int(r["min_depth"]) for r in walked}
        node_ids = list(depth_map.keys())
        ph_n = ",".join("?" for _ in node_ids)

        nodes_raw = rows_to_list(conn.execute(f"SELECT * FROM kg_entities WHERE id IN ({ph_n})", tuple(node_ids)).fetchall())
        edges_raw = rows_to_list(
            conn.execute(
                f"SELECT * FROM kg_edges WHERE src_id IN ({ph_n}) AND dst_id IN ({ph_n})",
                tuple(node_ids) + tuple(node_ids),
            ).fetchall()
        )

    nodes = []
    node_map: Dict[str, Dict[str, Any]] = {}
    for nr in nodes_raw:
        item = {
            "id": nr["id"],
            "name": nr["name"],
            "entity_type": nr["entity_type"],
            "type_label": ENTITY_TYPE_LABELS.get(nr["entity_type"], nr["entity_type"]),
            "acl_level": nr["acl_level"],
            "doc_code": nr["doc_code"],
            "depth": depth_map.get(nr["id"], 0),
            "props": json.loads(nr.get("props_json") or "{}"),
        }
        nodes.append(item)
        node_map[item["id"]] = item
    nodes.sort(key=lambda x: (x["depth"], x["entity_type"], x["id"]))

    edges = []
    for er in edges_raw:
        edges.append({
            "id": er["id"],
            "src_id": er["src_id"],
            "dst_id": er["dst_id"],
            "rel_type": er["rel_type"],
            "rel_label": REL_LABELS.get(er["rel_type"], er["rel_type"]),
            "doc_code": er["doc_code"],
            "evidence": er["evidence"],
        })

    # Build clean human-readable multi-hop paths from seed entities
    paths: List[str] = []
    adj: Dict[str, List[Dict[str, Any]]] = {}
    for ed in edges:
        adj.setdefault(ed["src_id"], []).append(ed)

    for s_id in seed_ids:
        if s_id not in node_map:
            continue
        s_name = node_map[s_id]["name"].split(" (")[0]
        for e1 in adj.get(s_id, [])[:6]:
            n1 = node_map.get(e1["dst_id"])
            if not n1:
                continue
            n1_name = n1["name"].split(" (")[0]
            next_edges = adj.get(n1["id"], [])
            if next_edges:
                for e2 in next_edges[:3]:
                    n2 = node_map.get(e2["dst_id"])
                    if n2 and n2["id"] != s_id:
                        n2_name = n2["name"].split(" (")[0]
                        paths.append(f"{s_name} ─[{e1['rel_label']}]→ {n1_name} ─[{e2['rel_label']}]→ {n2_name}")
            else:
                paths.append(f"{s_name} ─[{e1['rel_label']}]→ {n1_name}")

    # Deduplicate paths while keeping order
    paths = list(dict.fromkeys(paths))[:10]
    max_d = max((n["depth"] for n in nodes), default=0)

    return {
        "nodes": nodes,
        "edges": edges,
        "paths": paths,
        "hop_count": max_d,
        "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
    }


def _rerank_chunk_candidates(query: str, rows: List[Dict[str, Any]], top_k: int) -> List[Dict[str, Any]]:
    q_up = query.upper()
    q_tokens = _extract_query_index_terms(query)
    exact_codes = re.findall(r"(?:INV|SRV|PLC|GW|SP|ORD|DOC)-[A-Z0-9\-]+|\bE\d{2}\b|P\d{2}\.\d{2}|0X[0-9A-F]+|D\d{2}\.\d{2}", q_up)
    for fm in re.findall(r"(E(?:0[1-9]|[12]\d|3[0-2]))", q_up):
        if fm not in exact_codes:
            exact_codes.append(fm)

    scored: List[Tuple[float, Dict[str, Any]]] = []
    for r in rows:
        blob = f"{r['title']} {r['section_path']} {r['content']}"
        blob_low = blob.lower()
        blob_up = blob.upper()
        tok_str = (r.get("search_tokens") or "").lower()

        score = 0.0
        if q_tokens:
            hits = sum(1 for t in q_tokens if (t in blob_low or t in tok_str))
            score += (hits / len(q_tokens)) * 2.2

        sec_low = f"{r['title']} {r['section_path']}".lower()
        sec_hits = sum(1 for t in q_tokens if len(t) >= 2 and t in sec_low)
        score += min(2.4, sec_hits * 0.34)
        # Boost specific engineering chapter keywords in section_path (e.g. 寄存器 / 力矩 / 散热 / 放电 / 故障)
        for sp_kw in ("寄存器", "功能码", "modbus", "ethercat", "力矩", "散热", "放电", "备件", "上门"):
            if sp_kw in query.lower() and sp_kw in r["section_path"].lower():
                score += 1.2

        for code in exact_codes:
            if code in blob_up:
                score += 2.6
            if code in r["section_path"].upper() or code in r["title"].upper():
                score += 1.4

        if r["chunk_type"] in ("fault_code", "manual_spec", "wiring_param", "policy_clause", "pricing_row"):
            score *= 1.08

        if score > 0.25:
            item = dict(r)
            item["score"] = round(score, 3)
            scored.append((score, item))

    scored.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in scored[:top_k]]


def search_kb_chunks(
    query: str,
    role_level: str = "L2",
    top_k: int = 8,
    doc_type: Optional[str] = None,
    include_superseded: bool = False,
) -> List[Dict[str, Any]]:
    """
    Production Native Database Inverted Index search across 6,000+ kb_chunks:
    - PostgreSQL: Uses GIN index `idx_kb_chunks_gin` (`to_tsvector('simple', search_tokens) @@ to_tsquery`)
    - SQLite: Uses `kb_chunks_fts` FTS5 virtual table with native BM25 postings ranking
    Zero full-table Python scans; strictly enforces Pre-Retrieval `status='ACTIVE'` and `acl_level IN allowed`.
    """
    allowed = _allowed_acls(role_level)
    ph_acl = ",".join("?" for _ in allowed)

    if not query.strip():
        where = [f"acl_level IN ({ph_acl})"]
        params: List[Any] = list(allowed)
        if not include_superseded:
            where.append("status = 'ACTIVE'")
        if doc_type and doc_type != "all":
            where.append("chunk_type = ?")
            params.append(doc_type)
        with get_conn() as conn:
            return rows_to_list(conn.execute(f"SELECT * FROM kb_chunks WHERE {' AND '.join(where)} LIMIT ?", tuple(params) + (top_k,)).fetchall())

    terms = _extract_query_index_terms(query)
    if not terms:
        return []

    candidate_limit = max(48, top_k * 6)
    candidates_by_id: Dict[str, Dict[str, Any]] = {}
    # Identify high-selectivity engineering identifiers (model codes, fault codes, SKUs, hex registers)
    code_terms = [
        t for t in terms
        if re.match(r"^(?:inv|srv|plc|gw|sp|ord|doc)_[a-z0-9_]+$|^e(?:0[1-9]|[12]\d|3[0-2])$|^0x[0-9a-f]+$|^p\d{2}_\d{2}$", t)
    ]

    with get_conn() as conn:
        if is_pg():
            # Tier-A: High-selectivity exact engineering code postings (guarantees manual chapters enter recall pool!)
            safe_codes = list(dict.fromkeys(
                re.sub(r"[^a-z0-9_\u4e00-\u9fff]+", "", t) for t in code_terms
            ))
            safe_codes = [c for c in safe_codes if c]
            if safe_codes:
                tsq_code = " | ".join(safe_codes)
                where_c = [
                    "to_tsvector('simple', COALESCE(search_tokens, '')) @@ to_tsquery('simple', ?)",
                    f"acl_level IN ({ph_acl})",
                ]
                params_c: List[Any] = [tsq_code] + list(allowed)
                if not include_superseded:
                    where_c.append("status = 'ACTIVE'")
                if doc_type and doc_type != "all":
                    where_c.append("chunk_type = ?")
                    params_c.append(doc_type)
                sql_c = f"SELECT * FROM kb_chunks WHERE {' AND '.join(where_c)} LIMIT 36"
                for r in rows_to_list(conn.execute(sql_c, tuple(params_c)).fetchall()):
                    candidates_by_id[r["chunk_id"]] = r

            # Tier-B: Broad GIN inverted-index postings ranked by ts_rank_cd
            safe_terms = list(dict.fromkeys(
                re.sub(r"[^a-z0-9_\u4e00-\u9fff]+", "", t) for t in terms
            ))
            safe_terms = [t for t in safe_terms if t]
            tsq = " | ".join(safe_terms)
            if tsq:
                where = [
                    "to_tsvector('simple', COALESCE(search_tokens, '')) @@ to_tsquery('simple', ?)",
                    f"acl_level IN ({ph_acl})",
                ]
                params = [tsq] + list(allowed)
                if not include_superseded:
                    where.append("status = 'ACTIVE'")
                if doc_type and doc_type != "all":
                    where.append("chunk_type = ?")
                    params.append(doc_type)
                sql = (
                    f"SELECT *, ts_rank_cd(to_tsvector('simple', COALESCE(search_tokens, '')), to_tsquery('simple', ?)) AS idx_rank "
                    f"FROM kb_chunks WHERE {' AND '.join(where)} "
                    f"ORDER BY idx_rank DESC LIMIT ?"
                )
                for r in rows_to_list(conn.execute(sql, tuple([tsq] + params + [candidate_limit])).fetchall()):
                    candidates_by_id.setdefault(r["chunk_id"], r)
        else:
            # Tier-A: High-selectivity exact engineering code FTS5 postings
            if code_terms:
                fts_code = " OR ".join(f'"{t}"' for t in code_terms)
                where_c = ["kb_chunks_fts MATCH ?", f"c.acl_level IN ({ph_acl})"]
                params_c = [fts_code] + list(allowed)
                if not include_superseded:
                    where_c.append("c.status = 'ACTIVE'")
                if doc_type and doc_type != "all":
                    where_c.append("c.chunk_type = ?")
                    params_c.append(doc_type)
                sql_c = (
                    f"SELECT c.* FROM kb_chunks_fts "
                    f"JOIN kb_chunks c ON c.chunk_id = kb_chunks_fts.chunk_id "
                    f"WHERE {' AND '.join(where_c)} ORDER BY bm25(kb_chunks_fts) ASC LIMIT 36"
                )
                try:
                    for r in rows_to_list(conn.execute(sql_c, tuple(params_c)).fetchall()):
                        candidates_by_id[r["chunk_id"]] = r
                except Exception:
                    pass

            # Tier-B: Broad FTS5 BM25 native inverted index lookup
            fts_terms = [f'"{t}"' for t in terms if re.match(r"^[a-z0-9_\u4e00-\u9fff]+$", t)]
            if fts_terms:
                fts_q = " OR ".join(fts_terms)
                where = ["kb_chunks_fts MATCH ?", f"c.acl_level IN ({ph_acl})"]
                params = [fts_q] + list(allowed)
                if not include_superseded:
                    where.append("c.status = 'ACTIVE'")
                if doc_type and doc_type != "all":
                    where.append("c.chunk_type = ?")
                    params.append(doc_type)
                sql = (
                    f"SELECT c.* FROM kb_chunks_fts "
                    f"JOIN kb_chunks c ON c.chunk_id = kb_chunks_fts.chunk_id "
                    f"WHERE {' AND '.join(where)} "
                    f"ORDER BY bm25(kb_chunks_fts) ASC LIMIT ?"
                )
                try:
                    for r in rows_to_list(conn.execute(sql, tuple(params + [candidate_limit])).fetchall()):
                        candidates_by_id.setdefault(r["chunk_id"], r)
                except Exception:
                    pass

    candidates = list(candidates_by_id.values())
    if not candidates:
        return []
    return _rerank_chunk_candidates(query, candidates, top_k)


def benchmark_inverted_index_vs_scan(query: str = "INV-75K-PRO 接线力矩 散热净空 Modbus 0x2000", role_level: str = "L2") -> Dict[str, Any]:
    """
    Live side-by-side architectural benchmark on the real 6,000+ chunks DB:
    1) Naive Python Full-Table Scan (`SELECT * FROM kb_chunks`) -> O(N) CPU + memory
    2) Native DB Inverted Index (PostgreSQL GIN `to_tsvector` / SQLite FTS5 BM25) -> O(log N) postings intersection
    """
    allowed = _allowed_acls(role_level)
    ph_acl = ",".join("?" for _ in allowed)

    # 1. Naive Full-Table Scan timing
    t_scan0 = time.perf_counter()
    with get_conn() as conn:
        all_rows = rows_to_list(
            conn.execute(f"SELECT * FROM kb_chunks WHERE status='ACTIVE' AND acl_level IN ({ph_acl})", tuple(allowed)).fetchall()
        )
    scan_hits = _rerank_chunk_candidates(query, all_rows, top_k=5)
    full_scan_ms = round((time.perf_counter() - t_scan0) * 1000, 2)

    # 2. Native DB Inverted Index timing
    t_idx0 = time.perf_counter()
    idx_hits = search_kb_chunks(query, role_level=role_level, top_k=5, include_superseded=False)
    inverted_index_ms = round((time.perf_counter() - t_idx0) * 1000, 2)

    speedup = round(full_scan_ms / max(inverted_index_ms, 0.1), 1)
    return {
        "query": query,
        "total_active_chunks": len(all_rows),
        "index_engine": get_inverted_index_engine_name(),
        "full_scan_ms": full_scan_ms,
        "inverted_index_ms": inverted_index_ms,
        "speedup_x": speedup,
        "full_scan_top1": f"{scan_hits[0]['doc_code']} · {scan_hits[0]['section_path']}" if scan_hits else "NONE",
        "inverted_index_top1": f"{idx_hits[0]['doc_code']} · {idx_hits[0]['section_path']}" if idx_hits else "NONE",
        "exact_match_consistent": bool(scan_hits and idx_hits and scan_hits[0]["chunk_id"] == idx_hits[0]["chunk_id"]),
    }


def get_knowledge_graph_view(
    focus_id: Optional[str] = None,
    entity_type: Optional[str] = None,
    role_level: str = "L4",
) -> Dict[str, Any]:
    """
    Returns an interactive Knowledge Graph payload (nodes, edges, stats, focus options)
    for the B-Side Knowledge Hub GraphRAG Explorer.
    """
    allowed = _allowed_acls(role_level)
    ph_acl = ",".join("?" for _ in allowed)

    with get_conn() as conn:
        total_entities = conn.execute("SELECT COUNT(*) AS c FROM kg_entities").fetchone()["c"]
        total_edges = conn.execute("SELECT COUNT(*) AS c FROM kg_edges").fetchone()["c"]
        type_counts = rows_to_list(
            conn.execute("SELECT entity_type, COUNT(*) AS cnt FROM kg_entities GROUP BY entity_type ORDER BY cnt DESC").fetchall()
        )
        focus_options = rows_to_list(
            conn.execute(
                f"SELECT id, name, entity_type FROM kg_entities WHERE acl_level IN ({ph_acl}) "
                "AND entity_type IN ('Product', 'FaultCode', 'Order', 'SparePart', 'Policy') "
                "ORDER BY CASE entity_type WHEN 'Product' THEN 1 WHEN 'FaultCode' THEN 2 WHEN 'Order' THEN 3 WHEN 'Policy' THEN 4 ELSE 5 END, id ASC LIMIT 60",
                tuple(allowed),
            ).fetchall()
        )

    if focus_id:
        with get_conn() as conn:
            row = conn.execute(f"SELECT * FROM kg_entities WHERE id = ? AND acl_level IN ({ph_acl})", (focus_id,) + tuple(allowed)).fetchone()
        if row:
            seed = dict(row)
            seed["props"] = json.loads(seed.get("props_json") or "{}")
            sub = traverse_multihop([seed], role_level=role_level, max_hops=2, max_nodes=28)
            return {
                "ok": True,
                "mode": "ego",
                "focus_id": focus_id,
                "nodes": sub["nodes"],
                "edges": sub["edges"],
                "paths": sub["paths"],
                "latency_ms": sub["latency_ms"],
                "stats": {
                    "total_entities": total_entities,
                    "total_edges": total_edges,
                    "shown_nodes": len(sub["nodes"]),
                    "shown_edges": len(sub["edges"]),
                    "by_type": type_counts,
                },
                "focus_options": focus_options,
            }

    # Default curated overview subgraph around flagship models, key faults, spare parts, orders, policies
    default_seeds = ["PROD-INV-75K-PRO", "PROD-SRV-15K-A", "ORD-ORD-2026-08914", "FAULT-E08", "POL-DOC-POL-2026-03"]
    if entity_type and entity_type != "all":
        with get_conn() as conn:
            picked = rows_to_list(
                conn.execute(
                    f"SELECT * FROM kg_entities WHERE entity_type = ? AND acl_level IN ({ph_acl}) LIMIT 6",
                    (entity_type,) + tuple(allowed),
                ).fetchall()
            )
    else:
        ph_def = ",".join("?" for _ in default_seeds)
        with get_conn() as conn:
            picked = rows_to_list(
                conn.execute(
                    f"SELECT * FROM kg_entities WHERE id IN ({ph_def}) AND acl_level IN ({ph_acl})",
                    tuple(default_seeds) + tuple(allowed),
                ).fetchall()
            )

    seeds = []
    for p in picked:
        d = dict(p)
        d["props"] = json.loads(d.get("props_json") or "{}")
        seeds.append(d)

    sub = traverse_multihop(seeds, role_level=role_level, max_hops=1, max_nodes=30)
    return {
        "ok": True,
        "mode": "overview",
        "focus_id": focus_id or "",
        "nodes": sub["nodes"],
        "edges": sub["edges"],
        "paths": sub["paths"],
        "latency_ms": sub["latency_ms"],
        "stats": {
            "total_entities": total_entities,
            "total_edges": total_edges,
            "shown_nodes": len(sub["nodes"]),
            "shown_edges": len(sub["edges"]),
            "by_type": type_counts,
        },
        "focus_options": focus_options,
    }
