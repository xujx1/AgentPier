#!/bin/sh
# Launch only. No task creation, credential export or network provisioning.
set -eu
cd "$(dirname "$0")"
export PATH="$PATH:/usr/local/bin:/opt/homebrew/bin"
unset DOCKER_CONTEXT COMPOSE_FILE COMPOSE_ENV_FILES
export COMPOSE_DISABLE_ENV_FILE=1
if [ -f .local/engine/env.sh ]; then
  . .local/engine/env.sh
  docker info >/dev/null 2>&1 || limactl start -y agentpier
fi
export DOCKER_HOST="${DOCKER_HOST:-unix:///var/run/docker.sock}"
case "$DOCKER_HOST" in unix:///*) ;; *) echo "仅支持本机 Docker 套接字" >&2; exit 1;; esac
if ! docker compose -f "$PWD/compose.yaml" up -d --wait --wait-timeout 110; then
  echo "启动未完成，请检查本机 Docker、镜像及两个配置卷。首次启动需要能从 ghcr.io 拉取镜像。用 docker compose ps 查看状态。" >&2
  exit 1
fi
python3 scripts/chain.py --status
if [ "${1:-}" != "--no-open" ]; then python3 scripts/chain.py --open; fi
