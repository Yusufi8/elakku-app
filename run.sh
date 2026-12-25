#!/usr/bin/env bash
# Start the Elakku dashboard at http://127.0.0.1:8000 (port set in .env).
set -euo pipefail
cd "$(dirname "$0")"
[ -d .venv ] || ./setup.sh
exec .venv/bin/python -m app.main
