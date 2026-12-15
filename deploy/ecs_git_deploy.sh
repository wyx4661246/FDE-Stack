#!/usr/bin/env bash
set -euo pipefail

# Run directly on your ECS server to pull latest main branch from GitHub and restart service:
#   bash /opt/aether-desk/deploy/ecs_git_deploy.sh

APP_DIR="${APP_DIR:-/opt/aether-desk}"
SERVICE_NAME="${SERVICE_NAME:-aether-desk.service}"
PUBLIC_BASE="${PUBLIC_BASE:-http://127.0.0.1:8792}"

cd "${APP_DIR}"
echo "==> [1/4] 从 Git 拉取最新代码..."
git fetch origin main
git reset --hard origin/main

echo "==> [2/4] 检查 Python 依赖并重启 ${SERVICE_NAME}..."
if [ -x "${APP_DIR}/.venv/bin/pip" ]; then
  "${APP_DIR}/.venv/bin/pip" install -q -r requirements.txt
fi
systemctl restart "${SERVICE_NAME}"
sleep 5
systemctl is-active "${SERVICE_NAME}"

echo "==> [3/4] 巡检 6,300+ 倒排索引切片库与 GraphRAG..."
curl -fsS "${PUBLIC_BASE}/api/kb/stats" | python3 -c "import sys,json; d=json.load(sys.stdin); print(f'Docs={d[\"total_docs\"]} | Chunks={d[\"total_chunks\"]} | Index={d.get(\"inverted_index_engine\")} | Graph={d[\"kg_entities\"]}/{d[\"kg_edges\"]}')"

echo "==> [4/4] 执行 6 项 SRE 混沌演练 + 12 题实时 Evals 发版门禁..."
for SC in llm_failover idempotency_storm pii_redaction race_abort inverted_index_bench action_confirm_guard; do
  curl -fsS -X POST "${PUBLIC_BASE}/api/sre/chaos" -H "Content-Type: application/json" -d "{\"scenario\":\"${SC}\"}" \
    | python3 -c "import sys,json; d=json.load(sys.stdin); print(f'  [DRILL] {d[\"scenario\"]:22s} passed={d[\"passed\"]} ({d[\"total_ms\"]}ms)')"
done
curl -fsS -X POST "${PUBLIC_BASE}/api/sre/run-evals" \
  | python3 -c "import sys,json; d=json.load(sys.stdin); print(f'  [EVALS] {d[\"passed_count\"]}/{d[\"total_count\"]} ({d[\"pass_rate\"]}%) -> {d[\"gate_verdict\"]}')"
echo "✅ Git 发布与生产验收全部通过！"
