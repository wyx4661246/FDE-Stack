#!/usr/bin/env bash
set -euo pipefail

echo "============================================================"
echo "  FDE Desk Pro — 阿里云 ECS 商业级 AI 客服系统一键部署脚本"
echo "============================================================"

if ! command -v docker >/dev/null 2>&1; then
  echo "[ERROR] 未检测到 docker，请先执行：curl -fsSL https://get.docker.com | sh"
  exit 1
fi

if [ ! -f ".env" ]; then
  cp .env.example .env
  echo "[INFO] 已自动生成 .env（默认离线结构化引擎就绪；填入 LLM_API_KEY 即可直连阿里云百炼 Qwen 或 DeepSeek）"
fi

mkdir -p data

echo "[1/3] 正在构建轻量化镜像（内置阿里云 PyPI 加速源）..."
docker compose build

echo "[2/3] 正在后台启动 FDE Desk Pro 服务..."
docker compose up -d

echo "[3/3] 等待健康检查通过..."
sleep 3
PORT=$(grep -E '^APP_PORT=' .env | cut -d'=' -f2 || echo "8080")
PORT=${PORT:-8080}
curl -fsS "http://127.0.0.1:${PORT}/api/health" && echo ""

echo "============================================================"
echo "  部署完成！"
echo "  坐席商业后台：http://<你的阿里云公网IP>:${PORT}/"
echo "  客户悬浮端：  http://<你的阿里云公网IP>:${PORT}/widget"
echo "  官网嵌入脚本：http://<你的阿里云公网IP>:${PORT}/embed.js"
echo "  提示：请在阿里云 ECS 安全组放行 ${PORT}（或配置 Nginx 放行 80/443）"
echo "============================================================"
