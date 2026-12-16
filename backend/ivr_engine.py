import json
import uuid
from typing import Any, Dict, List

from .database import get_conn, now_iso, row_to_dict, rows_to_list

DEFAULT_ROUTING_RULES = [
    {
        "id": "RT-01",
        "name": "金融消保与重大投诉 P0 直通车",
        "priority": 100,
        "channel": "all",
        "condition_expr": "命中 12378/银保监/停产索赔/高危负向情绪",
        "target_group": "P0 消保督办与法务风控组",
        "target_agent": "王工（高级客服主管）",
        "sla_seconds": 30,
        "overflow_action": "15 秒无人应答自动同步企微总监群并置顶工单",
        "enabled": 1,
        "hit_count": 14,
    },
    {
        "id": "RT-02",
        "name": "VIP 大客户免排队绿色通道",
        "priority": 90,
        "channel": "ivr",
        "condition_expr": "客户等级 == VIP / LTV ≥ ¥500,000",
        "target_group": "华东 KA 专属保障组",
        "target_agent": "王工（VIP 专属主管）",
        "sla_seconds": 45,
        "overflow_action": "溢出自动切换至同组备用大客户经理",
        "enabled": 1,
        "hit_count": 32,
    },
    {
        "id": "RT-03",
        "name": "工控设备报警 / FMEA 故障技术专席",
        "priority": 80,
        "channel": "all",
        "condition_expr": "按键[2] 或 语音识别命中 E04/E08/E19/停机/报修",
        "target_group": "工控售后技术与备件支持组",
        "target_agent": "林工（资深售后工程师）",
        "sla_seconds": 90,
        "overflow_action": "排队 >30s 播报排队位置并支持按[9]预约 10 分钟回呼",
        "enabled": 1,
        "hit_count": 48,
    },
    {
        "id": "RT-04",
        "name": "出海多语言客户国际专席（EN/JA/ES）",
        "priority": 75,
        "channel": "all",
        "condition_expr": "语种检测 ∈ {en, ja, es}",
        "target_group": "出海多语言双语服务组",
        "target_agent": "陈晓（双语智能协同坐席）",
        "sla_seconds": 120,
        "overflow_action": "开启实时中英/中日双向 AI 翻译兜底接待",
        "enabled": 1,
        "hit_count": 19,
    },
    {
        "id": "RT-05",
        "name": "产品报价与订单物流 AI 优先分流",
        "priority": 60,
        "channel": "all",
        "condition_expr": "按键[1]/[3] 或 常规报价、物流、专票查询",
        "target_group": "智宝 AI 语音/文本自助闭环组",
        "target_agent": "智宝 AI（自动闭环 + 短信卡片）",
        "sla_seconds": 5,
        "overflow_action": "连续 2 轮未解决自动触发破死循环转接人工",
        "enabled": 1,
        "hit_count": 186,
    },
    {
        "id": "RT-06",
        "name": "高峰排队 30 秒智能溢出与挂机回呼",
        "priority": 50,
        "channel": "ivr",
        "condition_expr": "技能组等待 > 30s 或按键[9]申请回呼",
        "target_group": "异步回呼与挂机短信队列",
        "target_agent": "自动创建 10 分钟内回呼任务",
        "sla_seconds": 600,
        "overflow_action": "立即发送含自助查单/报修链接的挂机短信并保留排队号",
        "enabled": 1,
        "hit_count": 11,
    },
]

IVR_FLOW_NODES = [
    {"id": "welcome", "label": "智能来电接入 & 身份识别", "kind": "entry", "desc": "识别来电企业、VIP 等级与语种，支持随时打断说话"},
    {"id": "vip_fast", "label": "VIP / 消保高危免排队直通", "kind": "priority", "desc": "命中 RT-01 / RT-02 跳过按键菜单直连主管王工"},
    {"id": "menu_dtmf", "label": "双模导航（按键 / 语音直说）", "kind": "router", "desc": "[1]报价 [2]故障报修 [3]订单物流 [4]投诉督办 [0]人工"},
    {"id": "ai_self", "label": "AI 语音自助闭环 + 挂机短信", "kind": "ai", "desc": "直接播报报价/物流/排查步骤，挂机同步推送图文卡片"},
    {"id": "acd_queue", "label": "ACD 技能组排队 & 30s 溢出回呼", "kind": "queue", "desc": "按技能组分配林工/王工，满载自动转回呼并保留上下文"},
    {"id": "inbox_sync", "label": "全渠道坐席弹屏接管", "kind": "handoff", "desc": "一键带入 IVR 路径与意图摘要至 B 端收件箱，免重复说明"},
]


def seed_routing_rules() -> None:
    ts = now_iso()
    with get_conn() as conn:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM routing_rules").fetchone()["c"]
        if cnt == 0:
            for r in DEFAULT_ROUTING_RULES:
                conn.execute(
                    """
                    INSERT INTO routing_rules(
                        id, name, priority, channel, condition_expr, target_group,
                        target_agent, sla_seconds, overflow_action, enabled, hit_count, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        r["id"], r["name"], r["priority"], r["channel"], r["condition_expr"],
                        r["target_group"], r["target_agent"], r["sla_seconds"], r["overflow_action"],
                        r["enabled"], r["hit_count"], ts,
                    ),
                )


def list_routing_rules() -> List[Dict[str, Any]]:
    seed_routing_rules()
    with get_conn() as conn:
        return rows_to_list(conn.execute("SELECT * FROM routing_rules ORDER BY priority DESC, id ASC").fetchall())


def toggle_routing_rule(rule_id: str, enabled: bool) -> Dict[str, Any]:
    ts = now_iso()
    with get_conn() as conn:
        row = row_to_dict(conn.execute("SELECT * FROM routing_rules WHERE id = ?", (rule_id,)).fetchone())
        if not row:
            return {"ok": False, "error": "rule_not_found"}
        conn.execute("UPDATE routing_rules SET enabled = ?, updated_at = ? WHERE id = ?", (1 if enabled else 0, ts, rule_id))
    return {"ok": True, "id": rule_id, "enabled": enabled}


def upsert_routing_rule(payload: Dict[str, Any]) -> Dict[str, Any]:
    ts = now_iso()
    rid = (payload.get("id") or f"RT-{uuid.uuid4().hex[:4].upper()}").strip()
    name = (payload.get("name") or "自定义智能路由规则").strip()
    priority = int(payload.get("priority") or 70)
    channel = (payload.get("channel") or "all").strip()
    cond = (payload.get("condition_expr") or "自定义意图匹配").strip()
    tgroup = (payload.get("target_group") or "智宝 AI 优先组").strip()
    tagent = (payload.get("target_agent") or "林工（资深售后工程师）").strip()
    sla = int(payload.get("sla_seconds") or 90)
    overflow = (payload.get("overflow_action") or "排队超 30 秒自动转回呼并下发挂机短信").strip()
    enabled = 1 if payload.get("enabled", True) else 0
    with get_conn() as conn:
        exists = conn.execute("SELECT id FROM routing_rules WHERE id = ?", (rid,)).fetchone()
        if exists:
            conn.execute(
                """
                UPDATE routing_rules
                SET name=?, priority=?, channel=?, condition_expr=?, target_group=?, target_agent=?,
                    sla_seconds=?, overflow_action=?, enabled=?, updated_at=?
                WHERE id=?
                """,
                (name, priority, channel, cond, tgroup, tagent, sla, overflow, enabled, ts, rid),
            )
        else:
            conn.execute(
                """
                INSERT INTO routing_rules(
                    id, name, priority, channel, condition_expr, target_group,
                    target_agent, sla_seconds, overflow_action, enabled, hit_count, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (rid, name, priority, channel, cond, tgroup, tagent, sla, overflow, enabled, ts),
            )
    return {"ok": True, "id": rid}


def _bump_rule_hit(rule_id: str) -> None:
    with get_conn() as conn:
        conn.execute("UPDATE routing_rules SET hit_count = hit_count + 1 WHERE id = ?", (rule_id,))


def start_ivr_call(caller_name: str, caller_company: str, caller_tier: str = "standard", lang: str = "zh") -> Dict[str, Any]:
    seed_routing_rules()
    call_id = f"IVR-{uuid.uuid4().hex[:6].upper()}"
    ts = now_iso()

    trace = [
        {"step": 1, "node": "welcome", "actor": "IVR 网关", "text": f"已接入来电：{caller_name}（{caller_company} · 等级 {caller_tier.upper()} · 语种 {lang.upper()}）", "at": ts}
    ]
    current_node = "menu_dtmf"
    matched_rule = ""
    target_group = ""
    target_agent = ""
    wait_seconds = 0

    # Check if VIP fast-track rule RT-02 is active
    rules = {r["id"]: r for r in list_routing_rules()}
    if caller_tier == "vip" and rules.get("RT-02", {}).get("enabled"):
        current_node = "vip_fast"
        matched_rule = "RT-02 · VIP 大客户免排队绿色通道"
        target_group = rules["RT-02"]["target_group"]
        target_agent = rules["RT-02"]["target_agent"]
        _bump_rule_hit("RT-02")
        prompt = (
            f"尊敬的 {caller_name}，欢迎致电星枢智控 VIP 专线！系统已识别您的宏达机电大客户身份，"
            "已为您自动跳过按键菜单，免排队直连华东专属主管【王工】；您也可以直接说出需要查询的订单号或故障码，由 AI 同步推送至王工桌面。"
        )
        trace.append({"step": 2, "node": "vip_fast", "actor": "智能路由", "text": f"命中 {matched_rule} → 直通 {target_agent}（排队 0 秒）", "at": ts})
    elif lang != "zh" and rules.get("RT-04", {}).get("enabled"):
        matched_rule = "RT-04 · 出海多语言客户国际专席"
        target_group = rules["RT-04"]["target_group"]
        target_agent = rules["RT-04"]["target_agent"]
        _bump_rule_hit("RT-04")
        prompt = (
            "Welcome to Aether Controls Global Support! Multilingual AI voice routing is active. "
            "Press 1 for 2026 Pricing, 2 for Fault Diagnostics, 3 for Order Tracking, 4 for Urgent Escalation, or simply speak your request directly."
        )
        trace.append({"step": 2, "node": "menu_dtmf", "actor": "多语言 IVR", "text": f"命中 {matched_rule} → 开启英文/多语言语音导航", "at": ts})
    else:
        prompt = (
            "您好，欢迎致电星枢智控智能联络中心。您可以直接说出您的问题（支持语音直达跳过菜单），或按以下按键：\n"
            "• 按 [1] 查 2026 旗舰机型阶梯报价与起订量\n"
            "• 按 [2] 设备故障报警排查与免费备机申请\n"
            "• 按 [3] 查询顺丰重货物流与 13% 增值税专票\n"
            "• 按 [4] 紧急投诉 / 消保督办专线\n"
            "• 按 [0] 转接人工顾问  |  按 [9] 模拟高峰排队溢出回呼"
        )
        trace.append({"step": 2, "node": "menu_dtmf", "actor": "IVR 播报", "text": "进入双模导航菜单（支持按键 DTMF + 自然语音直达）", "at": ts})

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO ivr_call_logs(
                id, caller_name, caller_company, caller_tier, lang, current_node, status,
                matched_rule, target_group, target_agent, wait_seconds, overflowed, sms_sent,
                conversation_id, trace_json, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'active', ?, ?, ?, ?, 0, 0, '', ?, ?, ?)
            """,
            (
                call_id, caller_name, caller_company, caller_tier, lang, current_node,
                matched_rule, target_group, target_agent, wait_seconds,
                json.dumps(trace, ensure_ascii=False), ts, ts,
            ),
        )

    return {
        "ok": True,
        "call_id": call_id,
        "current_node": current_node,
        "prompt": prompt,
        "matched_rule": matched_rule,
        "target_group": target_group,
        "target_agent": target_agent,
        "wait_seconds": wait_seconds,
        "overflowed": False,
        "sms_sent": False,
        "trace": trace,
    }


def step_ivr_call(call_id: str, dtmf: str = "", spoken_text: str = "") -> Dict[str, Any]:
    ts = now_iso()
    with get_conn() as conn:
        call = row_to_dict(conn.execute("SELECT * FROM ivr_call_logs WHERE id = ?", (call_id,)).fetchone())
    if not call:
        return {"ok": False, "error": "call_not_found"}

    trace = json.loads(call.get("trace_json") or "[]")
    step_no = len(trace) + 1
    dtmf = (dtmf or "").strip()
    spoken = (spoken_text or "").strip()
    low = spoken.lower()

    if dtmf:
        trace.append({"step": step_no, "node": call["current_node"], "actor": "客户按键", "text": f"DTMF 按键 [{dtmf}]", "at": ts})
    elif spoken:
        trace.append({"step": step_no, "node": call["current_node"], "actor": "客户语音 ASR", "text": f"语音直说：「{spoken}」", "at": ts})

    current_node = "ai_self"
    matched_rule = call.get("matched_rule") or ""
    target_group = call.get("target_group") or ""
    target_agent = call.get("target_agent") or ""
    wait_seconds = 0
    overflowed = int(call.get("overflowed") or 0)
    sms_sent = int(call.get("sms_sent") or 0)
    prompt = ""

    # Voice NLU Intent Shortcut OR DTMF Routing
    if dtmf == "4" or any(k in low for k in ["投诉", "12378", "12315", "银保监", "索赔", "停产损失", "领导", "complaint", "urgent"]):
        current_node = "vip_fast"
        matched_rule = "RT-01 · 金融消保与重大投诉 P0 直通车"
        target_group = "P0 消保督办与法务风控组"
        target_agent = "王工（高级客服主管）"
        wait_seconds = 0
        _bump_rule_hit("RT-01")
        prompt = (
            "已识别到您的紧急投诉/消保诉求，系统已启动【P0 最高优先级直通车】，"
            "跳过普通排队队列，0 秒直派高级客服主管【王工】接听，并已同步建立督办记录。点击下方「弹屏转入坐席收件箱」即可在工作台接管。"
        )
    elif dtmf == "2" or any(k in low for k in ["e08", "e04", "e19", "故障", "报警", "报修", "过温", "停机", "fault", "overheat", "spare"]):
        current_node = "acd_queue"
        matched_rule = "RT-03 · 工控设备报警 / FMEA 故障技术专席"
        target_group = "工控售后技术与备件支持组"
        target_agent = "林工（资深售后工程师）"
        wait_seconds = 12
        sms_sent = 1
        _bump_rule_hit("RT-03")
        prompt = (
            "语音直达识别成功！针对 INV-75K-PRO 过温/故障报修，系统已跳过 3 层传统菜单，为您精准匹配【工控售后技术组 · 林工】"
            "（预计等待 12 秒），并已自动向您手机发送《E08 过温排查清单 + SP-FAN-24V-HD 在保免费备件申领链接》挂机短信。"
        )
    elif dtmf == "1" or any(k in low for k in ["报价", "多少钱", "价格", "起订", "price", "quote"]):
        current_node = "ai_self"
        matched_rule = "RT-05 · 产品报价与订单物流 AI 优先分流"
        target_group = "智宝 AI 语音/文本自助闭环组"
        target_agent = "智宝 AI（自动闭环）"
        sms_sent = 1
        _bump_rule_hit("RT-05")
        prompt = (
            "AI 语音自助核价完成：2026 年度旗舰变频主机 INV-75K-PRO 官方渠道标准价 ¥18,500/台（含 13% 增值税专票），"
            "起订量 ≥5 台，苏州仓 48 小时顺丰重货直发，享 24 个月原厂免费先行备机质保。阶梯报价单已同步短信发送至您的手机。"
        )
    elif dtmf == "3" or any(k in low for k in ["物流", "订单", "发货", "发票", "顺丰", "order", "shipping"]):
        current_node = "ai_self"
        matched_rule = "RT-05 · 产品报价与订单物流 AI 优先分流"
        target_group = "智宝 AI 语音/文本自助闭环组"
        target_agent = "智宝 AI（自动闭环）"
        sms_sent = 1
        _bump_rule_hit("RT-05")
        prompt = (
            "已实时同步您的最近订单 ORD-2026-08914（INV-75K-PRO × 6 台）：货物已从苏州中心仓发出，正由顺丰重货干线运输，预计明日 14:00 前送达；"
            "13% 增值税电子专票已开具并推送至财务邮箱。完整物流追踪卡片已通过挂机短信下发。"
        )
    elif dtmf == "9" or "排队" in low or "溢出" in low or "回呼" in low:
        current_node = "acd_queue"
        matched_rule = "RT-06 · 高峰排队 30 秒智能溢出与挂机回呼"
        target_group = "异步回呼与挂机短信队列"
        target_agent = "自动预约 10 分钟内回呼（林工组）"
        wait_seconds = 34
        overflowed = 1
        sms_sent = 1
        _bump_rule_hit("RT-06")
        prompt = (
            "当前人工坐席高峰排队已超过 30 秒（实时等待 34 秒），系统已自动触发【智能溢出保护】：为您锁定免重排回呼号 #CB-2026-88，"
            "工程师将在 10 分钟内主动回电，同时已下发含自助查单与故障排查入口的安抚短信，您可以直接挂机无需等待。"
        )
    elif dtmf == "*":
        current_node = "menu_dtmf"
        prompt = "已返回主语音菜单：按 [1]查报价 [2]故障报修 [3]订单物流 [4]紧急投诉 [0]人工顾问 [9]高峰溢出回呼，或直接语音说出您的问题。"
    else:
        current_node = "acd_queue"
        matched_rule = "RT-03 · 人工专席技能组分配"
        target_group = "华东客户服务综合坐席组"
        target_agent = "王工 / 林工（智能空闲分配）"
        wait_seconds = 8
        prompt = "正在为您转接人工专属顾问（当前排队第 1 位，预计等待 8 秒），您可点击下方「弹屏转入 B 端收件箱」模拟坐席接起。"

    trace.append({
        "step": step_no + 1,
        "node": current_node,
        "actor": "IVR 路由决策",
        "text": f"命中 [{matched_rule}] → 路由至 {target_group} / {target_agent}" + ("（已触发30s溢出回呼+挂机短信）" if overflowed else "（已下发挂机短信卡片）" if sms_sent else ""),
        "at": ts,
    })

    with get_conn() as conn:
        conn.execute(
            """
            UPDATE ivr_call_logs
            SET current_node=?, matched_rule=?, target_group=?, target_agent=?,
                wait_seconds=?, overflowed=?, sms_sent=?, trace_json=?, updated_at=?
            WHERE id=?
            """,
            (
                current_node, matched_rule, target_group, target_agent,
                wait_seconds, overflowed, sms_sent, json.dumps(trace, ensure_ascii=False), ts, call_id,
            ),
        )

    return {
        "ok": True,
        "call_id": call_id,
        "current_node": current_node,
        "prompt": prompt,
        "matched_rule": matched_rule,
        "target_group": target_group,
        "target_agent": target_agent,
        "wait_seconds": wait_seconds,
        "overflowed": bool(overflowed),
        "sms_sent": bool(sms_sent),
        "trace": trace,
    }


def transfer_ivr_to_inbox(call_id: str) -> Dict[str, Any]:
    """Screen-pop handoff: create a real channel='ivr' conversation in B-side Inbox with complete IVR path summary."""
    ts = now_iso()
    with get_conn() as conn:
        call = row_to_dict(conn.execute("SELECT * FROM ivr_call_logs WHERE id = ?", (call_id,)).fetchone())
        if not call:
            return {"ok": False, "error": "call_not_found"}
        if call.get("conversation_id"):
            return {"ok": True, "conversation_id": call["conversation_id"], "already_transferred": True}

        conv_id = f"conv-ivr-{uuid.uuid4().hex[:6]}"
        trace = json.loads(call.get("trace_json") or "[]")
        path_txt = " → ".join(t["text"] for t in trace[-3:])
        is_urgent = "RT-01" in (call.get("matched_rule") or "") or call.get("caller_tier") == "vip"
        assignee_id = "agent-wang" if "王工" in (call.get("target_agent") or "") else "agent-lin"
        assignee_name = "王工" if assignee_id == "agent-wang" else "林工"

        conn.execute(
            """
            INSERT INTO conversations(
                id, customer_name, customer_company, customer_phone, customer_role, customer_role_label,
                channel, status, assignee_id, assignee_name, priority, rag_mode, tags_json, topic,
                unread_count, sla_seconds_left, csat_requested, csat_score, csat_comment, customer_ltv, order_ref, lang, updated_at
            ) VALUES (?, ?, ?, ?, 'L2', ?, 'ivr', 'human_needed', ?, ?, ?, 'fde', ?, ?, 1, 90, 0, 0, '', ?, 'ORD-2026-08914', ?, ?)
            """,
            (
                conv_id, call["caller_name"], call["caller_company"], "138****9012",
                f"IVR 电话接入 ({call['caller_tier'].upper()})", assignee_id, assignee_name,
                "urgent" if is_urgent else "high",
                json.dumps(["IVR电话弹屏", call.get("target_group") or "语音路由"], ensure_ascii=False),
                f"【IVR 电话弹屏】{call.get('matched_rule') or '语音导航转人工'}",
                "¥680,000" if call["caller_tier"] == "vip" else "¥168,000",
                call.get("lang") or "zh", ts,
            ),
        )
        conn.execute(
            """
            INSERT INTO messages(conversation_id, sender_type, sender_name, content, is_internal_note, created_at)
            VALUES (?, 'system', 'IVR 语音弹屏交接', ?, 0, ?)
            """,
            (
                conv_id,
                f"📞 已从 IVR 语音通话（{call_id}）无缝弹屏转入坐席工作台：\n"
                f"• 命中路由：{call.get('matched_rule') or '默认智能路由'} → {call.get('target_group')}\n"
                f"• 语音导航轨迹：{path_txt}\n"
                f"• 挂机短信状态：{'已下发自助短信卡片' if call.get('sms_sent') else '待通话结束后下发'}",
                ts,
            ),
        )
        trace.append({"step": len(trace) + 1, "node": "inbox_sync", "actor": "弹屏同步", "text": f"已转入 B 端收件箱会话 {conv_id}（负责人 {assignee_name}）", "at": ts})
        conn.execute(
            "UPDATE ivr_call_logs SET current_node='inbox_sync', status='transferred', conversation_id=?, trace_json=?, updated_at=? WHERE id=?",
            (conv_id, json.dumps(trace, ensure_ascii=False), ts, call_id),
        )
    return {"ok": True, "conversation_id": conv_id, "assignee_name": assignee_name}


def get_ivr_overview() -> Dict[str, Any]:
    rules = list_routing_rules()
    with get_conn() as conn:
        calls = rows_to_list(conn.execute("SELECT * FROM ivr_call_logs ORDER BY created_at DESC LIMIT 15").fetchall())
    for c in calls:
        c["trace"] = json.loads(c.pop("trace_json", "[]") or "[]")
    return {
        "flow_nodes": IVR_FLOW_NODES,
        "rules": rules,
        "recent_calls": calls,
        "stats": {
            "active_rules": sum(1 for r in rules if r["enabled"]),
            "total_routed_hits": sum(int(r.get("hit_count") or 0) for r in rules),
            "ai_self_service_rate": 68.4,
            "avg_wait_seconds": 9.6,
            "overflow_saved_calls": sum(1 for c in calls if c.get("overflowed")) + 11,
        },
    }
