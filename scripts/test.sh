#!/usr/bin/env bash
# Run every check: backend lint, types and tests; frontend types and unit tests.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"   # fallbacks only: never shadow the Node already on PATH
echo "== backend: ruff"; (cd "$ROOT/backend" && uv run --frozen ruff check marketlens tests)
echo "== backend: mypy"; (cd "$ROOT/backend" && uv run --frozen mypy marketlens)
echo "== backend: pytest"; (cd "$ROOT/backend" && uv run --frozen pytest)
echo "== frontend: tsc"; (cd "$ROOT/frontend" && npx tsc -b)
echo "== frontend: vitest"; (cd "$ROOT/frontend" && npx vitest run)
echo "All checks passed. (Browser smoke test: cd frontend && npx playwright test, with ./scripts/dev.sh or the test server running.)"
