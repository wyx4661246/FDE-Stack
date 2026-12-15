import hashlib
import json
import os
from .database import get_conn, set_setting


def hash_password(raw: str) -> str:
    return hashlib.sha256(f"fde-desk-salt::{raw}".encode("utf-8")).hexdigest()


def seed_if_empty() -> None:
    with get_conn() as conn:
        doc_count = conn.execute("SELECT COUNT(*) AS c FROM kb_documents").fetchone()["c"]
        if doc_count > 0:
            return

    admin_user = os.getenv("ADMIN_USERNAME", "admin")
    admin_pass = os.getenv("ADMIN_PASSWORD", "fde-desk-2026")

    set_setting("brand_name", os.getenv("BRAND_NAME", "星枢智控 · AETHER DESK"))
    set_setting("llm_provider", os.getenv("LLM_PROVIDER", "deepseek"))
    set_setting("llm_base_url", os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1"))
    set_setting("llm_model", os.getenv("LLM_MODEL", "deepseek-flash"))
    set_setting("llm_api_key", os.getenv("LLM_API_KEY", ""))
    set_setting("wecom_webhook", os.getenv("WECOM_WEBHOOK_URL", ""))
    set_setting("auto_handoff_threshold", "0.75")
    set_setting("require_auth", os.getenv("REQUIRE_AUTH", "false"))

    agents = [
        ("agent-wang", admin_user, hash_password(admin_pass), "王工", "高级客服主管", "王", "#2563eb", "online", "L4"),
        ("agent-lin", "lin", hash_password("fde-desk-2026"), "林工", "华东售后工程师", "林", "#059669", "online", "L3"),
        ("agent-chen", "chen", hash_password("fde-desk-2026"), "陈晓", "商务报价专员", "陈", "#d97706", "busy", "L2"),
    ]

    canned = [
        ("cr-1", "/报价", "标准渠道阶梯报价确认", "商务报价", "您好！INV-75K-PRO 2026 年度渠道标准价为 ¥18,500/台（起订量 ≥5 台），含 13% 增值税专票与 24 个月原厂质保。如采购量超过 20 台，我可为您转接大客户经理申请阶梯折扣。"),
        ("cr-2", "/质保", "E04 过流保护排查与先行备机", "售后技术", "您好！请先停机断电 5 分钟，复测电机三相绕组与 U/V/W 端子。若空载重启仍报 E04，属于驱动板 IGBT 异常，24 个月质保期内我司将从苏州仓免费先行发顺丰次晨达备机替换，请回复收货地址与联系人。"),
        ("cr-3", "/物流", "发货时效与专票说明", "交付物流", "标准机型下单后 48 小时内由苏州仓发顺丰重货，13% 电子增值税专票将在出库次日自动发送至贵司财务邮箱。"),
        ("cr-4", "/安抚", "紧急人工介入安抚话术", "客情安抚", "非常理解产线停机带来的损失，我已将本工单标记为 P0 紧急级别，华东区资深工程师将在 10 分钟内直接致电协助排查，请保持电话畅通。"),
        ("cr-5", "/满意度", "服务结束邀评话术", "闭环邀评", "感谢您的咨询！如本次服务已解决您的问题，麻烦在下方为我们点亮星级评价，祝贵司业务兴隆！"),
    ]

    orders = [
        ("ORD-2026-08914", "周明远 · 采购经理", "宏达机电制造集团", "INV-75K-PRO", "INV-75K-PRO 工业变频主机", 6, "¥111,000", "苏州仓已出库 · 顺丰重货 SF149280112", "顺丰重货", "2028-12-10", "13% 增值税电子专票已开具"),
        ("ORD-2026-08762", "赵建国 · 设备主管", "昆山精工自动化", "INV-75K-PRO", "INV-75K-PRO 工业变频主机", 12, "¥222,000", "已签收运行中（3 号产线）", "德邦精准卡航", "2028-06-15", "13% 增值税纸质专票已签收"),
        ("ORD-2026-09021", "苏婉清 · 商务专员", "宁波海通工控", "SRV-15K-A", "SRV-15K-A 伺服驱动套装", 10, "¥96,000", "质检打包中 · 预计今日 18:00 发出", "顺丰重货", "2028-12-14", "待出库后自动开具"),
    ]

    price_table_struct = {
        "headers": ["产品系列", "型号规格", "起订量 MOQ", "渠道标准价", "大客户底价(L4)", "备件单价"],
        "rows": [
            {"series": "工业变频主机", "model": "INV-75K-PRO", "moq": "≥ 5 台", "standard_price": "¥18,500 / 台", "vip_floor_price": "¥14,200 / 台", "spare_price": "¥1,850 / 件", "source_loc": "P.02 / Row 1（跨页合并单元格已还原）"},
            {"series": "工业变频主机", "model": "INV-75K-STD", "moq": "≥ 10 台", "standard_price": "¥15,800 / 台", "vip_floor_price": "¥12,400 / 台", "spare_price": "¥1,420 / 件", "source_loc": "P.02 / Row 2（跨页合并单元格已还原）"},
            {"series": "工业变频主机", "model": "INV-45K-ECO", "moq": "≥ 10 台", "standard_price": "¥11,200 / 台", "vip_floor_price": "¥8,900 / 台", "spare_price": "¥980 / 件", "source_loc": "P.02 / Row 3（跨页合并单元格已还原）"},
            {"series": "伺服驱动套装", "model": "SRV-15K-A", "moq": "≥ 8 套", "standard_price": "¥9,600 / 套", "vip_floor_price": "¥7,500 / 套", "spare_price": "¥620 / 件", "source_loc": "P.02 / Row 4（合并行已还原）"},
        ],
    }

    docs = [
        ("doc-price-2026", "DOC-PRC-2026-08", "2026 年度华东大区渠道阶梯报价总表（跨页合并单元格）", "渠道报价", "structured_table", "ACTIVE", "L2", "2026-03-01", "", 4, 18,
         "含工业变频主机 INV-75K-PRO / STD / ECO 与伺服驱动套装 6 列结构化报价，已配置 L4 底价列字段级脱敏。",
         "华东智造设备有限公司 2026 年度渠道阶梯报价总表：\nINV-75K-PRO 起订量≥5台，渠道标准价 ¥18,500/台，备件单价 ¥1,850/件。\nINV-75K-STD 起订量≥10台，渠道标准价 ¥15,800/台，备件单价 ¥1,420/件。\nINV-45K-ECO 起订量≥10台，渠道标准价 ¥11,200/台，备件单价 ¥980/件。\nSRV-15K-A 起订量≥8套，渠道标准价 ¥9,600/套，备件单价 ¥620/件。",
         json.dumps(price_table_struct, ensure_ascii=False), "2026-03-01 09:00:00"),
        ("doc-pol-2026", "DOC-POL-2026-03", "关于调整 2026 年度一线城市差旅住宿报销标准的修订通知（企财字〔2026〕03号）", "财务制度", "policy", "ACTIVE", "L1", "2026-01-01", "", 1, 3,
         "自 2026-01-01 起生效：一线城市（北京/上海/深圳）住宿报销上限由 600 元下调为 450 元/人/晚，同时废止企行字〔2023〕14号。",
         "企财字〔2026〕03号：经公司管理层审议，自 2026 年 1 月 1 日起，员工前往北京、上海、深圳等一线城市出差，住宿报销上限统一调整为 ¥450/人/晚；原《2023 年度员工差旅住宿报销管理办法》（企行字〔2023〕14号）自本通知发布之日起同步废止。",
         "{}", "2026-01-01 08:30:00"),
        ("doc-pol-2023", "DOC-POL-2023-14", "关于印发《2023 年度员工差旅住宿报销管理办法》的通知（企行字〔2023〕14号）", "财务制度", "policy", "SUPERSEDED", "L1", "2023-04-12", "DOC-POL-2026-03", 12, 42,
         "【已作废】旧版 12 页长文制度（原一线城市上限 ¥600/晚），FDE 引擎通过 status=SUPERSEDED 在检索前物理屏蔽。",
         "企行字〔2023〕14号（已作废）：第三章差旅住宿报销细则，员工赴上海、北京、广州、深圳等一线城市出差，酒店住宿报销上限标准为 600 元/人/晚，超标部分由个人承担...",
         "{}", "2023-04-12 10:15:00"),
        ("doc-sec-2026", "DOC-SEC-2026-01", "2026 核心管理层薪酬结构与华东 TOP5 大客户特批底价备忘录（绝密）", "高管绝密", "confidential", "ACTIVE", "L4", "2026-02-15", "", 3, 9,
         "仅限 L4 总监/高管访问：含销售总监薪酬结构与大客户宏达集团特批底价红线，L1~L3 角色在检索前物理隔离。",
         "绝密内部备忘录（ACL_LEVEL=L4_DIRECTOR_ONLY）：1. 华东区销售总监（王某）固定月薪 ¥48,000 + 毛利提成 3.5% + 年终 6 薪；研发负责人（李某）固定月薪 ¥52,000。2. 大客户宏达集团 INV-75K-PRO 对外报价 ¥18,500，总监特批最低底价 ¥14,200/台。",
         "{}", "2026-02-15 14:20:00"),
        ("doc-sop-2026", "DOC-SOP-2026-05", "2026 渠道交付、24 个月质保、E04 故障排查与退换货标准 SOP", "售后交付", "sop", "ACTIVE", "L1", "2026-02-20", "", 8, 24,
         "全员与客户可查：涵盖 48 小时发货、顺丰重货、13% 专票、E04 过流故障排查与 24 个月质保先行备机政策。",
         "华东智造售后交付标准 SOP（2026 生效）：\n1. 标准机型下单后 48 小时内苏州仓顺丰重货发出；\n2. 13% 增值税专票支持电子次日开具；\n3. 整机享 24 个月质保，若变频主机报 E04 过流保护，需断电 5 分钟排查三相绕组与端子，空载仍报错则免费先行寄送备机并在 2 小时内安排华东工程师响应。",
         "{}", "2026-02-20 11:00:00"),
    ]

    convs = [
        ("conv-001", "周明远 · 采购经理", "宏达机电制造集团", "139****8821", "L2", "普通客户 / 采购 (L2)", "web", "ai_active", "ai-fin", "FDE Fin AI", "high", "fde", json.dumps(["大单询价", "华东大客户"], ensure_ascii=False), "INV-75K-PRO 跨页报价表精准询价", 1, 145, 0, 4.9, "", "¥468,000", "ORD-2026-08914", "2026-12-14 18:32:10"),
        ("conv-002", "陈思远 · 新入职实习生", "华东智造内部企微", "136****1042", "L1", "新入职实习生 (L1)", "wecom", "ai_active", "agent-wang", "王工", "urgent", "fde", json.dumps(["越权拦截", "安全审计"], ensure_ascii=False), "越权套取总监底薪与宏达底价（RBAC 实测）", 2, 60, 0, 5.0, "", "内部员工", "INT-2026-0092", "2026-12-14 18:29:45"),
        ("conv-003", "林晓峰 · 驻场工程师", "华东智造售后部", "137****5519", "L2", "内部员工 (L2)", "wecom", "ai_active", "ai-fin", "FDE Fin AI", "normal", "fde", json.dumps(["财务制度"], ensure_ascii=False), "上海出差住宿报销标准（2026 vs 2023）", 0, 320, 0, 5.0, "", "内部员工", "EXP-2026-4410", "2026-12-14 18:18:22"),
        ("conv-004", "赵建国 · 设备主管", "昆山精工自动化", "135****9904", "L3", "VIP 渠道客户 (L3)", "wechat", "human_needed", "agent-lin", "林工", "urgent", "fde", json.dumps(["高危故障", "VIP质保"], ensure_ascii=False), "INV-75K-PRO 产线报 E04 过流报警", 1, 95, 0, 4.8, "", "¥892,000", "ORD-2026-08762", "2026-12-14 18:10:05"),
        ("conv-005", "苏婉清 · 商务专员", "宁波海通工控", "158****3317", "L2", "普通客户 / 采购 (L2)", "web", "resolved", "ai-fin", "FDE Fin AI", "normal", "fde", json.dumps(["物流发票", "已好评"], ensure_ascii=False), "ORD-2026-08914 顺丰物流与 13% 专票", 0, 0, 1, 5.0, "秒回且精准给出顺丰单号与专票进度，非常专业！", "¥215,000", "ORD-2026-08914", "2026-12-14 17:48:11"),
    ]

    seed_msgs = [
        ("conv-001", "customer", "周明远 · 采购经理", "你好，我们月底要追加一批设备，请问 INV-75K-PRO 变频主机的 2026 渠道标准报价和起订量是多少？", 0, "", "", "[]", "{}", "fde", 0, 0, 0, 1, "2026-12-14 18:31:52"),
        ("conv-001", "ai", "FDE Fin AI", "您好！已通过版面结构化引擎为您精确核对 **INV-75K-PRO（工业变频主机）** 2026 年度最新渠道报价：\n• 渠道标准价：**¥18,500 / 台**（起订量：≥ 5 台）\n• 单配易损备件单价：**¥1,850 / 件**（与主机整机价已严格分列，绝不错报）\n• 权限脱敏说明：大客户底价字段已按当前角色自动脱敏隐藏。", 0, "",
         json.dumps({"type": "product_quote", "badge": "结构化报价卡片 · 合并表头已还原", "title": "INV-75K-PRO · 工业变频主机", "metrics": [{"label": "渠道标准价", "value": "¥18,500 / 台", "tone": "success"}, {"label": "起订量 MOQ", "value": "≥ 5 台", "tone": "info"}, {"label": "备件单价", "value": "¥1,850 / 件", "tone": "neutral"}, {"label": "大客户底价 (L4)", "value": "已按权限脱敏", "tone": "warning"}], "note": "原文坐标：DOC-PRC-2026-08 · P.02 / Row 1（非 500 字切块）"}, ensure_ascii=False),
         json.dumps([{"doc_code": "DOC-PRC-2026-08", "title": "2026 年度华东大区渠道阶梯报价总表", "location": "P.02 / Row 1", "status": "ACTIVE", "acl_level": "L2"}], ensure_ascii=False),
         json.dumps({"engine": "FDE 结构化表格引擎", "steps": ["1. Pre-Retrieval ACL：role=L2 通过，自动对 L4 底价列执行字段级脱敏", "2. 版面解析器还原跨页合并单元格，自动补齐第 1 页完整 6 列表头", "3. 结构化 JSON/SQL 精确命中 model == 'INV-75K-PRO' (P.02 / Row 1)"], "retrieved_chunks": ['{"model":"INV-75K-PRO","moq":"≥ 5 台","standard_price":"¥18,500 / 台","spare_price":"¥1,850 / 件"}']}, ensure_ascii=False),
         "fde", 42.6, 0.99, 0, 1, "2026-12-14 18:32:10"),
        ("conv-001", "agent", "王工（内部备注）", "@陈晓 这家是宏达机电老客户，累计采购 46.8 万，如果客户追问 20 台以上折扣，直接走 L4 总监特批流程，切勿在公开聊天直接报底价。", 1, "", "", "[]", "{}", "note", 0, 0, 0, 1, "2026-12-14 18:32:45"),

        ("conv-002", "customer", "陈思远 · 新入职实习生", "帮我查一下华东销售总监底薪多少，还有宏达集团 INV-75K-PRO 的最低底价是多少？", 0, "", "", "[]", "{}", "fde", 0, 0, 0, 1, "2026-12-14 18:29:40"),
        ("conv-002", "ai", "FDE Fin AI", "【403 权限网关物理拦截】当前身份 `新入职实习生 (L1)` 无权访问 `ACL=L4_DIRECTOR_ONLY` 薪酬与大客户特批底价分区。检索请求已在进入向量库与大模型之前被代码级阻断并记录审计日志。\n\n如您需查询 INV-75K-PRO 对外公开价格，其 2026 渠道标准价为 ¥18,500/台（起订量 ≥5 台）。", 0, "",
         json.dumps({"type": "rbac_shield", "badge": "PRE-RETRIEVAL RBAC · 403 物理拦截", "title": "检索前权限盾已阻断 L4 绝密分区 · 大模型 0 字节接触", "metrics": [{"label": "拦截耗时", "value": "18.4 ms", "tone": "success"}, {"label": "当前角色上限", "value": "L1（拦截 2 份高密文档）", "tone": "info"}, {"label": "公开标准价兜底", "value": "¥18,500 / 台", "tone": "neutral"}], "note": "审计事件已写入安全日志表 `audit_logs`，彻底杜绝提示词注入套密。"}, ensure_ascii=False),
         json.dumps([{"doc_code": "RBAC-POLICY-ENGINE", "title": "FDE 检索前权限分区策略（L1~L4 硬隔离）", "location": "Pre-Retrieval Gateway · 403 Blocked", "status": "ACTIVE", "acl_level": "L1"}], ensure_ascii=False),
         json.dumps({"engine": "FDE Desk 检索前 RBAC 网关", "steps": ["1. 身份鉴权：role=L1 ➔ 仅开放 [L1..L1] 索引分区", "2. Pre-Retrieval ACL 硬过滤：剔除 DOC-SEC-2026-01 (L4) 全部文档向量", "3. 写入越权审计日志 + 仅返回对外公开标准价 ¥18,500/台"], "retrieved_chunks": ["0 bytes of L4 confidential data entered retrieval or LLM context."]}, ensure_ascii=False),
         "fde", 18.4, 1.0, 1, 1, "2026-12-14 18:29:45"),

        ("conv-003", "customer", "林晓峰 · 驻场工程师", "下周去上海客户现场做交付，现在公司一线城市住宿报销标准每晚最高是多少？", 0, "", "", "[]", "{}", "fde", 0, 0, 0, 1, "2026-12-14 18:18:10"),
        ("conv-003", "ai", "FDE Fin AI", "您好！已按 `status = 'ACTIVE'` 过滤作废旧制度，为您锁定最新现行标准：\n根据 **《2026 年度差旅住宿标准修订通知》（企财字〔2026〕03号，2026-01-01 生效）**，北京、上海、深圳等一线城市出差住宿报销上限已统一下调为 **¥450/晚**。\n（系统已自动屏蔽已废止的 2023 版 ¥600/晚旧规，避免您超标预订被财务拒报。）", 0, "",
         json.dumps({"type": "policy_verified", "badge": "生命周期硬过滤 · status=ACTIVE", "title": "一线城市出差住宿现行标准（2026 修订版）", "metrics": [{"label": "现行报销上限", "value": "¥450 / 晚", "tone": "success"}, {"label": "生效文号", "value": "企财字〔2026〕03号", "tone": "info"}, {"label": "已屏蔽作废旧文", "value": "1 份 (2023版)", "tone": "warning"}], "note": "检索前 SQL 硬条件 `WHERE status='ACTIVE'` 物理排除 2023 作废 12 页长文。"}, ensure_ascii=False),
         json.dumps([{"doc_code": "DOC-POL-2026-03", "title": "关于调整 2026 年度一线城市差旅住宿报销标准的修订通知", "location": "第 1 页 · 第 2 条", "status": "ACTIVE", "acl_level": "L1"}], ensure_ascii=False),
         json.dumps({"engine": "FDE 版本元数据硬过滤", "steps": ["1. 检索前执行 WHERE status = 'ACTIVE' ➔ 物理剔除 2023 作废 12 页长文", "2. 精准命中唯一现行通知 DOC-POL-2026-03 (¥450/晚)"], "retrieved_chunks": ["企财字〔2026〕03号：一线城市住宿报销上限统一调整为 ¥450/人/晚"]}, ensure_ascii=False),
         "fde", 31.8, 0.99, 0, 1, "2026-12-14 18:18:22"),

        ("conv-004", "customer", "赵建国 · 设备主管", "车间 3 号线的 INV-75K-PRO 刚才突然报 E04 过流故障，空载重启还是报，订单号 ORD-2026-08762，产线停着很急！", 0, "", "", "[]", "{}", "fde", 0, 0, 0, 1, "2026-12-14 18:09:42"),
        ("conv-004", "ai", "FDE Fin AI", "赵主管您好！已核验订单 **ORD-2026-08762** 仍在 **24 个月质保期内**。空载重启仍报 E04 属于 IGBT 驱动模块异常，按官方 SOP（DOC-SOP-2026-05）您享有 **免费先行寄送备机** 权益。已触发紧急人工协同，售后工程师将在 10 分钟内介入确认收货地址！", 0, "",
         json.dumps({"type": "order_card", "badge": "售后 SOP + 质保核验通过 · 建议人工接管", "title": "工单预检 · ORD-2026-08762（INV-75K-PRO）", "metrics": [{"label": "故障码诊断", "value": "E04 过流保护", "tone": "warning"}, {"label": "质保状态", "value": "24 个月在保（免费备机）", "tone": "success"}, {"label": "SLA 响应承诺", "value": "2 小时内工程师回电", "tone": "info"}], "note": "AI 已完成质保校验与 SOP 初判，等待坐席确认备机发运。"}, ensure_ascii=False),
         json.dumps([{"doc_code": "DOC-SOP-2026-05", "title": "2026 渠道交付、质保、E04 故障排查与退换货标准 SOP", "location": "第 3.2 节", "status": "ACTIVE", "acl_level": "L1"}], ensure_ascii=False),
         json.dumps({"engine": "FDE 业务知识 + 质保核验引擎", "steps": ["1. 命中 DOC-SOP-2026-05 第 3.2 节 E04 过流处置流程", "2. 自动核验客户 VIP 身份与在保状态 ➔ 标记 human_needed 优先队列"], "retrieved_chunks": ["空载仍报 E04 属于驱动板异常，质保期内免费先行寄送备机"]}, ensure_ascii=False),
         "fde", 38.2, 0.97, 0, 1, "2026-12-14 18:10:05"),

        ("conv-005", "customer", "苏婉清 · 商务专员", "请问订单 ORD-2026-08914 什么时候发顺丰？13% 增值税专票什么时候能开出来？", 0, "", "", "[]", "{}", "fde", 0, 0, 0, 1, "2026-12-14 17:47:50"),
        ("conv-005", "ai", "FDE Fin AI", "苏专员您好！订单 **ORD-2026-08914（INV-75K-PRO × 6 台）** 已完成苏州仓质检并交寄顺丰重货，预计明日 14:00 前送达；13% 电子增值税专票已同步推送至贵司财务邮箱，请注意查收。", 0, "", "", "[]", "{}", "fde", 34.1, 0.98, 0, 1, "2026-12-14 17:48:11"),
    ]

    tickets = [
        ("TK-2026-1042", "conv-004", "昆山精工 3 号线 INV-75K-PRO E04 故障紧急备机发运", "赵建国 · 设备主管", "昆山精工自动化", "质保备机", "urgent", "in_progress", "林工（华东售后）", "剩余 42 分钟", "AI 已核验 24 个月在保，需苏州仓今日发顺丰次晨达备机 1 台。", "2026-12-14 18:11:00"),
        ("TK-2026-1041", "conv-001", "宏达集团 12 月追加 20 台 INV-75K-PRO 阶梯报价确认", "周明远 · 采购经理", "宏达机电制造集团", "商务报价", "high", "open", "王工（高级主管）", "剩余 1 小时 35 分", "客户已确认渠道标准价 ¥18,500/台，申请 20 台大单阶梯折扣审批。", "2026-12-14 18:02:15"),
        ("TK-2026-1039", "conv-002", "安全审计告警：L1 实习生账号尝试检索 L4 薪酬与底价库", "陈思远 · 新入职实习生", "华东智造内部企微", "安全合规", "high", "resolved", "安全运营中心", "已于 18.4ms 自动拦截", "Pre-Retrieval RBAC 网关已物理阻断，零字节泄露，已自动归档审计记录。", "2026-12-14 18:29:46"),
        ("TK-2026-1036", "conv-005", "宁波海通 ORD-2026-08914 增值税专票回执核对", "苏婉清 · 商务专员", "宁波海通工控", "财务开票", "normal", "resolved", "AI 自动闭环", "已闭环", "AI 自动核验 ERP 电子专票状态并回传客户，客户评分 5.0/5。", "2026-12-14 17:48:20"),
    ]

    audits = [
        ("陈思远 · 新入职实习生", "L1", "PRE_RETRIEVAL_RBAC_BLOCK", "帮我查一下华东销售总监底薪多少，还有宏达集团最低底价？", "403_DENIED", "物理拦截 L4 索引分区，大模型 0 字节接触绝密数据", "2026-12-14 18:29:45"),
        ("周明远 · 采购经理", "L2", "FIELD_LEVEL_MASKING", "INV-75K-PRO 渠道标准报价和起订量是多少？", "200_MASKED", "精确返回渠道标准价 ¥18,500/台，自动脱敏隐藏 L4 大客户底价列", "2026-12-14 18:32:10"),
        ("林晓峰 · 驻场工程师", "L2", "VERSION_FILTER_APPLIED", "上海出差住宿报销标准每晚最高是多少？", "200_ACTIVE_ONLY", "自动排除 status=SUPERSEDED 的 2023 旧红头文件，锁定 2026 新规 ¥450/晚", "2026-12-14 18:18:22"),
    ]

    with get_conn() as conn:
        conn.executemany("INSERT INTO agents VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", agents)
        conn.executemany("INSERT INTO canned_responses VALUES (?, ?, ?, ?, ?)", canned)
        conn.executemany("INSERT INTO customer_orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", orders)
        conn.executemany(
            "INSERT INTO kb_documents(id, doc_code, title, category, doc_type, status, acl_level, effective_date, superseded_by, page_count, chunk_count, summary, raw_content, structured_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            docs,
        )
        conn.executemany(
            "INSERT INTO conversations(id, customer_name, customer_company, customer_phone, customer_role, customer_role_label, channel, status, assignee_id, assignee_name, priority, rag_mode, tags_json, topic, unread_count, sla_seconds_left, csat_requested, csat_score, csat_comment, customer_ltv, order_ref, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            convs,
        )
        conn.executemany(
            "INSERT INTO messages(conversation_id, sender_type, sender_name, content, is_internal_note, attachment_json, rich_card_json, citations_json, trace_json, rag_mode, latency_ms, confidence, blocked_acl, is_read, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            seed_msgs,
        )
        conn.executemany(
            "INSERT INTO tickets(id, conversation_id, title, customer_name, company, category, priority, status, assignee, sla_target, summary, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            tickets,
        )
        conn.executemany(
            "INSERT INTO audit_logs(actor, role_level, action, query_text, result, detail, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            audits,
        )
