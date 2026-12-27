#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
export PATH="$PATH:/usr/local/bin:/opt/homebrew/bin"
unset DOCKER_CONTEXT COMPOSE_FILE COMPOSE_ENV_FILES
if [ -f .local/engine/env.sh ]; then . .local/engine/env.sh >&2; fi
exec python3 scripts/pier_mcp.py
