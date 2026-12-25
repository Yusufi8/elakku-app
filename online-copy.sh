#!/usr/bin/env bash
# Download the online Elakku's data to this computer, unlocked with your own key (see app/online_copy.py).
#   ./online-copy.sh          saves to ~/elakku-online-copies/<date of the copy>/
#   ./online-copy.sh FOLDER   saves into FOLDER instead
set -euo pipefail
cd "$(dirname "$0")"
exec .venv/bin/python -m app.online_copy "$@"
