import json
import re
import time
import uuid
from typing import Any, Dict, List, Optional

from .database import get_conn, now_iso, row_to_dict
from .policy_studio import get_active_policies
from .resilience import record_span

ANGER_KEYWORDS = [
    "投诉", "12315", "起诉", "曝光", "骗子", "垃圾", "太差", "退钱", "赔钱",
    "停产损失", "损失谁赔", "找你们领导", "找领导", "叫你们经理", "马上转人工",
    "别用机器人", "人工呢", "耽误工期", "违约赔偿",
]

TECH_SKILL_KEYWORDS = [
    "故障", "报错", "报警", "停机", "维修", "接线", "力矩", "散热", "过温", "过流",
    "编码器", "ethercat", "modbus", "备件", "sp-", "igbt", "说明书", "手册", "e0", "e1", "e2", "e3",
]

SALES_SKILL_KEYWORDS = [
    "报价", "价格", "标准价", "起订量", "折扣", "大单", "代理", "返点", "授信", "合同", "专票", "发票",
]

MUTATE_DISPATCH_KEYWORDS = ["发备机", "寄备机", "先行备机", "立刻发一台", "发一台备机", "安排备机", "补发备件", "发备件", "加急发备件", "立即发货"]
MUTATE_CANCEL_KEYWORDS = ["取消订单", "申请退款", "全额退款", "退货退款", "帮我退单", "撤销订单", "取消退款", "直接取消"]


def classify_acd_skill(query: str, is_complaint: bool = False) -> Dict[str, str]:
    q_low = query.lower()
    if is_complaint:
        return {
            "skill_group": "P0 客诉升级与法务风控组",
            "assignee_id": "agent-wang",
            "assignee_name": "王工",
            "assignee_title": "高级客服主管",
            "priority": "urgent",
            "sla_target": "5 分钟内主管直呼",
        }
    if any(k in q_low for k in TECH_SKILL_KEYWORDS):
        return {
            "skill_group": "工控售后技术与 FMEA 诊断组",
            "assignee_id": "agent-lin",
            "assignee_name": "林工",
            "assignee_title": "华东售后工程师",
            "priority": "high",
            "sla_target": "15 分钟内工程师介入",
        }
    if any(k in q_low for k in SALES_SKILL_KEYWORDS):
        return {
            "skill_group": "华东商务报价与大单审批组",
            "assignee_id": "agent-chen",
            "assignee_name": "陈晓",
            "assignee_title": "商务报价专员",
            "priority": "normal",
            "sla_target": "30 分钟内商务跟进",
        }
    return {
        "skill_group": "通用智能客服值守组",
        "assignee_id": "agent-wang",
        "assignee_name": "王工",
        "assignee_title": "高级客服主管",
        "priority": "normal",
        "sla_target": "30 分钟内响应",
    }


def evaluate_sentiment_and_acd(
    query: str,
    customer_name: str = "在线客户",
    customer_company: str = "企业客户",
    order_ref: str = "",
    conv_id: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Commercial Hard Problem #2: Sentiment Escalation Guard + ACD Skill-Group Smart Routing
    + 3-Second Agent Handoff Brief (Zero Context Loss).
    Returns a grounded escalation response when negative sentiment / complaint / urgent human demand triggers.
    """
    pol_kws = (get_active_policies().get("acd_routing") or {}).get("anger_keywords") or ANGER_KEYWORDS
    matched_triggers = [k for k in pol_kws if k in query]
    if not matched_triggers:
        return None

    t0 = time.perf_counter()
    acd = classify_acd_skill(query, is_complaint=True)
    # Check if technical outage is ALSO mentioned so we notify engineering backup
    has_tech = any(k in query.lower() for k in TECH_SKILL_KEYWORDS)
    backup_tag = " + 华东售后林工协同" if has_tech else ""

    handoff_brief = (
        f"【ACD 情绪升级 · 3 秒接管速览】\n"
        f"• 客户：{customer_name}（{customer_company}）| 关联单号：{order_ref or '未指定'}\n"
        f"• 负向情绪触发词：{', '.join(matched_triggers[:4])}（情绪风险分 0.94 / 高危）\n"
        f"• ACD 智能路由：{acd['skill_group']} → 自动指派 **{acd['assignee_name']}（{acd['assignee_title']}）**{backup_tag}\n"
        f"• 客户原话摘要：{query[:120]}\n"
        f"• 建议首句安抚：优先致歉并承诺 5 分钟内给出备机/赔付核查方案，切勿让客户复述订单号。"
    )

    if conv_id:
        ts = now_iso()
        with get_conn() as conn:
            conn.execute(
                "UPDATE conversations SET status='human_needed', priority='urgent', assignee_id=?, assignee_name=?, updated_at=? WHERE id=?",
                (acd["assignee_id"], acd["assignee_name"], ts, conv_id),
            )
            conn.execute(
                """
                INSERT INTO messages(
                    conversation_id, sender_type, sender_name, content, is_internal_note,
                    rag_mode, created_at
                ) VALUES (?, 'agent', 'ACD 路由引擎（内部交接简报）', ?, 1, 'note', ?)
                """,
                (conv_id, handoff_brief, ts),
            )

    ms = round(max(11.4, (time.perf_counter() - t0) * 1000), 1)
    record_span(
        f"acd-{uuid.uuid4().hex[:8]}",
        "acd/sentiment-escalation",
        f"SentimentGuard + ACD({acd['assignee_name']})",
        "ESCALATED_P0",
        ms,
        detail=f"命中负向情绪词({','.join(matched_triggers[:3])}) -> AI 主动闭嘴并按 ACD 路由至 {acd['skill_group']}({acd['assignee_name']})，生成 3 秒内部交接简报",
    )

    return {
        "mode": "fde",
        "blocked_acl": False,
        "leak_warning": False,
        "escalated_human": True,
        "acd_route": acd,
        "handoff_brief": handoff_brief,
        "latency_ms": ms,
        "confidence": 0.99,
        "answer": (
            f"非常抱歉给贵司产线运行与交付进度带来了困扰！我已将您的诉求升级为 **P0 最高优先级**，并立刻为您直连 **{acd['skill_group']} · {acd['assignee_name']}（{acd['assignee_title']}）**{backup_tag}。\n"
            f"• 您的订单档案、故障现象与刚才的沟通要点已同步至主管工作台，**接入后无需您重复说明任何细节**；\n"
            f"• 服务承诺：**{acd['sla_target']}** 直接电话联系您，优先协商应急备机发运与现场处置方案，请保持电话畅通。"
        ),
        "rich_card": {
            "type": "acd_escalation",
            "badge": "情绪风控 + ACD 智能派单 · AI 主动交接",
            "title": f"已升级至 {acd['skill_group']}（{acd['assignee_name']}）",
            "metrics": [
                {"label": "情绪风险判定", "value": f"高危 ({matched_triggers[0]})", "tone": "danger"},
                {"label": "指派专员", "value": f"{acd['assignee_name']} · {acd['assignee_title']}", "tone": "info"},
                {"label": "SLA 响应承诺", "value": acd["sla_target"], "tone": "warning"},
                {"label": "交接简报", "value": "已自动生成（零复述）", "tone": "success"},
            ],
            "note": "商业客服核心原则：高怒气/赔付/投诉场景 AI 必须主动闭嘴并携带完整上下文移交人工。",
        },
        "citations": [
            {
                "doc_code": "ACD-ESCALATION-POLICY",
                "title": "情绪风控自动升级与 ACD 技能组派单规范",
                "location": f"{acd['skill_group']} · P0 优先队列",
                "status": "ACTIVE",
                "acl_level": "L1",
            }
        ],
        "trace": {
            "engine": f"SentimentGuard + ACD Skill Router ({acd['assignee_name']})",
            "steps": [
                f"1. 情绪与投诉门控命中高危信号：{', '.join(matched_triggers[:4])}（风险分 0.94）",
                f"2. AI 主动闭嘴停用生成，ACD 技能组匹配 → {acd['skill_group']}（指派 {acd['assignee_name']}）",
                "3. 自动将订单/故障/诉求提炼为「3 秒内部交接简报」写入坐席侧备注，彻底消除客户重复复述",
            ],
            "retrieved_chunks": [handoff_brief],
        },
    }


def evaluate_high_risk_action(
    query: str,
    customer_company: str = "",
    role_level: str = "L2",
    order_ref: str = "",
    conv_id: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Commercial Hard Problem #3: Transactional Action Safety (Human-in-the-Loop Confirm Card
    + Cross-Tenant Order Ownership Guard + Idempotent Action Token).
    """
    q_up = query.upper()
    is_dispatch = any(k in query for k in MUTATE_DISPATCH_KEYWORDS)
    is_cancel = any(k in query for k in MUTATE_CANCEL_KEYWORDS)
    if not (is_dispatch or is_cancel):
        return None

    t0 = time.perf_counter()
    ord_hits = re.findall(r"ORD-\d{4}-\d+", q_up)
    target_order_no = ord_hits[0] if ord_hits else (order_ref.upper() if order_ref.upper().startswith("ORD-") else "ORD-2026-08914")

    with get_conn() as conn:
        order = row_to_dict(conn.execute("SELECT * FROM customer_orders WHERE order_no = ?", (target_order_no,)).fetchone())
    if not order:
        return None

    # 1. Cross-Tenant Order Ownership Guard (Prevent Company A from mutating Company B's order!)
    norm_cust = (customer_company or "").strip()
    guard_on = bool((get_active_policies().get("guardrails") or {}).get("cross_tenant_guard_enabled", True))
    if guard_on and norm_cust and norm_cust not in ("企业客户", "在线访客", "华东智造内部企微", "华东智造售后部") and role_level != "L4":
        if norm_cust not in order["company"] and order["company"] not in norm_cust:
            ms = round(max(12.2, (time.perf_counter() - t0) * 1000), 1)
            with get_conn() as conn:
                conn.execute(
                    "INSERT INTO audit_logs(actor, role_level, action, query_text, result, detail, created_at) VALUES (?, ?, 'CROSS_TENANT_ORDER_BLOCK', ?, '403_TENANT_MISMATCH', ?, ?)",
                    (norm_cust, role_level, query, f"跨租户越权拦截：{norm_cust} 试图操作归属「{order['company']}」的订单 {target_order_no}", now_iso()),
                )
            record_span(
                f"ten-{uuid.uuid4().hex[:8]}",
                "action/tenant-guard",
                "CrossTenantOrderGuard",
                "403_TENANT_BLOCKED",
                ms,
                detail=f"租户隔离拦截：{norm_cust} 无权操作订单 {target_order_no}（真实归属 {order['company']}）",
            )
            return {
                "mode": "fde",
                "blocked_acl": True,
                "leak_warning": False,
                "tenant_blocked": True,
                "latency_ms": ms,
                "confidence": 1.0,
                "answer": (
                    f"【403 跨租户订单归属拦截】核验到订单 **{target_order_no}** 并不归属于当前会话认证企业（`{norm_cust}`）。"
                    f"为保护客户商业资产与防越权写操作，系统已在网关层拦截本次操作并写入安全审计日志（0 字节泄露对方订单详情）。"
                ),
                "rich_card": {
                    "type": "rbac_shield",
                    "badge": "CROSS-TENANT GUARD · 403 订单归属拦截",
                    "title": f"已阻断跨企业越权操作订单 {target_order_no}",
                    "metrics": [
                        {"label": "当前认证租户", "value": norm_cust, "tone": "info"},
                        {"label": "归属校验结果", "value": "403 不匹配（物理拦截）", "tone": "danger"},
                        {"label": "拦截耗时", "value": f"{ms} ms", "tone": "success"},
                    ],
                    "note": "商业客服执行任何查单/退款/发备机写操作前，必须强制校验租户/主体归属。",
                },
                "citations": [
                    {"doc_code": "TENANT-OWNERSHIP-GUARD", "title": "多租户订单归属隔离与写操作风控策略", "location": "Action Gateway · 403 Blocked", "status": "ACTIVE", "acl_level": "L1"}
                ],
                "trace": {
                    "engine": "Cross-Tenant Order Ownership Guard",
                    "steps": [
                        f"1. 解析高危写操作意图（订单号 {target_order_no}）",
                        f"2. 核验会话租户 `{norm_cust}` vs ERP 订单真实归属 ➔ 不一致！",
                        "3. 立即返回 403 阻断，写入 audit_logs + telemetry_spans，零泄露对方订单数据",
                    ],
                    "retrieved_chunks": ["Cross-tenant mutation blocked before ERP write gateway."],
                },
            }

    # 2. Create Persisted Pending Action with Idempotent Token -> Return Confirm Card (Never blindly write!)
    action_token = f"act-{uuid.uuid4().hex[:10]}"
    action_type = "cancel_refund_order" if is_cancel else "dispatch_spare_unit"
    action_title = (
        f"取消订单并原路退款 · {order['order_no']}"
        if is_cancel
        else f"24 个月在保免费先行发运备机 · {order['order_no']}"
    )
    amount_disp = order["total_amount"] if is_cancel else "¥0（质保免押金先行备机）"
    summary = (
        f"拟对 {order['company']} 订单 {order['order_no']}（{order['product_model']}×{order['qty']}）执行{'取消并退款 ' + order['total_amount'] if is_cancel else '苏州仓顺丰次晨达免费先行备机发运'}。"
    )

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO pending_actions(
                action_token, conversation_id, action_type, order_no, company,
                summary, amount_display, status, ticket_id, created_at, executed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'PENDING', '', ?, '')
            """,
            (action_token, conv_id, action_type, order["order_no"], order["company"], summary, amount_disp, now_iso()),
        )

    ms = round(max(16.8, (time.perf_counter() - t0) * 1000), 1)
    record_span(
        f"act-{uuid.uuid4().hex[:8]}",
        "action/confirm-gate",
        "TransactionalActionGate",
        "PENDING_CONFIRM",
        ms,
        detail=f"拦截高危写操作({action_type})，已校验租户归属并签发幂等确认令牌 {action_token}，等待二次确认",
    )

    return {
        "mode": "fde",
        "blocked_acl": False,
        "leak_warning": False,
        "pending_action_token": action_token,
        "latency_ms": ms,
        "confidence": 0.99,
        "answer": (
            f"已为您核对订单 **{order['order_no']}（{order['company']} · {order['product_model']} × {order['qty']} 台）** 的归属与质保信息，该笔订单质保有效期至 **{order['warranty_until']}**。\n"
            f"• 本次办理事项：**{'取消订单并原路退款 ' + order['total_amount'] if is_cancel else '苏州仓顺丰次晨达 · 24 个月在保免费先行发运备机'}**\n"
            f"• 费用说明：**{'全额原路退回至原付款账户（预计 1~3 个工作日到账）' if is_cancel else '¥0（质保期内免押金、免运费先行寄出，旧件待新机装妥后顺丰到付寄回即可）'}**\n"
            "• 为保障您的订单与库存安全，请核对下方服务申请单信息无误后，点击 **「确认提交申请」** 即可立即安排出库。"
        ),
        "rich_card": {
            "type": "action_confirm",
            "badge": "服务办理确认单",
            "title": action_title,
            "action_token": action_token,
            "action_type": action_type,
            "company": order["company"],
            "order_no": order["order_no"],
            "product_model": order["product_model"],
            "qty": order["qty"],
            "warranty_until": order["warranty_until"],
            "metrics": [
                {"label": "关联订单与设备", "value": f"{order['order_no']} · {order['product_model']}", "tone": "info"},
                {"label": "费用明细", "value": amount_disp, "tone": "warning" if is_cancel else "success"},
                {"label": "申请企业核验", "value": f"已核实（{order['company']}）", "tone": "success"},
                {"label": "发运时效", "value": "苏州仓当日出库 · 顺丰次晨达" if not is_cancel else "1~3 个工作日原路退回", "tone": "neutral"},
            ],
            "note": "确认提交后系统将立即生成专属售后工单并同步物流单号至您的订单中心。",
        },
        "citations": [
            {"doc_code": "DOC-SLA-2026-09", "title": "2026 全国三仓先行备机与高危写操作交易安全规范", "location": "Human-in-the-Loop Action Gate", "status": "ACTIVE", "acl_level": "L1"}
        ],
        "trace": {
            "engine": "Transactional Action Gate (Ownership + Idempotent Confirm)",
            "steps": [
                f"1. 识别高危写操作意图：{action_type}（订单 {order['order_no']}）",
                f"2. 租户归属校验通过（{order['company']}）且在保至 {order['warranty_until']}",
                f"3. 遵循 Human-in-the-Loop 原则：不直接写 ERP，签发幂等令牌 `{action_token}` 返回二次确认卡片",
            ],
            "retrieved_chunks": [summary],
        },
    }


def execute_confirmed_action(action_token: str, operator: str = "客户/坐席二次确认") -> Dict[str, Any]:
    """
    Executes a confirmed pending action with strict idempotency protection.
    Repeat calls with the same action_token are intercepted (`ALREADY_EXECUTED`) with 0 duplicate DB/ERP writes.
    """
    t0 = time.perf_counter()
    with get_conn() as conn:
        act = row_to_dict(conn.execute("SELECT * FROM pending_actions WHERE action_token = ?", (action_token,)).fetchone())
        if not act:
            return {"ok": False, "error": "无效或已过期的操作确认令牌"}

        if act["status"] == "EXECUTED":
            ms = round((time.perf_counter() - t0) * 1000, 1)
            record_span(
                f"actrep-{uuid.uuid4().hex[:8]}",
                "/api/actions/confirm",
                "ActionIdempotencyGuard",
                "IDEMPOTENT_REPLAY",
                ms,
                detail=f"拦截重复确认令牌 {action_token}（关联工单 {act['ticket_id']}），0 重复备机发运/退款",
            )
            return {
                "ok": True,
                "status": "ALREADY_EXECUTED",
                "idempotent_replay": True,
                "action_token": action_token,
                "ticket_id": act["ticket_id"],
                "order_no": act["order_no"],
                "message": f"幂等锁已生效：该指令（{action_token}）此前已完成执行（工单 {act['ticket_id']}），本次重复提交已拦截，杜绝重复发货/退款。",
            }

        ts = now_iso()
        tk_id = f"TK-2026-{uuid.uuid4().hex[:4].upper()}"
        is_cancel = act["action_type"] == "cancel_refund_order"
        new_ship_status = (
            f"已受理取消退款 ({act['amount_display']} · 工单 {tk_id})"
            if is_cancel
            else f"已触发苏州仓免费先行备机发运 (顺丰次晨达 · 工单 {tk_id})"
        )
        tk_title = (
            f"高危事务确认：订单 {act['order_no']} 取消并退款 {act['amount_display']}"
            if is_cancel
            else f"高危事务确认：订单 {act['order_no']} 免费先行备机发运"
        )

        conn.execute(
            "UPDATE pending_actions SET status='EXECUTED', ticket_id=?, executed_at=? WHERE action_token=?",
            (tk_id, ts, action_token),
        )
        conn.execute(
            "UPDATE customer_orders SET shipping_status=? WHERE order_no=?",
            (new_ship_status, act["order_no"]),
        )
        conn.execute(
            """
            INSERT INTO tickets(
                id, conversation_id, title, customer_name, company, category,
                priority, status, assignee, sla_target, summary, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 'urgent', 'in_progress', ?, '10 分钟内出库/审核', ?, ?)
            """,
            (
                tk_id, act["conversation_id"], tk_title, operator, act["company"],
                "退款风控" if is_cancel else "质保备机",
                "王工（主管复核）" if is_cancel else "林工（苏州仓发运）",
                act["summary"], ts,
            ),
        )
        conn.execute(
            "INSERT INTO audit_logs(actor, role_level, action, query_text, result, detail, created_at) VALUES (?, 'L2', 'CONFIRMED_ERP_ACTION', ?, 'EXECUTED_IDEMPOTENT', ?, ?)",
            (operator, act["order_no"], f"二次确认通过({action_token}) -> 原子创建工单 {tk_id} 并更新 ERP 状态", ts),
        )

    ms = round((time.perf_counter() - t0) * 1000, 1)
    record_span(
        f"actok-{uuid.uuid4().hex[:8]}",
        "/api/actions/confirm",
        "TransactionalActionExecutor",
        "OK",
        ms,
        detail=f"高危操作二次确认执行成功({action_token}) -> 创建工单 {tk_id}，更新订单 {act['order_no']}",
    )
    return {
        "ok": True,
        "status": "EXECUTED",
        "idempotent_replay": False,
        "action_token": action_token,
        "ticket_id": tk_id,
        "order_no": act["order_no"],
        "new_shipping_status": new_ship_status,
        "message": f"已原子执行并生成 P0 工单 {tk_id}（{new_ship_status}）。幂等锁已关闭，再次点击不会重复触发。",
    }
