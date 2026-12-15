# FDE-Stack · 企业级 AI 全栈商业实战开源套件

> **《FDE 进场实录》官方开源全栈底座 — 不是套壳 Prompt Demo，而是一套直接面向中小企业私有化生产落地（2C2G 云主机即可稳定运行）的「C 端旗舰商城 + B 端坐席工作台 + 6,376 切片倒排/GraphRAG 知识中台 + SRE 混沌演练台」完整商业系统。**

[![GitHub Repo](https://img.shields.io/badge/GitHub-wyx4661246%2FFDE--Stack-111827?logo=github)](https://github.com/wyx4661246/FDE-Stack)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11+-1677FF.svg)](https://www.python.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-059669.svg)](https://fastapi.tiangolo.com/)
[![Database](https://img.shields.io/badge/Inverted%20Index-PostgreSQL%20GIN%20%7C%20SQLite%20FTS5-7C3AED.svg)](#)
[![VectorDB](https://img.shields.io/badge/Vector-Qdrant%201024d-D97706.svg)](https://qdrant.tech/)
[![License: MIT](https://img.shields.io/badge/License-MIT-slate.svg)](LICENSE)

### 在线真机体验（阿里云 2C2G ECS 实时运行）
- **B 端坐席工作台 + 知识图谱中台 + SRE 混沌演练台**：https://sunrisecraft.space/desk/
- **C 端旗舰官网商城（内置工业示例品牌「星枢智控」）+ 智宝 AI 悬浮导购抽屉**：https://sunrisecraft.space/desk/c
- **C 端移动端 H5 实时客服**：https://sunrisecraft.space/desk/chat
- **8 层全景互动架构图（亮色/影院暗色 + 4 条实时数据流动画）**：https://sunrisecraft.space/desk/architecture

---

## 全栈套件包含哪 4 大核心子系统？（一套代码全开源）

1. **C 端旗舰商城 & AI 导购/售后抽屉**（`web/c_store.html`、`web/c_chat.html`、`web/embed.js`）
   - 全景三帧轮播视觉、3D 磁吸产品矩阵、动态价格同步（B 端上传 Excel 报价表后商城实时变价）、实时 WebSocket 双工对话、高危操作二次确认卡片、单行 `<script>` 官网嵌入组件。
2. **B 端全渠道坐席与人机协同工作台**（`web/index.html`、`web/app.js`）
   - 多渠道收件箱、AI Copilot 实时建议草稿、内部黄色协同备注、ERP 实时订单卡片、**负向情绪自动升级 + ACD 技能组智能派单 + 3 秒内部交接简报**、**乐观锁 `conv_version` + `AbortController` 4ms 防人机抢答撞车**。
3. **企业级知识中台：6,376 切片原生倒排 + GraphRAG + 脏资料治理**（`backend/graph_rag.py`、`backend/knowledge_corpus.py`、`backend/doc_ingestion.py`、`backend/vector_store.py`）
   - **6,376 条真实细粒度切片**：含 16 本 10 章节工业设备完整技术说明书、32 项 FMEA 故障库（E01~E32）、18 类原厂备件 BOM、13 篇行业工艺白皮书、3 条新旧红头文件版本链 + 5,974 条真实 HuggingFace 开源工业 B2B 与中文 ICT 研报语料；
   - **原生数据库倒排索引**：PostgreSQL `GIN (to_tsvector('simple', search_tokens))` / SQLite `FTS5 BM25`，6,363 活跃切片检索较全表扫描提速 **8× ~ 23×**；
   - **轻量生产级 GraphRAG**：基于 SQL `WITH RECURSIVE` 实现 **140 实体 / 407 有向边** 2~3 跳多跳推理（零 Neo4j 内存负担，1.7ms 出结果）+ 交互式 SVG 关联图谱视图；
   - **4 合 1 脏资料治理**：Excel 跨页合并表头还原、扫描件/图片 Vision OCR、两步法发布前红绿冲突 Diff 标废旧文、LLM Wiki 主管审批门控 + SHA-256 `Content-Hash` 增量同步。
4. **生产级 SRE 韧性演练台 & 12 题实时 Evals 发版门禁**（`backend/resilience.py`、`backend/acd_router.py`、`backend/main.py`）
   - 主备大模型 + Qdrant 独立三态熔断器（`CLOSED → OPEN → HALF_OPEN`）与三级无感降级（双云全断仍 HTTP 200）；
   - PII 客户明文隐私出境前占位符脱敏网关（云端 0 明文）；
   - 弱网并发 `client_msg_id` 幂等防重 + **跨租户订单归属 403 拦截** + 写操作幂等令牌 `action_token`；
   - 全链路 `X-Request-ID` 与 `telemetry_spans` 落盘追踪 + **12 题全链路实时 Evals 发版门禁**（`<92%` 阻断发布）。

---

## 商用级 AI 客服 7 大核心难点 → 源码定位表

| 商用核心难点 | FDE-Stack 工程实现 | 核心源码 |
| :--- | :--- | :--- |
| **1. 脏/乱/变/密知识治理** | 合并单元格还原、Vision OCR、发布前红绿冲突 Diff、检索前 RBAC L1~L4、Content-Hash 增量同步 | [`backend/doc_ingestion.py`](backend/doc_ingestion.py)<br/>[`backend/vector_store.py`](backend/vector_store.py) |
| **2. 规模检索与多跳关联** | **6,376 切片原生倒排索引（PG GIN / SQLite FTS5）** + SQL `WITH RECURSIVE` GraphRAG（140/407）+ Qdrant 1024 维融合 | [`backend/graph_rag.py`](backend/graph_rag.py)<br/>[`backend/knowledge_corpus.py`](backend/knowledge_corpus.py) |
| **3. 情绪接管与防抢答撞车** | 负向情绪风控 + ACD 技能组派单 + 3 秒内部交接简报 + 乐观锁 `conv_version` 4ms 掐断在途 AI | [`backend/acd_router.py`](backend/acd_router.py)<br/>[`backend/resilience.py`](backend/resilience.py) |
| **4. 高危写操作交易安全** | **跨租户订单归属 403 拦截** + Human-in-the-Loop 二次确认卡 + 幂等令牌 `action_token` 防连点双发货/双退款 | [`backend/acd_router.py`](backend/acd_router.py) |
| **5. 弱网重放与上游雪崩** | 主备 LLM 三态熔断 + 三级无感降级 + `client_msg_id` 弱网并发幂等拦截 | [`backend/resilience.py`](backend/resilience.py)<br/>[`backend/llm_client.py`](backend/llm_client.py) |
| **6. 隐私合规与全链路审计** | PII 出境前占位符脱敏（0 字节明文出域）+ `X-Request-ID` + `telemetry_spans` / `audit_logs` | [`backend/resilience.py`](backend/resilience.py)<br/>[`backend/main.py`](backend/main.py) |
| **7. 回归门禁与低成本 ROI** | 一键盲测 **12 题实时 Evals 发版门禁**（实测 12/12 PASS）+ 2C2G 轻量 ECS 私有化（首年 TCO 压降 94%） | [`backend/main.py`](backend/main.py)<br/>[`backend/rag_engine.py`](backend/rag_engine.py) |

---

## 全栈架构全景图

```mermaid
flowchart LR
    C[C端旗舰商城 / H5 / 企微<br/>client_msg_id 幂等防重] --> GW[API 网关 + X-Request-ID<br/>PII 出境脱敏代理]
    B[B端坐席 / GraphRAG 知识中台 / SRE 演练台] --> GW
    GW --> L0[Layer 0: 情绪风控 ACD 派单<br/>+ 跨租户订单 403 & 二次确认门控]
    L0 --> L1[Layer 1~2: 检索前 RBAC L1~L4<br/>+ status=ACTIVE 版本硬过滤]
    L1 --> R1[(PostgreSQL / SQLite<br/>GIN / FTS5 6,376 切片倒排)]
    L1 --> R2[(SQL WITH RECURSIVE<br/>GraphRAG 140实体/407边)]
    L1 --> R3[(Qdrant 1024维向量<br/>filter.must 原生隔离)]
    R1 & R2 & R3 --> LLM[三态熔断 LLM 路由<br/>Tier1 DeepSeek -> Tier2 备通道 -> Tier3 确定性兜底]
    LLM --> LOCK[乐观锁 conv_version<br/>+ AbortController 防抢答]
    LOCK --> OBS[(telemetry_spans & audit_logs<br/>+ 12题实时 Evals 发版门禁)]
```

---

## 10 秒本地启动（零外部依赖，开箱即用）

无需预先部署 PostgreSQL、Qdrant 或填写任何 API Key，即可在本地完整运行 6,376 切片 FTS5 倒排索引、GraphRAG 多跳图谱、C/B 双端商城与客服、6 项 SRE 混沌演练及 12 题 Evals 门禁：

```bash
git clone https://github.com/wyx4661246/FDE-Stack.git
cd FDE-Stack

python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 启动全栈服务（首次启动约 2 秒自动构建 6,376 条切片与 SQLite FTS5 倒排索引）
uvicorn backend.main:app --host 127.0.0.1 --port 8792
```

启动后浏览器访问：
- B 端坐席工作台 + 知识图谱中台 + SRE 演练台：`http://127.0.0.1:8792/`
- C 端旗舰商城 + 智宝 AI 抽屉：`http://127.0.0.1:8792/c`
- C 端移动端 H5 客服：`http://127.0.0.1:8792/chat`
- 8 层全景互动架构图：`http://127.0.0.1:8792/architecture`

---

## 生产部署（Docker Compose / 阿里云 ECS GitOps）

### 方式 1：Docker Compose 一键拉起
```bash
cp .env.example .env
# 可选：在 .env 中填入 LLM_API_KEY（DeepSeek / 百炼）、AETHER_PG_URL、AETHER_QDRANT_URL
docker compose up -d --build
```

### 方式 2：阿里云 2C2G ECS Git 拉取部署（生产推荐）
- 配置 `AETHER_PG_URL` 后自动切换为 **PostgreSQL + 原生 `GIN(to_tsvector('simple', search_tokens))` 倒排索引**；
- 配置 `AETHER_QDRANT_URL` + `EMBED_API_KEY` 后自动启用 **Qdrant 1024 维双集合向量隔离**；
- 服务器更新直接执行：
  ```bash
  bash deploy/ecs_git_deploy.sh
  ```

---

## 内置 6 项真机 SRE/架构压测 & 12 题发版门禁

切至 B 端左侧 **「经营大屏 · SRE 架构韧性演练台」** 一键现场验证：
1. **演练 1**：主备大模型 429/503 熔断三级降级（Tier-2 备通道自动切换 → Tier-3 双断零白屏本地降级）
2. **演练 2**：弱网狂点 3 次并发幂等防重（`db_writes=1`, `replays=2`）
3. **演练 3**：PII 客户明文隐私出境脱敏网关实测（云端 0 字节接触手机号/身份证/邮箱）
4. **演练 4**：AI 推理中坐席抢先接管防抢答掐断（乐观锁 + `asyncio.Task.cancel()` ~4ms 取消）
5. **演练 5**：**6,363 条活跃切片原生数据库倒排索引 vs 全表扫描现场测速**（实测提速 **8× ~ 23×**，Top-1 100% 一致）
6. **演练 6**：高危 ERP 写操作二次确认 + 跨租户订单越权 403 拦截 + 幂等防重复发货
7. **▶ 实时盲测 Evals 发版门禁**：一键运行 12 类全链路场景（`EVAL-01` ~ `EVAL-12`，实测 **12/12 = 100% PASS**）

---

## 开源数据致谢（Open-Source Dataset Attribution）

本项目内置的 [`data/opensource_corpus.jsonl.gz`](data/opensource_corpus.jsonl.gz)（5,974 条压缩工业物料与中文研报问答切片，用于检验 6,000+ 规模原生倒排索引性能与抗噪精度）清洗整理自以下公开开源数据集，遵循原数据集许可协议：
- [`alibaba-multimodal-industrial-ai/IndustryBench-MIPU`](https://huggingface.co/datasets/alibaba-multimodal-industrial-ai/IndustryBench-MIPU)（工业 B2B 商品规格属性目录）
- [`TingshuoDong/chinese-internet-and-ict-reports-qa-dataset`](https://huggingface.co/datasets/TingshuoDong/chinese-internet-and-ict-reports-qa-dataset)（中文 ICT 与行业研报问答数据集）

---

## License

本项目基于 [MIT License](LICENSE) 全栈开源，欢迎 Star、Fork 与二次商业私有化部署。
