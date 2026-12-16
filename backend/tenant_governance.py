import uuid
from typing import Any, Dict, List

from .database import get_conn, get_setting, now_iso, row_to_dict, rows_to_list, set_setting

DEFAULT_TENANTS = [
    {
        "id": "tenant-hongda",
        "name": "宏达机电制造集团",
        "industry": "工业自动化 / 高端装备",
        "plan_tier": "企业旗舰版 (Enterprise)",
        "deploy_mode": "saas_multitenant",
        "qps_quota": 120,
        "monthly_token_quota": 8000000,
        "compliance_pack": "工业安全红线 + 跨租户订单物理隔离",
        "default_lang": "zh",
        "llm_endpoint": "DeepSeek V4.1 Flash（华东加密专线）",
        "data_residency": "阿里云杭州金融云隔离区（tenant_id 强过滤）",
        "status": "active",
    },
    {
        "id": "tenant-huatai",
        "name": "华泰普惠金融科技",
        "industry": "持牌金融 / 财富消保",
        "plan_tier": "私有化金融专享版 (Private)",
        "deploy_mode": "private_onprem",
        "qps_quota": 200,
        "monthly_token_quota": 20000000,
        "compliance_pack": "金融消保强合规（禁保本承诺 + 12378 预警 + 双录审计）",
        "default_lang": "zh",
        "llm_endpoint": "客户内网 vLLM（Qwen2.5-72B / DeepSeek 私有权重 · 零公网出境）",
        "data_residency": "客户上海自建 IDC 机房（自有 KMS 落盘加密）",
        "status": "active",
    },
    {
        "id": "tenant-global",
        "name": "Aether Global EU GmbH",
        "industry": "出海跨境 / 欧洲机电分销",
        "plan_tier": "国际多语言版 (Global)",
        "deploy_mode": "saas_multitenant",
        "qps_quota": 150,
        "monthly_token_quota": 12000000,
        "compliance_pack": "GDPR 最小化数据留存 + EN/JA/ES 实时双语互译",
        "default_lang": "en",
        "llm_endpoint": "Frankfurt Region Gateway（PII 出境零明文）",
        "data_residency": "EU-Central 法兰克福合规节点（30天自动脱敏归档）",
        "status": "active",
    },
]


def seed_tenants() -> None:
    ts = now_iso()
    with get_conn() as conn:
        cnt = conn.execute("SELECT COUNT(*) AS c FROM tenants").fetchone()["c"]
        if cnt == 0:
            for t in DEFAULT_TENANTS:
                conn.execute(
                    """
                    INSERT INTO tenants(
                        id, name, industry, plan_tier, deploy_mode, qps_quota,
                        monthly_token_quota, compliance_pack, default_lang,
                        llm_endpoint, data_residency, status, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        t["id"], t["name"], t["industry"], t["plan_tier"], t["deploy_mode"],
                        t["qps_quota"], t["monthly_token_quota"], t["compliance_pack"],
                        t["default_lang"], t["llm_endpoint"], t["data_residency"], t["status"], ts,
                    ),
                )


def get_governance_overview() -> Dict[str, Any]:
    seed_tenants()
    active_mode = get_setting("deploy_architecture_mode", "saas_multitenant")
    private_endpoint = get_setting("private_llm_endpoint", "http://10.88.0.24:8000/v1 (内网 vLLM 私有集群)")
    zero_egress = get_setting("private_zero_egress", "1") == "1"
    kms_key_id = get_setting("private_kms_key", "kms-cn-hangzhou-aether-9f2a (已启用 AES-256-GCM)")

    with get_conn() as conn:
        tenants = rows_to_list(conn.execute("SELECT * FROM tenants ORDER BY created_at ASC").fetchall())

    comparison = [
        {"dim": "数据边界与隔离", "saas": "逻辑+向量分区强隔离（tenant_id + Pre-Retrieval ACL）", "private": "物理单租户整套部署于客户 VPC/内网 IDC，数据零出境"},
        {"dim": "大模型推理引擎", "saas": "多云主备路由（DeepSeek Flash + 百炼 Qwen 自动熔断）", "private": "对接客户内网 vLLM / SGLang 私有化权重，断网可运行"},
        {"dim": "发布与迭代节奏", "saas": "灰度滚动升级 + 策略热更新（周级迭代，0 停机）", "private": "Docker Compose / Helm Chart 季度稳定基线包 + 热补丁"},
        {"dim": "合规与密钥归属", "saas": "平台托管 KMS + PII 实时脱敏审计", "private": "客户自有 KMS 密钥 + 金融消保双录 + 等保三级审计日志"},
    ]

    return {
        "active_mode": active_mode,
        "private_config": {
            "llm_endpoint": private_endpoint,
            "zero_egress": zero_egress,
            "kms_key_id": kms_key_id,
            "pg_isolation": "本地独立 PostgreSQL 16 + 原生 GIN 倒排 + Qdrant 单机隔离",
        },
        "tenants": tenants,
        "comparison": comparison,
    }


def update_deploy_mode(mode: str, llm_endpoint: str = "", zero_egress: bool = True, operator: str = "王工 · 架构管理员") -> Dict[str, Any]:
    if mode not in ("saas_multitenant", "private_onprem"):
        mode = "saas_multitenant"
    set_setting("deploy_architecture_mode", mode)
    if llm_endpoint:
        set_setting("private_llm_endpoint", llm_endpoint.strip())
    set_setting("private_zero_egress", "1" if zero_egress else "0")
    ts = now_iso()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO audit_logs(actor, role_level, action, query_text, result, detail, created_at) VALUES (?, 'L4', 'DEPLOY_MODE_SWITCH', ?, '200_OK', ?, ?)",
            (operator, mode, f"切换双形态架构视图为 {mode}（内网零出境={zero_egress}）", ts),
        )
    return get_governance_overview()


def create_tenant(payload: Dict[str, Any]) -> Dict[str, Any]:
    seed_tenants()
    tid = f"tenant-{uuid.uuid4().hex[:6]}"
    ts = now_iso()
    name = (payload.get("name") or "新签约企业租户").strip()
    industry = (payload.get("industry") or "工业制造 / 科技").strip()
    deploy_mode = payload.get("deploy_mode") if payload.get("deploy_mode") in ("saas_multitenant", "private_onprem") else "saas_multitenant"
    plan_tier = "私有化专享版 (Private)" if deploy_mode == "private_onprem" else "企业标准版 (SaaS)"
    qps = max(10, int(payload.get("qps_quota") or 100))
    comp_pack = (payload.get("compliance_pack") or "标准合规 + PII 脱敏 + 跨租户隔离").strip()
    lang = (payload.get("default_lang") or "zh").strip()
    endpoint = "客户内网 vLLM（零公网出境）" if deploy_mode == "private_onprem" else "DeepSeek V4.1 Flash（多云主备）"
    residency = "客户自有内网 IDC" if deploy_mode == "private_onprem" else "阿里云华东隔离区"

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO tenants(
                id, name, industry, plan_tier, deploy_mode, qps_quota,
                monthly_token_quota, compliance_pack, default_lang,
                llm_endpoint, data_residency, status, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, 10000000, ?, ?, ?, ?, 'active', ?)
            """,
            (tid, name, industry, plan_tier, deploy_mode, qps, comp_pack, lang, endpoint, residency, ts),
        )
    return {"ok": True, "id": tid, "overview": get_governance_overview()}
