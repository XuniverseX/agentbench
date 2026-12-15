#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
export HARBOR_TELEMETRY=0 LITELLM_LOCAL_MODEL_COST_MAP=True
export AGENTBENCH_HOME="${AGENTBENCH_HOME:-$PWD/agentbench/.local}"
mkdir -p "$AGENTBENCH_HOME/jobs"
export PATH="$PWD/.venv/bin:$PATH"
exec uvicorn agentbench.app:platform --factory --host 127.0.0.1 --port 8787
