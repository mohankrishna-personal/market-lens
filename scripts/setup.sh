#!/usr/bin/env bash
# One-time setup: uv, a uv-managed Python 3.12, backend and frontend dependencies (from lockfiles).
# Never touches the system Python.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"   # fallbacks only: never shadow the Node already on PATH

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }

if [[ "$(uname -m)" != "arm64" ]]; then echo "Warning: this project is set up for Apple Silicon (arm64)."; fi
command -v brew >/dev/null || { echo "Homebrew is required: https://brew.sh"; exit 1; }
command -v node >/dev/null || { echo "Node.js is required (brew install node)."; exit 1; }
NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]')"
if [[ "$NODE_MAJOR" -lt 22 ]]; then
  echo "Node 22 or newer is required; this shell is using $(node --version) from $(command -v node)."
  echo "Switch to your newer Node (for example: nvm use 24) and run this again."
  exit 1
fi
command -v swiftc >/dev/null || { echo "Apple Command Line Tools are required: xcode-select --install"; exit 1; }

say "1/4  uv"
command -v uv >/dev/null || brew install uv
uv --version

say "2/4  Python 3.12 (managed by uv)"
uv python install 3.12

say "3/4  Backend packages (from uv.lock)"
(cd "$ROOT/backend" && uv sync --frozen)

say "4/4  Frontend packages (from package-lock.json)"
(cd "$ROOT/frontend" && npm ci)

mkdir -p "$HOME/Library/Application Support/Market Lens"/{duckdb,sqlite,parquet,documents,logs,backups}
say "Done."
echo "Next:  ./scripts/build-macos.sh --install   (build and install the app)"
echo "  or:  ./scripts/dev.sh                     (run in the browser with hot reload)"
