#!/usr/bin/env bash
# One backup file of everything that isn't in Git (data/ and output/). Safe while Elakku runs.
#   ./backup.sh            saves to ~/elakku-backups/elakku-backup-<date>-<time>.tar.gz
#   ./backup.sh FOLDER     saves into FOLDER instead (a USB stick, or on Windows /mnt/c/Users/<you>/Documents)
# Restore steps are in MOVING.md.
set -euo pipefail
cd "$(dirname "$0")"
exec .venv/bin/python -m app.backup --file "${1:-$HOME/elakku-backups}"
