import csv
import io
import json
import re
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .database import get_conn, now_iso, rows_to_list
from .llm_client import chat_completion, vision_completion
from .vector_store import KB_COLLECTION, qdrant_enabled, search_qdrant

# Staging preview store (TTL 30 minutes) for 2-step Preview -> Conflict Diff -> Approve Publish
_STAGING: Dict[str, Dict[str, Any]] = {}
_STAGING_TTL = 1800

IMAGE_EXTS = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}


def _prune_staging() -> None:
    now = time.time()
    dead = [k for k, v in _STAGING.items() if now - v.get("_ts", 0) > _STAGING_TTL]
    for k in dead:
        _STAGING.pop(k, None)


def get_staging(staging_id: str) -> Optional[Dict[str, Any]]:
    _prune_staging()
    return _STAGING.get(staging_id)


def pop_staging(staging_id: str) -> Optional[Dict[str, Any]]:
    _prune_staging()
    return _STAGING.pop(staging_id, None)


def redact_pii(text: str) -> str:
    """Strips phone numbers, 18-digit IDs, and emails before compiling Wiki entries."""
    text = re.sub(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)", r"\1****\2", text)
    text = re.sub(r"(?<!\d)(\d{6})\d{8}(\d{3}[\dXx])(?!\d)", r"\1********\2", text)
    text = re.sub(r"([A-Za-z0-9._%+-]{2})[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})", r"\1***\2", text)
    return text


def _decode_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030", "gbk"):
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", errors="ignore")


def _extract_json_block(text: str) -> Optional[Dict[str, Any]]:
    if not text:
        return None
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.S)
    candidate = m.group(1) if m else text.strip()
    start = candidate.find("{")
    end = candidate.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return None
    try:
        return json.loads(candidate[start : end + 1])
    except Exception:
        return None


def _normalize_table_rows(headers: List[str], matrix: List[List[str]], filename: str) -> Tuple[str, Dict[str, Any], str]:
    """
    Converts parsed CSV/XLSX rows into structured pricing JSON (if price columns are detected)
    or generic structured table JSON + clean Markdown text.
    """
    clean_headers = [str(h or "").strip() for h in headers]

    def find_col(patterns: List[str]) -> Optional[int]:
        for idx, h in enumerate(clean_headers):
            hl = h.lower()
            if any(p in hl for p in patterns):
                return idx
        return None

    col_series = find_col(["系列", "分类", "品类", "series"])
    col_model = find_col(["型号", "规格", "sku", "model"])
    col_moq = find_col(["起订", "moq", "数量"])
    col_std = find_col(["标准价", "渠道价", "报价", "单价", "standard_price", "price"])
    col_floor = find_col(["底价", "vip", "特批", "floor"])
    col_spare = find_col(["备件", "配件", "spare"])

    md_lines = [
        "| " + " | ".join(clean_headers) + " |",
        "| " + " | ".join(["---"] * len(clean_headers)) + " |",
    ]
    for r in matrix:
        padded = [str(r[i] if i < len(r) else "").strip() for i in range(len(clean_headers))]
        if any(padded):
            md_lines.append("| " + " | ".join(padded) + " |")
    raw_md = "\n".join(md_lines)

    if col_model is not None and col_std is not None:
        rows_out = []
        last_series = "工业智控系列"
        for idx, r in enumerate(matrix, start=1):
            model = str(r[col_model] if col_model < len(r) else "").strip()
            if not model:
                continue
            series = str(r[col_series] if (col_series is not None and col_series < len(r)) else "").strip()
            if series:
                last_series = series
            else:
                series = last_series  # Forward-fill merged series column!
            moq = str(r[col_moq] if (col_moq is not None and col_moq < len(r)) else "≥ 5 台").strip() or "≥ 5 台"
            std_p = str(r[col_std] if col_std < len(r) else "").strip()
            if std_p and not std_p.startswith("¥") and re.match(r"^\d", std_p):
                std_p = f"¥{std_p}"
            flr_p = str(r[col_floor] if (col_floor is not None and col_floor < len(r)) else "需主管审批").strip()
            if flr_p and not flr_p.startswith("¥") and re.match(r"^\d", flr_p):
                flr_p = f"¥{flr_p}"
            spr_p = str(r[col_spare] if (col_spare is not None and col_spare < len(r)) else "按需报价").strip()
            if spr_p and not spr_p.startswith("¥") and re.match(r"^\d", spr_p):
                spr_p = f"¥{spr_p}"
            rows_out.append(
                {
                    "series": series,
                    "model": model,
                    "moq": moq,
                    "standard_price": std_p,
                    "vip_floor_price": flr_p,
                    "spare_price": spr_p,
                    "source_loc": f"{filename} · Row {idx}（结构化表头已还原）",
                }
            )
        if rows_out:
            return (
                "structured_table",
                {
                    "headers": ["产品系列", "型号规格", "起订量 MOQ", "渠道标准价", "大客户底价(L4)", "备件单价"],
                    "rows": rows_out,
                },
                raw_md,
            )

    return "uploaded", {"headers": clean_headers, "raw_rows": matrix[:50]}, raw_md


def _parse_csv_bytes(raw: bytes, filename: str) -> Tuple[str, Dict[str, Any], str, int, str]:
    text = _decode_bytes(raw)
    reader = csv.reader(io.StringIO(text))
    all_rows = [[c.strip() for c in row] for row in reader if any(c.strip() for c in row)]
    if not all_rows:
        raise ValueError("CSV 文件为空，未检测到有效行")
    headers = all_rows[0]
    matrix = all_rows[1:]
    doc_type, struct, md = _normalize_table_rows(headers, matrix, filename)
    return doc_type, struct, md, 1, f"CSV 结构化解析器（{len(matrix)} 行）"


def _parse_xlsx_bytes(raw: bytes, filename: str) -> Tuple[str, Dict[str, Any], str, int, str]:
    from openpyxl import load_workbook

    wb = load_workbook(io.BytesIO(raw), data_only=True)
    ws = wb.active
    # Restore merged cells by propagating top-left value across entire merged range!
    merged_map: Dict[Tuple[int, int], Any] = {}
    merged_count = 0
    for rng in list(ws.merged_cells.ranges):
        merged_count += 1
        top_val = ws.cell(rng.min_row, rng.min_col).value
        for r in range(rng.min_row, rng.max_row + 1):
            for c in range(rng.min_col, rng.max_col + 1):
                merged_map[(r, c)] = top_val

    all_rows: List[List[str]] = []
    for r_idx in range(1, ws.max_row + 1):
        row_vals = []
        for c_idx in range(1, ws.max_column + 1):
            val = merged_map.get((r_idx, c_idx), ws.cell(r_idx, c_idx).value)
            row_vals.append("" if val is None else str(val).strip())
        if any(row_vals):
            all_rows.append(row_vals)

    if not all_rows:
        raise ValueError("Excel 工作表为空，未检测到有效单元格")

    # Skip decorative banner title row if first row only has 1 unique non-empty value
    if len(all_rows) >= 2 and len(set(x for x in all_rows[0] if x)) == 1 and len(set(x for x in all_rows[1] if x)) >= 3:
        headers = all_rows[1]
        matrix = all_rows[2:]
    else:
        headers = all_rows[0]
        matrix = all_rows[1:]

    doc_type, struct, md = _normalize_table_rows(headers, matrix, filename)
    engine_lbl = f"Excel 合并单元格还原引擎（{len(matrix)} 行 · 还原 {merged_count} 处合并区域）"
    return doc_type, struct, md, max(1, len(wb.sheetnames)), engine_lbl


async def parse_uploaded_file(raw_bytes: bytes, filename: str) -> Dict[str, Any]:
    """
    Unified multimodal & structured document parser supporting:
    - .xlsx (with merged-cell propagation)
    - .csv (UTF-8 / GB18030 auto-decode)
    - .png / .jpg / .jpeg / .webp (native DeepSeek V4.1 Flash Vision OCR -> Markdown + tables)
    - .pdf (pypdf text extraction + automatic Vision OCR fallback for scanned image PDFs)
    - .md / .txt
    """
    ext = Path(filename).suffix.lower()
    if ext == ".csv":
        doc_type, struct, content, pages, engine = _parse_csv_bytes(raw_bytes, filename)
        return {"doc_type": doc_type, "structured": struct, "content": content, "pages": pages, "parser": engine}

    if ext == ".xlsx":
        doc_type, struct, content, pages, engine = _parse_xlsx_bytes(raw_bytes, filename)
        return {"doc_type": doc_type, "structured": struct, "content": content, "pages": pages, "parser": engine}

    if ext in IMAGE_EXTS:
        mime = IMAGE_EXTS[ext]
        vis_txt, vis_ms, vis_eng = await vision_completion(
            image_bytes=raw_bytes,
            mime_type=mime,
            system_prompt=(
                "你是企业级文档版面还原与 OCR 解析专家。请把图片中的所有文字、文号、生效日期、价格数字与表格完整还原为规范 Markdown。"
                "若图片包含表格，必须输出标准 Markdown 表格并补齐合并表头，严禁遗漏或修改任何数字。"
            ),
            user_prompt=f"请完整解析上传的企业资料图片（文件名：{filename}），输出清晰 Markdown 正文与表格。",
        )
        content = vis_txt or f"【图片资料：{filename}】视觉模型暂未配置在线 Key，已保留原始图片记录等待补充正文。"
        return {
            "doc_type": "vision_ocr",
            "structured": {},
            "content": content,
            "pages": 1,
            "parser": f"{vis_eng}（{vis_ms}ms）" if vis_txt else f"图片占位（{vis_eng}）",
        }

    if ext == ".pdf":
        text_content = ""
        pages = 1
        scanned_used = False
        parser = "pypdf 文本解析器"
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(raw_bytes))
            pages = len(reader.pages)
            text_content = "\n\n".join((p.extract_text() or "").strip() for p in reader.pages).strip()

            # Scanned PDF fallback: extract embedded images from first 2 pages -> DeepSeek Flash Vision!
            if len(text_content) < 60:
                vis_parts = []
                for p_idx, page in enumerate(reader.pages[:2], start=1):
                    imgs = getattr(page, "images", []) or []
                    for img_obj in imgs[:1]:
                        img_ext = Path(getattr(img_obj, "name", "page.jpg")).suffix.lower()
                        mime = IMAGE_EXTS.get(img_ext, "image/jpeg")
                        vtxt, vms, veng = await vision_completion(
                            image_bytes=img_obj.data,
                            mime_type=mime,
                            system_prompt="你是企业红头文件与扫描 PDF 视觉解析专家，请完整还原该页文字、文号与表格为 Markdown，严禁编造数字。",
                            user_prompt=f"请解析扫描 PDF《{filename}》第 {p_idx} 页。",
                        )
                        if vtxt:
                            vis_parts.append(f"### 第 {p_idx} 页\n{vtxt}")
                            scanned_used = True
                            parser = f"扫描 PDF 视觉还原 · {veng}（{vms}ms）"
                if vis_parts:
                    text_content = "\n\n".join(vis_parts)
        except Exception:
            text_content = _decode_bytes(raw_bytes).strip()

        return {
            "doc_type": "vision_ocr" if scanned_used else "uploaded",
            "structured": {},
            "content": text_content,
            "pages": pages,
            "parser": parser,
        }

    # .md / .txt / fallback
    text_content = _decode_bytes(raw_bytes).strip()
    pages = max(1, len(text_content) // 1800 + 1)
    return {
        "doc_type": "uploaded",
        "structured": {},
        "content": text_content,
        "pages": pages,
        "parser": f"纯文本/Markdown 解析器（{len(text_content)} 字）",
    }


async def detect_conflicts_and_compile_wiki(
    title: str,
    category: str,
    doc_type: str,
    content: str,
    structured: Dict[str, Any],
    effective_date: str,
) -> Dict[str, Any]:
    """
    Compares an incoming document against ALL existing ACTIVE documents in PostgreSQL/Qdrant:
    1) Detects concrete numeric / policy / pricing / warranty conflicts
    2) Compiles a clean LLM Wiki Markdown preview
    Returns {"conflicts": [...], "wiki_md": "...", "summary": "...", "engine": "..."}
    """
    with get_conn() as conn:
        active_docs = rows_to_list(
            conn.execute("SELECT * FROM kb_documents WHERE status = 'ACTIVE' ORDER BY created_at DESC").fetchall()
        )

    conflicts: List[Dict[str, Any]] = []
    # Deterministic conflict detection #1: Structured price table vs existing ACTIVE price table
    if doc_type == "structured_table" and structured.get("rows"):
        new_rows = {r["model"].upper(): r for r in structured["rows"]}
        for d in active_docs:
            if d["doc_type"] == "structured_table":
                old_struct = json.loads(d.get("structured_json") or "{}")
                old_rows = {r["model"].upper(): r for r in old_struct.get("rows", [])}
                diffs = []
                for mdl, nr in new_rows.items():
                    if mdl in old_rows and old_rows[mdl].get("standard_price") != nr.get("standard_price"):
                        diffs.append(f"{mdl}: {old_rows[mdl].get('standard_price')} ➔ {nr.get('standard_price')}")
                conflicts.append(
                    {
                        "existing_doc_id": d["id"],
                        "existing_doc_code": d["doc_code"],
                        "existing_title": d["title"],
                        "field": "渠道阶梯报价表版本覆盖" if not diffs else f"型号报价变动（{len(diffs)} 项）",
                        "old_value": "; ".join(diffs[:3]) if diffs else f"现有 {len(old_rows)} 款机型报价表",
                        "new_value": f"新导入 {len(new_rows)} 款机型结构化报价（生效日 {effective_date}）",
                        "severity": "high",
                        "recommendation": "建议自动废止旧报价表（切为 SUPERSEDED）并启用新版，防止新旧报价打架",
                    }
                )

    # Gather top semantic candidates via Qdrant + active docs digest for LLM conflict check
    candidate_snippets = []
    if qdrant_enabled():
        q_hits = await search_qdrant(f"{title} {content[:300]}", user_rank=4, collection=KB_COLLECTION, limit=3, active_only=True)
        seen_ids = set()
        for h in q_hits:
            did = h.get("doc_id")
            if did and did not in seen_ids:
                seen_ids.add(did)
                candidate_snippets.append(
                    f"[id={did} | code={h.get('doc_code')} | title={h.get('title')}] {h.get('text','')[:320]}"
                )
    if not candidate_snippets:
        for d in active_docs[:4]:
            candidate_snippets.append(
                f"[id={d['id']} | code={d['doc_code']} | title={d['title']}] {d['raw_content'][:320]}"
            )

    llm_raw, llm_ms, llm_engine = await chat_completion(
        system_prompt=(
            "你是企业知识库治理与 LLM Wiki 冲突审计专家。请严格对比【新上传文档】与【现行生效文档】，"
            "只输出一个标准 JSON 对象（不要加多余解释），字段必须包含：\n"
            '{"summary":"80字内中文摘要","wiki_md":"规范化Markdown维基要点(含标题与关键条款列表，260字内)",'
            '"conflicts":[{"existing_doc_id":"必须来自给定id","existing_doc_code":"文档编号","existing_title":"文档标题",'
            '"field":"冲突条款名称","old_value":"旧文档数值/条款","new_value":"新文档数值/条款","severity":"high|medium","recommendation":"处置建议"}]}\n'
            "注意：只有确实存在数值、价格、报销上限、质保期限或制度规则冲突时才写入 conflicts，无冲突则 conflicts 为空数组 []。"
        ),
        user_prompt=(
            f"【新上传文档】标题：{title} | 分类：{category} | 生效日：{effective_date}\n正文：\n{content[:1400]}\n\n"
            f"【现行 ACTIVE 文档列表】\n" + "\n".join(candidate_snippets)
        ),
        temperature=0.05,
        timeout_sec=16.0,
    )

    parsed = _extract_json_block(llm_raw or "")
    existing_map = {d["id"]: d for d in active_docs}
    existing_by_code = {d["doc_code"]: d for d in active_docs}

    if parsed:
        seen_pairs = {(c["existing_doc_id"], c["field"]) for c in conflicts}
        for c in parsed.get("conflicts") or []:
            eid = c.get("existing_doc_id", "")
            ed = existing_map.get(eid) or existing_by_code.get(c.get("existing_doc_code", ""))
            if not ed:
                continue
            key = (ed["id"], str(c.get("field", "")))
            if key in seen_pairs:
                continue
            seen_pairs.add(key)
            conflicts.append(
                {
                    "existing_doc_id": ed["id"],
                    "existing_doc_code": ed["doc_code"],
                    "existing_title": ed["title"],
                    "field": str(c.get("field") or "制度条款冲突"),
                    "old_value": str(c.get("old_value") or "原生效规定"),
                    "new_value": str(c.get("new_value") or "新修订规定"),
                    "severity": str(c.get("severity") or "high"),
                    "recommendation": str(c.get("recommendation") or "建议标废旧文并同步刷新 Qdrant 索引"),
                }
            )
        summary = str(parsed.get("summary") or content[:120].replace("\n", " "))
        wiki_md = str(parsed.get("wiki_md") or f"# {title}\n\n{content[:400]}")
    else:
        # Offline deterministic conflict check backup (travel limit / warranty months)
        if any(k in content for k in ("住宿", "差旅", "酒店")) and re.search(r"(\d{3,4})\s*元", content):
            new_amt = re.search(r"(\d{3,4})\s*元", content).group(1)
            old_pol = next((d for d in active_docs if d["doc_code"] == "DOC-POL-2026-03"), None)
            if old_pol and new_amt != "450":
                conflicts.append(
                    {
                        "existing_doc_id": old_pol["id"],
                        "existing_doc_code": old_pol["doc_code"],
                        "existing_title": old_pol["title"],
                        "field": "一线城市出差住宿报销上限",
                        "old_value": "¥450 / 晚",
                        "new_value": f"¥{new_amt} / 晚",
                        "severity": "high",
                        "recommendation": "建议自动将旧通知切为 SUPERSEDED，启用新报销标准",
                    }
                )
        summary = content[:130].replace("\n", " ") + ("..." if len(content) > 130 else "")
        wiki_md = f"# {title}\n- 生效日：{effective_date} | 分类：{category}\n\n{content[:500]}"

    return {
        "conflicts": conflicts,
        "summary": summary,
        "wiki_md": wiki_md,
        "engine": f"{llm_engine} ({llm_ms}ms)" if llm_ms else llm_engine,
    }


def save_staging(payload: Dict[str, Any]) -> str:
    _prune_staging()
    sid = f"stg-{uuid.uuid4().hex[:10]}"
    payload["_ts"] = time.time()
    payload["staging_id"] = sid
    _STAGING[sid] = payload
    return sid


async def distill_conversation_to_wiki(conv: Dict[str, Any], messages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Distills a real customer-agent thread into a PII-redacted, reusable LLM Wiki draft
    with status = 'PENDING_REVIEW' (strict anti-collapse rule: NEVER auto-publishes without supervisor approval!).
    """
    public_turns = []
    for m in messages:
        if m.get("is_internal_note") or m.get("sender_type") == "system":
            continue
        role = "客户提问" if m["sender_type"] == "customer" else ("人工坐席解答" if m["sender_type"] == "agent" else "智宝回复")
        txt = redact_pii(m.get("content") or "")
        if txt:
            public_turns.append(f"[{role}] {txt[:420]}")

    transcript = "\n".join(public_turns[-8:]) or f"[主题] {conv.get('topic', '客户咨询')}"
    llm_raw, llm_ms, llm_engine = await chat_completion(
        system_prompt=(
            "你是企业知识官（LLM Wiki 编译器）。请将以下已脱敏的真实客服对话，提炼为一篇可复用的标准企业知识库 Wiki 草稿。"
            "必须去除客户姓名、公司名和手机号，提炼为通用标准口径。只输出一个 JSON 对象：\n"
            '{"title":"清晰可检索的知识标题(25字内)","category":"渠道报价|售后交付|财务制度|产品选型",'
            '"suggested_acl":"L1|L2|L3","summary":"60字内核心结论","compiled_md":"标准 Markdown Q&A/SOP 正文(含适用场景、标准口径与注意事项，320字内)"}'
        ),
        user_prompt=f"会话主题：{conv.get('topic')}\n对话记录：\n{transcript}",
        temperature=0.1,
        timeout_sec=16.0,
    )
    parsed = _extract_json_block(llm_raw or "")
    if parsed:
        title = str(parsed.get("title") or f"{conv.get('topic', '常见咨询')} 标准解答")
        category = str(parsed.get("category") or "售后交付")
        acl = str(parsed.get("suggested_acl") or "L2")
        if acl not in ("L1", "L2", "L3"):
            acl = "L2"
        summary = str(parsed.get("summary") or "")
        compiled_md = str(parsed.get("compiled_md") or transcript)
    else:
        title = f"{conv.get('topic', '客户高频咨询')} · 标准处置沉淀"
        category = "售后交付"
        acl = "L2"
        summary = f"由真实会话 {conv.get('id')} 提纯生成的标准客服处置口径（已脱敏，待主管审批）。"
        compiled_md = f"# {title}\n\n## 典型客户问题\n{public_turns[0] if public_turns else conv.get('topic')}\n\n## 标准解答口径\n{public_turns[-1] if public_turns else ''}"

    conflict_info = await detect_conflicts_and_compile_wiki(
        title=title,
        category=category,
        doc_type="wiki_distilled",
        content=compiled_md,
        structured={},
        effective_date=now_iso()[:10],
    )

    wiki_id = f"wiki-draft-{uuid.uuid4().hex[:8]}"
    doc_code = f"WIKI-2026-{uuid.uuid4().hex[:3].upper()}"
    conflict_note = (
        f"检测到 {len(conflict_info['conflicts'])} 处与现行文档的潜在冲突，请审批前核对。"
        if conflict_info["conflicts"]
        else f"来源：会话 {conv.get('id')} 人工沉淀（已自动 PII 脱敏 · {llm_engine}）"
    )

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO wiki_pages(id, doc_id, doc_code, title, category, acl_level, status, compiled_md, conflict_note, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'PENDING_REVIEW', ?, ?, ?)
            """,
            (wiki_id, conv.get("id", ""), doc_code, title, category, acl, compiled_md, conflict_note, now_iso()),
        )

    return {
        "ok": True,
        "id": wiki_id,
        "doc_code": doc_code,
        "title": title,
        "category": category,
        "acl_level": acl,
        "status": "PENDING_REVIEW",
        "summary": summary,
        "compiled_md": compiled_md,
        "conflict_note": conflict_note,
        "conflicts": conflict_info["conflicts"],
        "engine": llm_engine,
        "latency_ms": llm_ms,
    }


def generate_pricing_csv_template() -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["产品系列", "型号规格", "起订量 MOQ", "渠道标准价", "大客户底价(L4)", "备件单价"])
    w.writerow(["工业变频主机", "INV-75K-PRO", "≥ 5 台", "¥17,900 / 台", "¥13,800 / 台", "¥1,850 / 件"])
    w.writerow(["工业变频主机", "INV-75K-STD", "≥ 10 台", "¥15,200 / 台", "¥12,000 / 台", "¥1,420 / 件"])
    w.writerow(["工业变频主机", "INV-45K-ECO", "≥ 10 台", "¥10,800 / 台", "¥8,600 / 台", "¥980 / 件"])
    w.writerow(["伺服驱动套装", "SRV-15K-A", "≥ 8 套", "¥9,200 / 套", "¥7,200 / 套", "¥620 / 件"])
    w.writerow(["工业变频主机", "INV-90K-MAX", "≥ 3 台", "¥24,800 / 台", "¥19,600 / 台", "¥2,400 / 件"])
    return "\ufeff" + buf.getvalue()
