#!/usr/bin/env bash
# Build "Market Lens.app" (frontend + native AppKit shell), sign it ad hoc,
# and optionally install it into /Applications.
#
#   ./scripts/build-macos.sh            build into ./build/Market Lens.app
#   ./scripts/build-macos.sh --install  build, then replace /Applications/Market Lens.app
#
# Needs only the Xcode Command Line Tools (swiftc), Node and npm. No Xcode.
#
# Testing knobs (not needed for normal use):
#   ML_UI_DIR=<dir>        use this folder as the UI instead of building frontend/
#   ML_PROJECT_ROOT=<dir>  project root written into the app (default: this project)
#   ML_BUILD_DIR=<dir>     where to put the build (default: <project>/build)
set -euo pipefail

APP_NAME="Market Lens"
EXECUTABLE="MarketLens"
BUNDLE_ID="local.marketlens.app"
INSTALL_DIR="/Applications"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
SHELL_DIR="$ROOT/macos-shell"

INSTALL=0
for arg in "$@"; do
  case "$arg" in
    --install) INSTALL=1 ;;
    -h|--help) sed -n '2,14p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $arg (use --install or --help)" >&2; exit 2 ;;
  esac
done

say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }

PROJECT_ROOT="${ML_PROJECT_ROOT:-$ROOT}"
[ -d "$PROJECT_ROOT" ] || die "Project root does not exist: $PROJECT_ROOT"
PROJECT_ROOT="$(cd "$PROJECT_ROOT" && pwd -P)"
BUILD_DIR="${ML_BUILD_DIR:-$ROOT/build}"
mkdir -p "$BUILD_DIR"
BUILD_DIR="$(cd "$BUILD_DIR" && pwd -P)"
APP="$BUILD_DIR/$APP_NAME.app"

command -v swiftc >/dev/null 2>&1 || die "swiftc was not found. Install the Command Line Tools with: xcode-select --install"
[ "$(uname -m)" = "arm64" ] || die "This build script targets Apple Silicon (arm64)."

# ---------------------------------------------------------------- 1. frontend
if [ -n "${ML_UI_DIR:-}" ]; then
  UI_DIR="$(cd "$ML_UI_DIR" && pwd -P)"
  say "Using the UI from ML_UI_DIR: $UI_DIR"
else
  FRONTEND="$ROOT/frontend"
  [ -f "$FRONTEND/package.json" ] || die "frontend/package.json does not exist yet, so there is no interface to build.
       Build the frontend first, or pass ML_UI_DIR=<folder containing index.html> to test with a placeholder."
  command -v npm >/dev/null 2>&1 || die "npm was not found. Install Node.js first (see README)."
  NODE_MAJOR="$(node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0)"
  [ "$NODE_MAJOR" -ge 22 ] || die "Node 22 or newer is needed to build the interface; this shell is using $(node --version 2>/dev/null || echo none) from $(command -v node || echo nowhere).
       Switch to your newer Node (for example: nvm use 24) and run this again."
  say "Building the frontend"
  if [ ! -d "$FRONTEND/node_modules" ]; then
    if [ -f "$FRONTEND/package-lock.json" ]; then
      (cd "$FRONTEND" && npm ci)
    else
      (cd "$FRONTEND" && npm install)
    fi
  fi
  (cd "$FRONTEND" && npm run build)
  UI_DIR="$FRONTEND/dist"
fi
[ -f "$UI_DIR/index.html" ] || die "No index.html in $UI_DIR. The frontend build did not produce an interface."

# ---------------------------------------------------------------- 2. version
VERSION="0.1.0"
if [ -f "$ROOT/backend/pyproject.toml" ]; then
  FOUND="$(sed -n 's/^version *= *"\([^"]*\)".*/\1/p' "$ROOT/backend/pyproject.toml" | head -1)"
  [ -n "$FOUND" ] && VERSION="$FOUND"
fi
BUILD_NUMBER="$(date +%Y%m%d%H%M)"

# ---------------------------------------------------------------- 3. compile the shell
say "Compiling the native shell (swiftc)"
WORK="$BUILD_DIR/.work"
mkdir -p "$WORK"
swiftc -O -swift-version 5 -target arm64-apple-macos13.0 \
  -o "$WORK/$EXECUTABLE" "$SHELL_DIR"/Sources/*.swift

# ---------------------------------------------------------------- 4. icon
ICNS="$WORK/AppIcon.icns"
ICON_SRC="$SHELL_DIR/icon/make-icon.swift"
if [ ! -f "$ICNS" ] || [ "$ICON_SRC" -nt "$ICNS" ]; then
  say "Generating the app icon"
  swiftc -O -swift-version 5 -o "$WORK/make-icon" "$ICON_SRC"
  "$WORK/make-icon" "$WORK/icon-1024.png"
  ICONSET="$WORK/AppIcon.iconset"
  rm -rf "$ICONSET"
  mkdir -p "$ICONSET"
  for spec in "16:icon_16x16" "32:icon_16x16@2x" "32:icon_32x32" "64:icon_32x32@2x" \
              "128:icon_128x128" "256:icon_128x128@2x" "256:icon_256x256" "512:icon_256x256@2x" \
              "512:icon_512x512" "1024:icon_512x512@2x"; do
    px="${spec%%:*}"
    name="${spec#*:}"
    sips -z "$px" "$px" "$WORK/icon-1024.png" --out "$ICONSET/$name.png" >/dev/null
  done
  iconutil -c icns "$ICONSET" -o "$ICNS"
fi

# ---------------------------------------------------------------- 4b. backend environment
# The app runs the backend from this project's uv environment. Installing any new packages and compiling
# the Python files now keeps the first launch after an update fast (it used to run past the shell's wait).
if command -v uv >/dev/null 2>&1 && [ -f "$PROJECT_ROOT/backend/pyproject.toml" ]; then
  say "Preparing the backend environment (uv sync, compile)"
  (cd "$PROJECT_ROOT/backend" && uv sync --frozen --quiet && uv run --frozen python -m compileall -q marketlens >/dev/null)
fi

# ---------------------------------------------------------------- 5. assemble the bundle
say "Assembling $APP_NAME.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$WORK/$EXECUTABLE" "$APP/Contents/MacOS/$EXECUTABLE"
chmod 755 "$APP/Contents/MacOS/$EXECUTABLE"
cp "$ICNS" "$APP/Contents/Resources/AppIcon.icns"
ditto "$UI_DIR" "$APP/Contents/Resources/ui"
printf 'APPL????' > "$APP/Contents/PkgInfo"

PLIST="$APP/Contents/Info.plist"
cp "$SHELL_DIR/Info.plist.template" "$PLIST"
PB=/usr/libexec/PlistBuddy
"$PB" -c "Set :CFBundleShortVersionString $VERSION" "$PLIST"
"$PB" -c "Set :CFBundleVersion $BUILD_NUMBER" "$PLIST"
"$PB" -c "Set :CFBundleIdentifier $BUNDLE_ID" "$PLIST"
# plutil takes the path as one argument, so spaces and quotes in it are safe.
plutil -replace MLProjectRoot -string "$PROJECT_ROOT" "$PLIST"
plutil -lint "$PLIST" >/dev/null

# ---------------------------------------------------------------- 6. sign (ad hoc)
say "Signing (ad hoc)"
xattr -cr "$APP"
codesign --force --deep -s - "$APP"
codesign --verify --deep --strict "$APP"

echo
echo "Built: $APP"
echo "       version $VERSION ($BUILD_NUMBER), project root: $PROJECT_ROOT"

# ---------------------------------------------------------------- 7. install
if [ "$INSTALL" -eq 1 ]; then
  DEST="$INSTALL_DIR/$APP_NAME.app"
  say "Installing to $DEST"

  # Quit a running copy first (it shuts its backend down on quit).
  if pgrep -x "$EXECUTABLE" >/dev/null 2>&1; then
    echo "Market Lens is running; asking it to quit…"
    osascript -e "tell application id \"$BUNDLE_ID\" to quit" >/dev/null 2>&1 || true
    for _ in $(seq 1 40); do
      pgrep -x "$EXECUTABLE" >/dev/null 2>&1 || break
      sleep 0.25
    done
    if pgrep -x "$EXECUTABLE" >/dev/null 2>&1; then
      pkill -TERM -x "$EXECUTABLE" || true   # the shell treats SIGTERM as a clean quit
      for _ in $(seq 1 24); do
        pgrep -x "$EXECUTABLE" >/dev/null 2>&1 || break
        sleep 0.25
      done
    fi
    pgrep -x "$EXECUTABLE" >/dev/null 2>&1 && die "Market Lens is still running. Quit it (⌘Q) and run this again."
  fi

  # Replace the contents, not the folder: the folder in /Applications keeps its permissions, and a refused delete of the
  # folder itself can no longer leave an empty app behind (seen when installing from a restricted shell).
  if [ -d "$DEST" ]; then
    rm -rf "$DEST/Contents" || die "Could not remove the old app's contents in $DEST. Quit Market Lens and run this again."
  fi
  ditto "$APP" "$DEST"
  codesign --verify --deep --strict "$DEST"
  touch "$DEST"

  echo
  echo "Installed: $DEST"
  echo
  echo "What to do next:"
  echo "  • Open it from Launchpad, Spotlight, or with:  open -a \"$APP_NAME\""
  echo "  • The first time it shows a notification, macOS asks whether to allow notifications."
  echo "  • The app runs its data engine from: $PROJECT_ROOT/backend"
  echo "    (keep the project folder where it is; if you move it, run this script again)."
  echo "  • Logs: ~/Library/Application Support/Market Lens/logs/"
else
  echo
  echo "To install it into /Applications:  ./scripts/build-macos.sh --install"
  echo "To try this build now:             open \"$APP\""
fi
