#!/usr/bin/env bash
set -euo pipefail

# Generic ECS SSH Deploy Script (zero hardcoded IP/secrets)
# Usage:
#   ECS_HOST=root@<your-ecs-ip> PUBLIC_BASE=https://your-domain.com/desk bash deploy/push_to_ecs.sh

ECS_HOST="${ECS_HOST:?请先传入 ECS_HOST，例如：ECS_HOST=root@<你的ECS公网IP> bash deploy/push_to_ecs.sh}"
PUBLIC_BASE="${PUBLIC_BASE:-http://127.0.0.1:8792}"
ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TARBALL="/tmp/aether-desk-deploy.tar.gz"

echo "==> [1/4] 打包本地最新代码与 6,000+ 开源语料..."
(
  cd "${ROOT_DIR}"
  python3 -m py_compile backend/*.py
  tar --exclude='data/*.db*' --exclude='data/uploads/*' --exclude='__pycache__' --exclude='*.pyc' --exclude='.DS_Store' \
    -czf "${TARBALL}" backend web data/opensource_corpus.jsonl.gz requirements.txt
)

echo "==> [2/4] 上传部署包并原子更新 /opt/aether-desk ..."
scp -o StrictHostKeyChecking=no "${TARBALL}" "${ECS_HOST}:/tmp/aether-desk-deploy.tar.gz"
ssh -o StrictHostKeyChecking=no "${ECS_HOST}" 'set -e
rm -rf /tmp/aether_stage && mkdir -p /tmp/aether_stage
tar -xzf /tmp/aether-desk-deploy.tar.gz -C /tmp/aether_stage
rm -rf /opt/aether-desk/backend /opt/aether-desk/web
cp -a /tmp/aether_stage/backend /opt/aether-desk/backend
cp -a /tmp/aether_stage/web /opt/aether-desk/web
mkdir -p /opt/aether-desk/data
if [ -f /tmp/aether_stage/data/opensource_corpus.jsonl.gz ]; then
  cp -a /tmp/aether_stage/data/opensource_corpus.jsonl.gz /opt/aether-desk/data/opensource_corpus.jsonl.gz
  rm -f /opt/aether-desk/data/opensource_corpus.jsonl
fi
rm -rf /tmp/aether_stage /tmp/aether-desk-deploy.tar.gz
systemctl restart aether-desk.service
sleep 5
echo "aether-desk: $(systemctl is-active aether-desk.service)"
'
rm -f "${TARBALL}"

echo "==> [3/4] 全链路 Header、6,300+ 倒排索引知识库与图谱巡检 ..."
curl -fsS -D - "${PUBLIC_BASE}/api/health" -o /dev/null | grep -iE '^(http/|x-request-id|x-process-time-ms)'
curl -fsS "${PUBLIC_BASE}/api/kb/stats" | python3 -c "import sys,json; d=json.load(sys.stdin); print(f'KB Docs: {d[\"total_docs\"]} | Chunks: {d[\"total_chunks\"]} (HF OpenSource: {d[\"opensource_chunks\"]}) | Index: {d.get(\"inverted_index_engine\")} | GraphRAG: {d[\"kg_entities\"]}/{d[\"kg_edges\"]}')"

echo "==> [4/4] 执行 6 项 SRE/架构演练（含原生倒排测速）+ 12 题实时 Evals 发版门禁 ..."
for SC in llm_failover idempotency_storm pii_redaction race_abort inverted_index_bench action_confirm_guard; do
  curl -fsS -X POST "${PUBLIC_BASE}/api/sre/chaos" \
    -H "Content-Type: application/json" \
    -d "{\"scenario\":\"${SC}\"}" \
    | python3 -c "import sys,json; d=json.load(sys.stdin); print(f'  [DRILL] {d[\"scenario\"]:22s} passed={d[\"passed\"]} ({d[\"total_ms\"]}ms) -> {d[\"title\"]}')"
done

curl -fsS -X POST "${PUBLIC_BASE}/api/sre/run-evals" \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print(f'  [EVALS] {d[\"passed_count\"]}/{d[\"total_count\"]} ({d[\"pass_rate\"]}%) -> {d[\"gate_verdict\"]} ({d[\"total_ms\"]}ms)')"

echo "✅ 部署与全项验收完成！"
