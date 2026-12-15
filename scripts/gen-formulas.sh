#!/usr/bin/env bash
# Regenerate docs/FORMULAS.md from the calculation library's catalogue.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"   # fallbacks only: never shadow the Node already on PATH
(cd "$ROOT/backend" && uv run --frozen python -m marketlens.cli formulas) > "$ROOT/docs/FORMULAS.md"
echo "Wrote docs/FORMULAS.md ($(grep -c '^| \*\*' "$ROOT/docs/FORMULAS.md") formulas)"
