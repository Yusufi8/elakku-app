#!/usr/bin/env bash
# Run the online Elakku on this laptop, from its Hugging Face copy, at http://127.0.0.1:8090 (see app/online_here.py).
#   ./online-here.sh            start (Ctrl+C stops it; it saves first)
#   ./online-here.sh --take     start even while GitHub's daily run is writing the data
#   ./online-here.sh --forget   remove the settings this laptop remembered
set -euo pipefail
cd "$(dirname "$0")"
exec .venv/bin/python -m app.online_here "$@"
