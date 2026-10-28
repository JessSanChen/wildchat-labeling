#!/usr/bin/env bash
# One-time laptop setup: Python 3.12 env via uv, git hooks, fixtures.
set -euo pipefail
cd "$(dirname "$0")/.."
uv sync
git config core.hooksPath .githooks
uv run wildchat-labeling gen-fixtures --out fixtures/synthetic/data --n 300 --seed 7
echo "ok: run 'uv run pytest' next"
