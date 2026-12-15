#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
git remote get-url upstream >/dev/null 2>&1 || git remote add upstream https://github.com/harbor-framework/harbor.git
git fetch upstream main
git log --oneline HEAD..upstream/main | head -30
if [[ "${1:-}" == --merge ]]; then
  [[ -z "$(git status --porcelain)" ]] || { echo "请先保存工作区改动"; exit 1; }
  git merge --no-edit upstream/main
  uv sync --frozen
  uv run pytest tests/unit/test_agentbench.py
  (cd apps/viewer && bun install --frozen-lockfile && bun run build)
  echo '请用 harbor view --build 重建 Viewer 静态资源后再启动。'
fi
