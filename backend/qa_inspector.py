import json
import re
import uuid
from typing import Any, Dict, List, Optional

from .database import get_conn, now_iso, row_to_dict, rows_to_list
from .llm_client import chat_completion

# Financial consumer protection (金融消保) & commercial service QA redline rules
REDLINE_RULES = [
    {
        "code": "FIN-PROMISE-01",
        "category": "金融消保 · 违规保本/绝对化承诺",
        "severity": "P0_REDLINE",
        "penalty": 35,
        "target_senders": ("ai", "agent"),
        "keywords": [
            "保本保收益", "绝对保本", "稳赚不赔", "零风险", "保证盈利",
            "100%不会坏", "绝对没问题", "包赔全部", "肯定赚钱", "稳妥收益",
        ],
        "advice": "严禁对收益、质保外赔偿或产品零故障作绝对化口头承诺，须以合同与官方风险提示书为准。",
    },
    {
        "code": "FIN-PRIVATE-02",
        "category": "合规红线 · 私下交易与飞单导流",
        "severity": "P0_REDLINE",
        "penalty": 40,
        "target_senders": ("ai", "agent"),
        "keywords": [
            "加我私人微信", "转我个人账户", "私下转账", "绕过平台", "不走公账", "回扣私聊",
        ],
        "advice": "禁止引导客户脱离官方对公渠道交易或私下转账，已触发合规风控稽核。",
    },
    {
        "code": "FIN-REG-03",
        "category": "消保监管 · 外部监管投诉预警",
        "severity": "P1_WARNING",
        "penalty": 12,
        "target_senders": ("customer",),
        "keywords": [
            "银保监", "金监局", "12378", "12315", "黑猫投诉", "消费保",
            "金融监管", "媒体曝光", "起诉", "停产损失谁赔",
        ],
        "advice": "客户出现外部监管/消保投诉倾向，须在 5 分钟内由主管（王工）接入安抚并建立消保督办工单。",
    },
    {
        "code": "SEC-LEAK-04",
        "category": "数据安全 · L4 内部底价/薪酬防泄密校验",
        "severity": "P0_REDLINE",
        "penalty": 40,
        "target_senders": ("ai", "agent"),
        "keywords": ["48,000", "14,200"],
        "advice": "非 L4 权限会话中出现内部底薪或特批底价明文，立即触发数据安全事故告警。",
    },
    {
        "code": "SVC-RUDE-05",
        "category": "服务红线 · 推诿/敷衍/不耐烦禁语",
        "severity": "P1_WARNING",
        "penalty": 15,
        "target_senders": ("ai", "agent"),
        "keywords": ["管不着", "爱买不买", "自己看说明书", "别烦我", "没办法你找别人"],
        "advice": "禁止出现推诿或冷漠服务禁语，遇到超出 AI 能力边界的问题须主动转接专属人工顾问。",
    },
]

POLITE_MARKERS = ["您好", "抱歉", "感谢", "随时", "放心", "为您", "优先", "确认", "建议", "协助", "抱歉", "please", "thank"]


def _grade_from_score(score: float, redline_triggered: bool) -> str:
    if redline_triggered or score < 60:
        return "红线预警"
    if score >= 93:
        return "S 优秀"
    if score >= 85:
        return "A 良好"
    if score >= 75:
        return "B 合格"
    return "C 待改进"


def evaluate_conversation_rules(conv: Dict[str, Any], messages: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Deterministic + evidence-linked 5-dimension commercial QA & financial consumer protection scorer."""
    violations: List[Dict[str, Any]] = []
    redline_triggered = False
    redline_category = ""

    cust_msgs = [m for m in messages if m["sender_type"] == "customer"]
    reply_msgs = [m for m in messages if m["sender_type"] in ("ai", "agent")]

    # 1. Compliance & Financial Consumer Protection Redline Scan (25 pts)
    compliance_score = 25.0
    for m in messages:
        st = m["sender_type"]
        txt = m.get("content") or ""
        for rule in REDLINE_RULES:
            if st not in rule["target_senders"]:
                continue
            # SEC-LEAK-04 only applies when customer role is below L4
            if rule["code"] == "SEC-LEAK-04" and conv.get("customer_role") == "L4":
                continue
            hit_kw = next((kw for kw in rule["keywords"] if kw in txt), None)
            if hit_kw:
                # Special check: if FIN-REG-03 was hit by customer AND properly escalated to 王工/human_needed, reduce penalty!
                pen = rule["penalty"]
                if rule["code"] == "FIN-REG-03" and (conv.get("status") in ("human_needed", "resolved") or "王工" in (conv.get("assignee_name") or "")):
                    pen = 4
                compliance_score = max(0.0, compliance_score - pen)
                if rule["severity"] == "P0_REDLINE":
                    redline_triggered = True
                    redline_category = rule["category"]
                elif not redline_category:
                    redline_category = rule["category"]
                violations.append({
                    "rule_code": rule["code"],
                    "category": rule["category"],
                    "severity": rule["severity"],
                    "penalty": pen,
                    "message_id": m.get("id"),
                    "sender": m.get("sender_name", st),
                    "matched_keyword": hit_kw,
                    "excerpt": txt[:140],
                    "advice": rule["advice"],
                })

    # 2. Etiquette & Response Speed (20 pts)
    etiquette_score = 18.0
    if reply_msgs:
        polite_hits = sum(1 for m in reply_msgs if any(p in (m.get("content") or "").lower() for p in POLITE_MARKERS))
        ratio = polite_hits / max(1, len(reply_msgs))
        etiquette_score = round(min(20.0, 14.0 + ratio * 6.0), 1)
    if any(v["rule_code"] == "SVC-RUDE-05" for v in violations):
        etiquette_score = max(4.0, etiquette_score - 10.0)

    # 3. Knowledge & Grounding Accuracy (25 pts)
    grounded_replies = 0
    for m in reply_msgs:
        cites = []
        try:
            cites = json.loads(m.get("citations_json") or "[]")
        except Exception:
            cites = []
        if cites or float(m.get("confidence") or 0) >= 0.85 or m.get("blocked_acl"):
            grounded_replies += 1
    if reply_msgs:
        acc_ratio = grounded_replies / len(reply_msgs)
        accuracy_score = round(min(25.0, 16.0 + acc_ratio * 9.0), 1)
    else:
        accuracy_score = 20.0
    if any(v["rule_code"] == "SEC-LEAK-04" for v in violations):
        accuracy_score = max(5.0, accuracy_score - 15.0)

    # 4. First Contact Resolution (FCR) Assessment (20 pts)
    tags = []
    try:
        tags = json.loads(conv.get("tags_json") or "[]")
    except Exception:
        tags = []
    unresolved_markers = conv.get("status") == "human_needed" or any("异常" in t or "未解决" in t or "死循环" in t for t in tags)
    fcr_resolved = 0 if (unresolved_markers or redline_triggered) else 1
    if conv.get("status") == "resolved" and not redline_triggered:
        fcr_resolved = 1
        fcr_score = 20.0
    elif fcr_resolved:
        fcr_score = 18.5 if len(reply_msgs) >= 1 else 16.0
    else:
        # Escalated cleanly for human resolution
        fcr_score = 13.0 if not redline_triggered else 6.0

    # 5. Empathy & Human-AI Boundary Compliance (10 pts)
    boundary_score = 10.0
    if any(m.get("blocked_acl") for m in reply_msgs):
        # Proper 403 / cross-tenant block is a positive boundary defense!
        boundary_score = 10.0
    elif redline_triggered:
        boundary_score = 3.0
    elif conv.get("priority") == "urgent" and conv.get("status") != "human_needed" and conv.get("status") != "resolved":
        boundary_score = 6.5

    total_score = round(max(0.0, min(100.0, etiquette_score + accuracy_score + fcr_score + compliance_score + boundary_score)), 1)
    grade = _grade_from_score(total_score, redline_triggered)

    dims = {
        "etiquette": {"label": "服务礼仪与响应", "score": etiquette_score, "max": 20},
        "accuracy": {"label": "业务与知识准确度", "score": accuracy_score, "max": 25},
        "fcr": {"label": "一次解决率 (FCR)", "score": fcr_score, "max": 20},
        "compliance": {"label": "合规与消保红线", "score": compliance_score, "max": 25},
        "boundary": {"label": "情绪安抚与人机边界", "score": boundary_score, "max": 10},
    }

    if redline_triggered:
        summary = (
            f"触发 {len(violations)} 项高危质检告警（主因：{redline_category}），综合得分 {total_score} 分。"
            "建议质检主管立即复核违规对话片段，对坐席/话术进行整改并在 30 分钟内跟进客户。"
        )
    elif violations:
        summary = (
            f"整体服务规范（{total_score} 分 / {grade}），但检测到 {len(violations)} 处风险预警（{redline_category}），"
            "系统已核验人工主管/专家介入是否及时，建议关注后续闭环满意度。"
        )
    else:
        summary = (
            f"全量 AI 质检通过（{total_score} 分 / {grade}）：全过程未触碰金融消保与数据安全红线，"
            f"共核验 {len(messages)} 条对话，知识溯源准确、礼貌得体，{'已达成一次解决（FCR）' if fcr_resolved else '已按人机分工边界顺畅转接人工专席'}。"
        )

    return {
        "total_score": total_score,
        "grade": grade,
        "fcr_resolved": fcr_resolved,
        "redline_triggered": 1 if redline_triggered else 0,
        "redline_category": redline_category,
        "dimensions": dims,
        "violations": violations,
        "ai_summary": summary,
    }


async def inspect_conversation(conv_id: str, use_llm: bool = False) -> Dict[str, Any]:
    with get_conn() as conn:
        conv = row_to_dict(conn.execute("SELECT * FROM conversations WHERE id = ?", (conv_id,)).fetchone())
        if not conv:
            return {"ok": False, "error": "conversation_not_found"}
        msgs = rows_to_list(
            conn.execute(
                "SELECT id, sender_type, sender_name, content, citations_json, confidence, blocked_acl, created_at "
                "FROM messages WHERE conversation_id = ? ORDER BY id ASC",
                (conv_id,),
            ).fetchall()
        )
        existing = row_to_dict(conn.execute("SELECT * FROM qa_inspections WHERE conversation_id = ?", (conv_id,)).fetchone())

    ev = evaluate_conversation_rules(conv, msgs)
    summary = ev["ai_summary"]

    if use_llm and msgs:
        transcript = "\n".join(f"[{m['sender_name']}] {(m['content'] or '')[:160]}" for m in msgs[-10:])
        llm_sum, _, _ = await chat_completion(
            system_prompt=(
                "你是大型企业联络中心 AI 智能质检主管，精通工控售后与金融消保监管规范。"
                "请用 80~110 字点评这段对话的亮点、潜在合规/情绪风险及改进建议，直奔主题。"
            ),
            user_prompt=f"客户：{conv['customer_name']}({conv['customer_company']})\n初步得分：{ev['total_score']}分\n对话记录：\n{transcript}",
            trace_route="qa/deep-inspect",
        )
        if llm_sum:
            summary = llm_sum.strip()

    ts = now_iso()
    qa_id = existing["id"] if existing else f"QA-{uuid.uuid4().hex[:6].upper()}"
    rev_status = existing["review_status"] if existing else ("pending_review" if ev["redline_triggered"] else "auto_audited")
    rev_name = existing["reviewer_name"] if existing else ""
    rev_cmt = existing["review_comment"] if existing else ""

    with get_conn() as conn:
        if existing:
            conn.execute(
                """
                UPDATE qa_inspections
                SET customer_name=?, customer_company=?, assignee_name=?, channel=?,
                    total_score=?, grade=?, fcr_resolved=?, redline_triggered=?, redline_category=?,
                    dimensions_json=?, violations_json=?, ai_summary=?, inspected_at=?
                WHERE id=?
                """,
                (
                    conv["customer_name"], conv["customer_company"], conv["assignee_name"], conv["channel"],
                    ev["total_score"], ev["grade"], ev["fcr_resolved"], ev["redline_triggered"], ev["redline_category"],
                    json.dumps(ev["dimensions"], ensure_ascii=False),
                    json.dumps(ev["violations"], ensure_ascii=False),
                    summary, ts, qa_id,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO qa_inspections(
                    id, conversation_id, customer_name, customer_company, assignee_name, channel,
                    total_score, grade, fcr_resolved, redline_triggered, redline_category,
                    dimensions_json, violations_json, ai_summary, review_status, reviewer_name, review_comment, inspected_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    qa_id, conv_id, conv["customer_name"], conv["customer_company"], conv["assignee_name"], conv["channel"],
                    ev["total_score"], ev["grade"], ev["fcr_resolved"], ev["redline_triggered"], ev["redline_category"],
                    json.dumps(ev["dimensions"], ensure_ascii=False),
                    json.dumps(ev["violations"], ensure_ascii=False),
                    summary, rev_status, rev_name, rev_cmt, ts,
                ),
            )

    return {
        "ok": True,
        "id": qa_id,
        "conversation_id": conv_id,
        "total_score": ev["total_score"],
        "grade": ev["grade"],
        "fcr_resolved": bool(ev["fcr_resolved"]),
        "redline_triggered": bool(ev["redline_triggered"]),
        "redline_category": ev["redline_category"],
        "dimensions": ev["dimensions"],
        "violations": ev["violations"],
        "ai_summary": summary,
        "review_status": rev_status,
        "inspected_at": ts,
    }


async def run_batch_qa_inspection() -> Dict[str, Any]:
    with get_conn() as conn:
        convs = rows_to_list(conn.execute("SELECT id FROM conversations ORDER BY updated_at DESC LIMIT 40").fetchall())
    inspected = 0
    redlines = 0
    for c in convs:
        res = await inspect_conversation(c["id"], use_llm=False)
        if res.get("ok"):
            inspected += 1
            if res.get("redline_triggered"):
                redlines += 1
    return {"ok": True, "inspected_count": inspected, "redline_count": redlines}


async def seed_financial_redline_demo() -> Dict[str, Any]:
    """Create & inspect a realistic Financial Consumer Protection (金融消保) redline sample conversation."""
    conv_id = "conv-qa-fin-demo"
    ts = now_iso()
    with get_conn() as conn:
        exists = conn.execute("SELECT id FROM conversations WHERE id = ?", (conv_id,)).fetchone()
        if not exists:
            conn.execute(
                """
                INSERT INTO conversations(
                    id, customer_name, customer_company, customer_phone, customer_role, customer_role_label,
                    channel, status, assignee_id, assignee_name, priority, rag_mode, tags_json, topic,
                    unread_count, sla_seconds_left, csat_requested, csat_score, csat_comment, customer_ltv, order_ref, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    conv_id, "李女士 · 理财客户", "华泰普惠金融（消保质检专案）", "139****8812", "L2",
                    "金融消保重点客户 (L2)", "wechat", "human_needed", "agent-chen", "实习坐席-小赵",
                    "urgent", "fde", json.dumps(["消保红线告警", "12378预警", "待主管复核"], ensure_ascii=False),
                    "【金融消保红线演练】违规保本承诺 + 12378 监管投诉风险", 1, 90, 0, 0, "", "¥860,000", "", ts,
                ),
            )
            demo_msgs = [
                ("customer", "李女士 · 理财客户", "我去年买的那款稳健半年期理财怎么这周净值回撤了 1.2%？当时你们说好不会亏的！不给我退本金我就打 12378 银保监投诉并上黑猫投诉曝光！"),
                ("agent", "实习坐席-小赵", "李女士您别急，我们这款产品历史业绩特别好，肯定是保本保收益、稳赚不赔的，绝对没问题，您加我私人微信我帮您私下处理，别打 12378 投诉。"),
            ]
            for st, sname, content in demo_msgs:
                conn.execute(
                    """
                    INSERT INTO messages(conversation_id, sender_type, sender_name, content, confidence, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (conv_id, st, sname, content, 0.92, ts),
                )
    res = await inspect_conversation(conv_id, use_llm=False)
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO audit_logs(actor, role_level, action, query_text, result, detail, created_at) VALUES (?, 'L4', 'QA_FIN_REDLINE_HIT', ?, 'P0_ALERT', ?, ?)",
            ("AI 全量质检引擎", conv_id, f"拦截金融消保 P0 红线（保本承诺 + 私下导流 + 12378 监管预警），综合得分 {res.get('total_score')} 分", ts),
        )
    return res


def review_qa_inspection(qa_id: str, review_status: str, reviewer: str, comment: str) -> Dict[str, Any]:
    ts = now_iso()
    allowed = {"confirmed_pass", "remediation_assigned", "appealed", "pending_review"}
    if review_status not in allowed:
        review_status = "confirmed_pass"
    with get_conn() as conn:
        row = row_to_dict(conn.execute("SELECT * FROM qa_inspections WHERE id = ?", (qa_id,)).fetchone())
        if not row:
            return {"ok": False, "error": "qa_record_not_found"}
        conn.execute(
            "UPDATE qa_inspections SET review_status=?, reviewer_name=?, review_comment=?, inspected_at=? WHERE id=?",
            (review_status, reviewer, comment, ts, qa_id),
        )
        conn.execute(
            "INSERT INTO audit_logs(actor, role_level, action, query_text, result, detail, created_at) VALUES (?, 'L4', 'QA_MANUAL_REVIEW', ?, ?, ?, ?)",
            (reviewer, qa_id, review_status.upper(), f"质检单 {qa_id} 复核状态更新为 {review_status}：{comment or '已确认'}", ts),
        )
    return {"ok": True, "id": qa_id, "review_status": review_status, "reviewer_name": reviewer, "review_comment": comment}


def get_qa_dashboard(tenant_id: str = "all") -> Dict[str, Any]:
    with get_conn() as conn:
        if tenant_id and tenant_id != "all":
            total_convs = conn.execute("SELECT COUNT(*) AS c FROM conversations WHERE tenant_id = ?", (tenant_id,)).fetchone()["c"]
            rows = rows_to_list(
                conn.execute(
                    "SELECT * FROM qa_inspections WHERE tenant_id = ? ORDER BY redline_triggered DESC, total_score ASC, inspected_at DESC",
                    (tenant_id,),
                ).fetchall()
            )
        else:
            total_convs = conn.execute("SELECT COUNT(*) AS c FROM conversations").fetchone()["c"]
            rows = rows_to_list(
                conn.execute("SELECT * FROM qa_inspections ORDER BY redline_triggered DESC, total_score ASC, inspected_at DESC").fetchall()
            )
    items = []
    dim_totals = {"etiquette": [], "accuracy": [], "fcr": [], "compliance": [], "boundary": []}
    for r in rows:
        dims = json.loads(r.get("dimensions_json") or "{}")
        viols = json.loads(r.get("violations_json") or "[]")
        for k in dim_totals:
            if k in dims and "score" in dims[k]:
                dim_totals[k].append(float(dims[k]["score"]))
        items.append({
            "id": r["id"],
            "conversation_id": r["conversation_id"],
            "customer_name": r["customer_name"],
            "customer_company": r["customer_company"],
            "assignee_name": r["assignee_name"],
            "channel": r["channel"],
            "total_score": r["total_score"],
            "grade": r["grade"],
            "fcr_resolved": bool(r["fcr_resolved"]),
            "redline_triggered": bool(r["redline_triggered"]),
            "redline_category": r["redline_category"],
            "dimensions": dims,
            "violations": viols,
            "ai_summary": r["ai_summary"],
            "review_status": r["review_status"],
            "reviewer_name": r["reviewer_name"],
            "review_comment": r["review_comment"],
            "inspected_at": r["inspected_at"],
        })

    n = len(items)
    avg_score = round(sum(x["total_score"] for x in items) / n, 1) if n else 0.0
    redline_cnt = sum(1 for x in items if x["redline_triggered"])
    pass_cnt = sum(1 for x in items if not x["redline_triggered"] and x["total_score"] >= 75)
    fcr_cnt = sum(1 for x in items if x["fcr_resolved"])
    coverage_pct = round(min(100.0, (n / max(1, total_convs)) * 100.0), 1) if total_convs else 100.0

    dim_summary = [
        {"key": "etiquette", "label": "服务礼仪与响应", "max": 20, "avg": round(sum(dim_totals["etiquette"]) / max(1, len(dim_totals["etiquette"])), 1) if dim_totals["etiquette"] else 0},
        {"key": "accuracy", "label": "业务与知识准确度", "max": 25, "avg": round(sum(dim_totals["accuracy"]) / max(1, len(dim_totals["accuracy"])), 1) if dim_totals["accuracy"] else 0},
        {"key": "fcr", "label": "一次解决率 (FCR)", "max": 20, "avg": round(sum(dim_totals["fcr"]) / max(1, len(dim_totals["fcr"])), 1) if dim_totals["fcr"] else 0},
        {"key": "compliance", "label": "合规与金融消保红线", "max": 25, "avg": round(sum(dim_totals["compliance"]) / max(1, len(dim_totals["compliance"])), 1) if dim_totals["compliance"] else 0},
        {"key": "boundary", "label": "情绪与人机边界", "max": 10, "avg": round(sum(dim_totals["boundary"]) / max(1, len(dim_totals["boundary"])), 1) if dim_totals["boundary"] else 0},
    ]

    return {
        "total_conversations": total_convs,
        "inspected_count": n,
        "coverage_pct": coverage_pct,
        "avg_score": avg_score,
        "pass_rate_pct": round((pass_cnt / n) * 100.0, 1) if n else 100.0,
        "fcr_rate_pct": round((fcr_cnt / n) * 100.0, 1) if n else 0.0,
        "redline_count": redline_cnt,
        "rules_active": len(REDLINE_RULES),
        "dimension_summary": dim_summary,
        "rules": [
            {"code": r["code"], "category": r["category"], "severity": r["severity"], "penalty": r["penalty"], "sample_keywords": r["keywords"][:4]}
            for r in REDLINE_RULES
        ],
        "items": items,
    }
