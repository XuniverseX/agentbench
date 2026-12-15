#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
export HARBOR_TELEMETRY=0 LITELLM_LOCAL_MODEL_COST_MAP=True
export AGENTBENCH_HOME="${AGENTBENCH_HOME:-$PWD/agentbench/.local}"
mkdir -p "$AGENTBENCH_HOME/jobs"
export PATH="$PWD/.venv/bin:$PATH"
harbor view "$AGENTBENCH_HOME/jobs" --port 8080 &
viewer=$!
trap 'kill "$viewer" 2>/dev/null || true' EXIT
uvicorn agentbench.app:app --host 127.0.0.1 --port 8787
