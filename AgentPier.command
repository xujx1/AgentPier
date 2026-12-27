#!/bin/sh
set -eu
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"
cd "$(dirname "$0")"
if [ -f .agentpier/model/smol.gguf ] && [ -d .agentpier/model/node_modules/node-llama-cpp ]; then
    set -- --local-model "$@"
fi
if [ -x .agentpier/bin/temporal ] && [ -z "${AGENTPIER_TEMPORAL:-}" ] && [ -x .venv/bin/python ] && .venv/bin/python -c 'import temporalio' 2>/dev/null; then
    exec .venv/bin/python -m agentpier up --temporal-dev "$@"
fi
exec python3 -m agentpier up "$@"
