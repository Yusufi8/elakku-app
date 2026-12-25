#!/usr/bin/env bash
# One-time setup: creates .venv, installs dependencies, creates .env.
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null; then
  echo "Python 3 is required: sudo apt install python3 python3-venv" >&2
  exit 1
fi

[ -d .venv ] || python3 -m venv .venv
.venv/bin/pip install --quiet --upgrade pip
.venv/bin/pip install --quiet -r requirements.txt
# The background browser that fills and submits company forms you approve (app/autoapply.py). Laptop only.
.venv/bin/pip install --quiet playwright && .venv/bin/python -m playwright install chromium >/dev/null \
  || echo "Optional: the browser that fills company forms couldn't be installed; Elakku works without it."
[ -f .env ] || cp .env.example .env
mkdir -p data logs

# System pieces pip can't install: say what's missing instead of failing later.
missing=""
command -v pdftotext >/dev/null || missing="$missing poppler-utils"
.venv/bin/python -c "import weasyprint" 2>/dev/null || missing="$missing libpango-1.0-0 libpangoft2-1.0-0"
if [ -n "$missing" ]; then
  echo "Almost done. Install these system packages, then run ./setup.sh again:"
  echo "  sudo apt install$missing"
fi
command -v soffice >/dev/null || echo "Optional: sudo apt install libreoffice-writer (PDF cover letters)."
command -v ollama >/dev/null || echo "Optional: local AI for CV edits, see INSTALL.md step 5."
# The "elakku" command: link it into ~/.local/bin (on PATH in Ubuntu once that folder exists).
mkdir -p "$HOME/.local/bin"
ln -sf "$(pwd)/elakku" "$HOME/.local/bin/elakku"
case ":$PATH:" in
  *":$HOME/.local/bin:"*) echo "Setup done. Start Elakku with: elakku start" ;;
  *) echo "Setup done. Start Elakku with: ./elakku start  (open a new terminal to use just: elakku start)" ;;
esac
