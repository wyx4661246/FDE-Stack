import copy
import json
from typing import Any, Dict

from .database import get_conn, now_iso
from .resilience import CB_BACKUP_LLM, CB_PRIMARY_LLM, CB_QDRANT, RATE_LIMITER

DEFAULT_POLICIES: Dict[str, Any] = {
    "guardrails": {
        "cb_failure_threshold": 2,
        "cb_recovery_sec": 18,
        "rate_limit_qps": 120,
        "pii_redaction_enabled": True,
        "critic_strict_mode": True,
        "cross_tenant_guard_enabled": True,
        "min_confidence_refusal": 0.24,
        "max_agent_hops": 2,
    },
    "agents": {
        "SupervisorRouterAgent": {
            "enabled": True,
            "role": "总控路由与 DAG 规划器",
            "model": "deepseek-flash",
            "prompt": "分析客户多意图诉求，拆解并行子任务并分派至图谱排障、ERP查单、技术说明书核价专家，严控跳数 ≤ 2。",
            "tools": ["intent.classify_dag", "rbac.verify_partition", "pii.redact_transit"],
        },
        "GraphDiagAgent": {
            "enabled": True,
            "role": "GraphRAG 故障图谱专家",
            "model": "SQL WITH RECURSIVE + DeepSeek",
            "prompt": "沿 订单→设备→部件→故障码→原厂备件→质保政策 执行 2~3 跳图谱推理，输出精确万用表阈值与备件 SKU。",
            "tools": ["kg.traverse_multihop", "fmea.lookup_fault"],
        },
        "ErpOrderToolAgent": {
            "enabled": True,
            "role": "ERP 订单与交易风控专家",
            "model": "SQL Tool + Ownership Guard",
            "prompt": "实时核验订单物流、13% 专票、24 个月质保有效期，并在任何写操作前强制校验跨租户归属与签发幂等确认单。",
            "tools": ["erp.get_order", "erp.verify_tenant", "action.issue_confirm_token"],
        },
        "ManualSpecAgent": {
            "enabled": True,
            "role": "6,376 切片倒排与核价专家",
            "model": "PG GIN / SQLite FTS5 + Qdrant",
            "prompt": "通过原生倒排索引与结构化报价表精准查取接线力矩、散热净空、Modbus 寄存器与阶梯报价，L4 底价自动脱敏。",
            "tools": ["inverted_index.search_chunks", "pricing.lookup_table", "qdrant.search_active"],
        },
        "CriticGroundingAgent": {
            "enabled": True,
            "role": "防幻觉数值核验与安全审查员",
            "model": "Deterministic Rule + LLM Critic",
            "prompt": "逐项比对生成回复中的金额、SKU、力矩/电压阈值与检索原文是否 100% 匹配，阻断任何越权泄露与编造数字。",
            "tools": ["critic.verify_numbers", "critic.verify_rbac_zero_leak"],
        },
    },
    "acd_routing": {
        "anger_keywords": [
            "投诉", "12315", "起诉", "曝光", "骗子", "垃圾", "太差", "退钱", "赔钱",
            "停产损失", "损失谁赔", "找你们领导", "找领导", "叫你们经理", "马上转人工",
            "别用机器人", "耽误工期",
        ],
        "complaint_assignee": "agent-wang|王工|P0 客诉升级与法务风控组|5 分钟内主管直呼",
        "tech_assignee": "agent-lin|林工|工控售后技术与 FMEA 诊断组|15 分钟内工程师介入",
        "sales_assignee": "agent-chen|陈晓|华东商务报价与大单审批组|30 分钟内商务跟进",
    },
    "rbac_matrix": [
        {"role": "L1", "label": "新入职实习生 / 公开访客", "docs": "L1 公开手册/SOP/安全红线", "pricing": "仅公开标准价（底价脱敏）", "orders": "仅本人绑定订单", "l4_secret": "403 物理拦截"},
        {"role": "L2", "label": "普通客户 / 采购 / 一线员工", "docs": "L1 + L2 报价表/备件/上门费", "pricing": "渠道标准价 + MOQ（底价脱敏）", "orders": "仅本企业租户订单", "l4_secret": "403 物理拦截"},
        {"role": "L3", "label": "VIP 渠道客户 / 部门主管", "docs": "L1~L3（含代理返点与授信）", "pricing": "阶梯折扣 + 返点政策", "orders": "本大区/本企业订单", "l4_secret": "403 物理拦截"},
        {"role": "L4", "label": "总监 / 高管 / 系统管理员", "docs": "L1~L4 全分区开放", "pricing": "含大客户特批底价与 BOM 成本", "orders": "全库订单审计只读", "l4_secret": "授权放行并留痕"},
    ],
}

_ACTIVE_POLICIES: Dict[str, Any] = copy.deepcopy(DEFAULT_POLICIES)


def _apply_runtime_policies(pol: Dict[str, Any]) -> None:
    g = pol.get("guardrails", {})
    ft = max(1, int(g.get("cb_failure_threshold", 2)))
    rec = max(5.0, float(g.get("cb_recovery_sec", 18)))
    qps = max(5.0, float(g.get("rate_limit_qps", 120)))

    CB_PRIMARY_LLM.failure_threshold = ft
    CB_PRIMARY_LLM.recovery_sec = rec
    CB_BACKUP_LLM.failure_threshold = ft
    CB_BACKUP_LLM.recovery_sec = rec
    CB_QDRANT.failure_threshold = max(ft, 3)
    CB_QDRANT.recovery_sec = rec
    RATE_LIMITER.configure(qps=qps, burst=qps * 1.5)


def load_studio_policies() -> Dict[str, Any]:
    global _ACTIVE_POLICIES
    merged = copy.deepcopy(DEFAULT_POLICIES)
    try:
        with get_conn() as conn:
            rows = conn.execute("SELECT policy_key, policy_json FROM studio_policies").fetchall()
        for r in rows:
            key = r["policy_key"]
            val = json.loads(r["policy_json"])
            if key in merged and isinstance(merged[key], dict) and isinstance(val, dict):
                merged[key].update(val)
            else:
                merged[key] = val
    except Exception:
        pass
    _ACTIVE_POLICIES = merged
    _apply_runtime_policies(_ACTIVE_POLICIES)
    return copy.deepcopy(_ACTIVE_POLICIES)


def get_active_policies() -> Dict[str, Any]:
    return _ACTIVE_POLICIES


def save_studio_policies(patch: Dict[str, Any], operator: str = "王工 · 架构管理员") -> Dict[str, Any]:
    global _ACTIVE_POLICIES
    cur = copy.deepcopy(_ACTIVE_POLICIES)
    ts = now_iso()
    with get_conn() as conn:
        for k in ("guardrails", "agents", "acd_routing", "rbac_matrix"):
            if k in patch and patch[k] is not None:
                if isinstance(cur.get(k), dict) and isinstance(patch[k], dict):
                    cur[k].update(patch[k])
                else:
                    cur[k] = patch[k]
                conn.execute(
                    """
                    INSERT INTO studio_policies(policy_key, policy_json, updated_by, updated_at)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(policy_key) DO UPDATE SET policy_json=excluded.policy_json, updated_by=excluded.updated_by, updated_at=excluded.updated_at
                    """,
                    (k, json.dumps(cur[k], ensure_ascii=False), operator, ts),
                )
        conn.execute(
            "INSERT INTO audit_logs(actor, role_level, action, query_text, result, detail, created_at) VALUES (?, 'L4', 'POLICY_STUDIO_HOT_RELOAD', ?, '200_APPLIED', ?, ?)",
            (operator, ",".join(patch.keys()), f"策略编排台热更新生效（无需重启）：熔断阈值={cur['guardrails']['cb_failure_threshold']}, 限流QPS={cur['guardrails']['rate_limit_qps']}, PII脱敏={cur['guardrails']['pii_redaction_enabled']}, Critic强校验={cur['guardrails']['critic_strict_mode']}", ts),
        )
    _ACTIVE_POLICIES = cur
    _apply_runtime_policies(_ACTIVE_POLICIES)
    return copy.deepcopy(_ACTIVE_POLICIES)
