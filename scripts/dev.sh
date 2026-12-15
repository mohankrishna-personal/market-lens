#!/usr/bin/env bash
# Development mode: backend + frontend with hot reload, in a normal browser.
# Quit the installed Market Lens app first (both use the same database).
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"   # fallbacks only: never shadow the Node already on PATH

if pgrep -x "MarketLens" >/dev/null 2>&1; then
  echo "Market Lens.app is running. Quit it first (Cmd+Q): the app and development mode share one database."
  exit 1
fi

export ML_PORT="${MARKETLENS_DEV_PORT:-8765}"
export ML_UI_PORT="${MARKETLENS_UI_PORT:-5173}"
export ML_TOKEN="${ML_TOKEN:-$(openssl rand -hex 24)}"
export ML_MODE=dev
export ML_PARENT_PID=$$

cleanup() { trap - EXIT INT TERM; [[ -n "${BACK:-}" ]] && kill "$BACK" 2>/dev/null || true; [[ -n "${FRONT:-}" ]] && kill "$FRONT" 2>/dev/null || true; wait 2>/dev/null || true; }
trap cleanup EXIT INT TERM

echo "Starting backend on 127.0.0.1:$ML_PORT …"
(cd "$ROOT/backend" && exec uv run --frozen python -m marketlens.serve) &
BACK=$!
for _ in $(seq 1 120); do
  curl -fsS "http://127.0.0.1:$ML_PORT/health" >/dev/null 2>&1 && break
  kill -0 "$BACK" 2>/dev/null || { echo "Backend stopped during start-up. See the messages above."; exit 1; }
  sleep 0.5
done

echo "Starting frontend on 127.0.0.1:$ML_UI_PORT …"
(cd "$ROOT/frontend" && exec npx vite) &
FRONT=$!
sleep 2
echo
echo "  Market Lens (development)"
echo "  Open this link:  http://127.0.0.1:$ML_UI_PORT/#token=$ML_TOKEN"
echo "  Press Ctrl+C to stop both."
echo
wait
