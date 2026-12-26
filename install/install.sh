#!/usr/bin/env bash
# Install (or update) Elakku with one line, on macOS or Linux, then start it and open it in the browser:
#
#   curl -fsSL https://raw.githubusercontent.com/Yusufi8/elakku-app/main/install/install.sh | bash
#
# It downloads the newest release from GitHub into ~/Elakku-app (your data stays in ~/Elakku), then runs the
# double-click launcher, which gets Python if needed and installs what Elakku needs. Nothing needs admin rights.
set -euo pipefail
REPO="${ELAKKU_REPO:-Yusufi8/elakku-app}"
DEST="${ELAKKU_APP_DIR:-$HOME/Elakku-app}"
say() { printf '%s\n' "$*"; }

latest_tag() {
  # The release page sends you on to /releases/tag/vX.Y.Z. That isn't GitHub's API, so there's no hourly limit (the
  # API allows 60 an hour per address without signing in, and refused GitHub's own shared machines on 26 Dec).
  local url
  url=$(curl -fsSL -o /dev/null -w '%{url_effective}' "https://github.com/$REPO/releases/latest" 2>/dev/null) || url=""
  case "$url" in */releases/tag/?*) printf '%s\n' "${url##*/}"; return 0 ;; esac
  curl -fsSL "https://api.github.com/repos/$REPO/releases/latest" 2>/dev/null \
    | sed -n 's/.*"tag_name": *"\([^"]*\)".*/\1/p' | head -1
}

say "Elakku: getting the newest version from github.com/$REPO ..."
TAG=$(latest_tag || true)
if [ -z "$TAG" ]; then say "Couldn't find a release. Check the internet connection and try again."; exit 1; fi
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT
curl -fsSL -o "$TMP/elakku.zip" "https://github.com/$REPO/releases/download/$TAG/Elakku-${TAG#v}.zip"
if command -v unzip >/dev/null 2>&1; then unzip -q "$TMP/elakku.zip" -d "$TMP/x"
else python3 -c "import sys, zipfile; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "$TMP/elakku.zip" "$TMP/x"; fi
SRC=$(find "$TMP/x" -mindepth 1 -maxdepth 1 -type d | head -1)
mkdir -p "$DEST"
cp -R "$SRC"/. "$DEST"/   # an update keeps the Python folder (.venv) and tools already there
chmod +x "$DEST"/Elakku-*.sh "$DEST"/Elakku-*.command 2>/dev/null || true
say "Installed $TAG in $DEST."

if [ "$(uname)" = "Linux" ] && [ "${ELAKKU_NO_SHORTCUT:-}" != "1" ]; then
  mkdir -p "$HOME/.local/share/applications"
  cat > "$HOME/.local/share/applications/elakku.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Elakku
Comment=Your free job-search assistant
Exec=bash "$DEST/Elakku-Linux.sh"
Icon=$DEST/app/static/icon-192.png
Terminal=true
Categories=Office;
DESKTOP
  say "Added Elakku to your applications menu."
fi

cd "$DEST"
LAUNCHER="Elakku-Linux.sh"; [ "$(uname)" = "Darwin" ] && LAUNCHER="Elakku-macOS.command"
say "Starting Elakku (the first start takes a few minutes)..."
if [ -t 1 ] && [ -r /dev/tty ]; then exec bash "$LAUNCHER" </dev/tty; else exec bash "$LAUNCHER"; fi
