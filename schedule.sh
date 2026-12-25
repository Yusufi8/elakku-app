#!/usr/bin/env bash
# Daily automatic job search, via your crontab.
#   ./schedule.sh install    run the search every day (from 08:00, catching up if the laptop was off)
#   ./schedule.sh remove     remove it
#   ./schedule.sh status     show it
# Cron checks every hour; the search itself runs at most once a day (app/discover.py --if-due).
set -euo pipefail
cd "$(dirname "$0")"
DIR="$(pwd)"
MARK="# elakku-discovery"
OLD_MARK="# jobpilot-discovery"   # older installs; removed on install/remove
UID_NUM="$(id -u)"
# The DBUS variable lets the run show a desktop notification when it finds new jobs.
LINE="0 * * * * cd $DIR && DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$UID_NUM/bus .venv/bin/python -m app.discover --if-due >> logs/discovery-cron.log 2>&1 $MARK"

current="$(crontab -l 2>/dev/null || true)"
case "${1:-status}" in
  install)
    mkdir -p logs
    printf '%s\n%s\n' "$(printf '%s\n' "$current" | grep -v -e "$MARK" -e "$OLD_MARK")" "$LINE" | sed '/^$/d' | crontab -
    echo "Installed: Elakku searches for jobs every day from 08:00 (or as soon as the laptop is on after that)."
    ;;
  remove)
    printf '%s\n' "$current" | grep -v -e "$MARK" -e "$OLD_MARK" | crontab - || true
    echo "Removed the Elakku schedule."
    ;;
  status)
    printf '%s\n' "$current" | grep -e "$MARK" -e "$OLD_MARK" || echo "No Elakku schedule installed."
    ;;
  *)
    echo "Usage: $0 install|remove|status" >&2; exit 1 ;;
esac
