#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

usage() {
  cat <<'EOF'
115 Save Agent - Docker 一键部署脚本

用法:
  ./deploy.sh                  构建并启动前后端服务（默认端口 8080）
  ./deploy.sh up [--port 端口号]  构建并启动服务，可指定宿主机映射端口
  ./deploy.sh down             停止并移除容器
  ./deploy.sh restart          重启前后端容器
  ./deploy.sh logs [服务名]     实时查看日志（可选 backend / frontend）
  ./deploy.sh status           查看容器运行状态
  ./deploy.sh help             显示帮助信息

环境变量:
  APP_PORT=8888 ./deploy.sh    通过环境变量指定端口（默认 8080）
EOF
}

detect_compose() {
  if ! command -v docker >/dev/null 2>&1; then
    echo "错误：未检测到 Docker，请先安装 Docker Desktop 或 Docker Engine。" >&2
    exit 1
  fi
  if docker compose version >/dev/null 2>&1; then
    COMPOSE_CMD=(docker compose)
  elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE_CMD=(docker-compose)
  else
    echo "错误：未检测到 docker compose 或 docker-compose。" >&2
    exit 1
  fi
  if ! docker info >/dev/null 2>&1; then
    echo "错误：Docker 服务未启动，请先启动 Docker Desktop / dockerd。" >&2
    exit 1
  fi
}

wait_for_health() {
  local port="$1"
  local url="http://127.0.0.1:${port}/api/health"
  echo "正在等待服务健康检查就绪: ${url}"
  for i in $(seq 1 30); do
    if command -v curl >/dev/null 2>&1; then
      if curl -fsS --max-time 2 "$url" >/dev/null 2>&1; then
        echo "服务健康检查通过！"
        return 0
      fi
    elif command -v python3 >/dev/null 2>&1; then
      if python3 -c "import urllib.request; urllib.request.urlopen('${url}', timeout=2)" >/dev/null 2>&1; then
        echo "服务健康检查通过！"
        return 0
      fi
    fi
    sleep 1
  done
  echo "提示：30 秒内未检测到健康检查响应，请运行 ./deploy.sh logs 查看日志。" >&2
  return 0
}

ACTION="${1:-up}"
if [[ $# -gt 0 ]]; then
  shift
fi

PORT="${APP_PORT:-8080}"
EXTRA_ARGS=()

while [[ $# -gt 0 ]]; do
  case "$1" in
    --port|-p)
      if [[ $# -lt 2 ]]; then
        echo "错误：--port 参数缺少端口号。" >&2
        exit 1
      fi
      PORT="$2"
      shift 2
      ;;
    --port=*)
      PORT="${1#*=}"
      shift
      ;;
    *)
      EXTRA_ARGS+=("$1")
      shift
      ;;
  esac
done

case "$ACTION" in
  help|-h|--help)
    usage
    exit 0
    ;;
  up|start)
    detect_compose
    export APP_PORT="$PORT"
    echo "开始构建并启动 115 Save Agent（端口：${APP_PORT}）..."
    "${COMPOSE_CMD[@]}" -f docker-compose.yml up -d --build
    wait_for_health "$APP_PORT"
    echo ""
    echo "========================================"
    echo "部署完成！访问地址：http://localhost:${APP_PORT}"
    echo "========================================"
    echo "常用命令："
    echo "  查看状态：./deploy.sh status"
    echo "  查看日志：./deploy.sh logs"
    echo "  重启服务：./deploy.sh restart"
    echo "  停止服务：./deploy.sh down"
    echo ""
    echo "提示：在容器内如需使用宿主机代理（TMDB 代理）或本地 Ollama，"
    echo "请将地址中的 127.0.0.1 改为 host.docker.internal（例如 http://host.docker.internal:7897）。"
    "${COMPOSE_CMD[@]}" -f docker-compose.yml ps
    ;;
  down|stop)
    detect_compose
    "${COMPOSE_CMD[@]}" -f docker-compose.yml down
    echo "服务已停止并移除。"
    ;;
  restart)
    detect_compose
    "${COMPOSE_CMD[@]}" -f docker-compose.yml restart
    echo "服务已重启。"
    ;;
  logs)
    detect_compose
    if [[ ${#EXTRA_ARGS[@]} -gt 0 ]]; then
      "${COMPOSE_CMD[@]}" -f docker-compose.yml logs -f --tail=100 "${EXTRA_ARGS[@]}"
    else
      "${COMPOSE_CMD[@]}" -f docker-compose.yml logs -f --tail=100
    fi
    ;;
  status|ps)
    detect_compose
    "${COMPOSE_CMD[@]}" -f docker-compose.yml ps
    ;;
  *)
    echo "未知操作：${ACTION}" >&2
    usage
    exit 1
    ;;
esac
