#!/usr/bin/env bash
# Start Elakku: double-click this file (macOS: Elakku-macOS.command; Linux: Elakku-Linux.sh, or `bash Elakku-Linux.sh`).
# Nothing needs installing first. It uses this computer's Python 3.10 to 3.13 when there is one; otherwise it
# downloads Astral's uv (https://astral.sh/uv) and a private Python into the .elakku-tools folder next to Elakku (no
# admin rights, nothing changed outside the Elakku folder). Then `start.py mine` installs what Elakku needs once,
# starts it and opens the browser. Elakku-Linux.sh and Elakku-macOS.command are the same file.
#
#   ELAKKU_LAUNCHER_CHECK=1   install, start, wait until Elakku answers, print OK and stop (CI; no browser, no prompts)
#   ELAKKU_FORCE_UV=1         ignore any Python on this computer and use uv's (to test that path)
#   ELAKKU_MINE_DIR=/path     keep Elakku's data there instead of the Elakku folder in your home folder
set -u

say() { printf '%s\n' "$*"; }
finish() {
  code=$1
  if [ "$code" != 0 ] && [ "${ELAKKU_LAUNCHER_CHECK:-}" != 1 ] && [ -t 0 ]; then
    say ""
    printf 'Press Enter to close this window. '
    read -r _ || true
  fi
  exit "$code"
}

here=$(cd "$(dirname "$0")" && pwd)
if [ -f "$here/start.py" ]; then
  app=$here
elif [ -f "$here/../start.py" ]; then
  app=$(cd "$here/.." && pwd)  # still inside the install folder of the source code
else
  say "This file must stay in the Elakku folder, next to start.py. Unzip the whole Elakku download and double-click it there."
  finish 1
fi
cd "$app" || finish 1

os=$(uname -s)

# Linux file managers start a double-clicked script without a window: open one, so the messages show and closing
# the window stops Elakku.
if [ "$os" = Linux ] && [ ! -t 1 ] && [ -z "${ELAKKU_IN_WINDOW:-}" ] && [ "${ELAKKU_LAUNCHER_CHECK:-}" != 1 ] \
   && { [ -n "${DISPLAY:-}" ] || [ -n "${WAYLAND_DISPLAY:-}" ]; }; then
  export ELAKKU_IN_WINDOW=1
  self="$here/$(basename "$0")"
  for term in x-terminal-emulator gnome-terminal konsole xfce4-terminal mate-terminal xterm; do
    command -v "$term" >/dev/null 2>&1 || continue
    case $term in
      gnome-terminal|mate-terminal) exec "$term" -- bash "$self" ;;
      xfce4-terminal) exec "$term" -x bash "$self" ;;
      *) exec "$term" -e bash "$self" ;;
    esac
  done
fi

say "Elakku"
say "------"

# A Python that can run Elakku: 3.10 to 3.13, with venv and pip's installer (Ubuntu leaves those out without
# python3-venv).
good_python() {
  "$@" -c 'import sys, venv, ensurepip; sys.exit(0 if (3, 10) <= sys.version_info[:2] <= (3, 13) else 1)' >/dev/null 2>&1
}

py=""
if [ "${ELAKKU_FORCE_UV:-}" != 1 ]; then
  if [ -x .venv/bin/python ] && good_python .venv/bin/python; then
    py=.venv/bin/python  # made before: starts at once
  else
    for name in python3.13 python3.12 python3.11 python3.10 python3 python; do
      found=$(command -v "$name" 2>/dev/null) || continue
      # macOS's own /usr/bin/python3 is 3.9 and may ask to install Apple's developer tools: never it.
      if [ "$os" = Darwin ] && { [ "$found" = /usr/bin/python3 ] || [ "$found" = /usr/bin/python ]; }; then
        continue
      fi
      if good_python "$found"; then
        py=$found
        break
      fi
    done
  fi
fi

if [ -z "$py" ]; then
  tools="$app/.elakku-tools"
  # uv, its Python and its downloads all stay in that folder: no PATH changes, no shortcuts in ~/.local/bin, no
  # update receipt in ~/.config.
  export UV_PYTHON_INSTALL_DIR="$tools/python" UV_CACHE_DIR="$tools/cache" UV_PYTHON_PREFERENCE=only-managed \
         UV_PYTHON_INSTALL_BIN=0 UV_PYTHON_INSTALL_REGISTRY=0
  uv=""
  for candidate in "$tools/uv" "$tools/bin/uv"; do
    [ -x "$candidate" ] && uv=$candidate && break
  done
  if [ -z "$uv" ]; then
    say "This computer has no Python that Elakku can use, so Elakku is getting its own (about 60 MB, once)..."
    mkdir -p "$tools"
    if command -v curl >/dev/null 2>&1; then
      curl -LsSf https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL="$tools" sh >/dev/null
    elif command -v wget >/dev/null 2>&1; then
      wget -qO- https://astral.sh/uv/install.sh | env UV_UNMANAGED_INSTALL="$tools" sh >/dev/null
    else
      say "Elakku needs Python 3.12, or curl to download it. Install Python 3.12 (or curl) from your software centre, then start Elakku again."
      finish 1
    fi
    for candidate in "$tools/uv" "$tools/bin/uv"; do
      [ -x "$candidate" ] && uv=$candidate && break
    done
    if [ -z "$uv" ]; then
      say "The download didn't work. Check that this computer is online, then start Elakku again."
      finish 1
    fi
  fi
  if ! "$uv" python find 3.12 >/dev/null 2>&1; then
    say "Downloading a private Python 3.12 for Elakku (once)..."
    if ! "$uv" python install 3.12; then
      say "The download didn't work. Check that this computer is online, then start Elakku again."
      finish 1
    fi
  fi
  py=$("$uv" python find 3.12) || finish 1
fi

"$py" start.py mine
finish $?
