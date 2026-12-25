#!/usr/bin/env bash
# Staging: the online version (gateway + workspaces) on this computer, with its own empty data, to try a change
# before it goes live on Render. Nothing here touches the live server, its storage, its Telegram bot or payments:
# every live setting is blanked below (an empty value set here wins over .env).
#
#   scripts/staging.sh                 start it on http://127.0.0.1:8090
#   scripts/staging.sh invite          print a sign-up code for a test account
#   scripts/staging.sh users           list the test accounts
#   rm -rf staging/                    start again from nothing
#
# WhatsApp gets stand-in settings so its screens and webhook can be tried; messages to Meta then fail and wait,
# as they would with the window closed.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="${STAGING_ROOT:-$PWD/staging}"
mkdir -p "$ROOT"
for p in ELAKKU JOBPILOT; do
  for k in PUBLIC_URL ONLINE_URL TELEGRAM_TOKEN SYNC_REMOTE SYNC_TOKEN SYNC_KEY RCLONE_REMOTE CRON_SECRET INBOUND_DOMAIN \
           INBOUND_SECRET OPERATOR OPERATOR_ADDRESS CONTACT_EMAIL SERVER_REGION; do
    export "${p}_${k}="
  done
done
export RAZORPAY_KEY_ID="" RAZORPAY_KEY_SECRET="" RAZORPAY_WEBHOOK_SECRET=""
export ELAKKU_HOSTED_ROOT="$ROOT/hosted" ELAKKU_DATA_DIR="$ROOT/data" ELAKKU_OUTPUT_DIR="$ROOT/output" \
       ELAKKU_LOG_DIR="$ROOT/logs" ELAKKU_RUN_DIR="$ROOT/run" ELAKKU_TRUST_PROXY=0
export ELAKKU_WHATSAPP_TOKEN="${STAGING_WHATSAPP_TOKEN:-staging}" ELAKKU_WHATSAPP_PHONE_ID="${STAGING_WHATSAPP_PHONE_ID:-0}" \
       ELAKKU_WHATSAPP_APP_SECRET="${STAGING_WHATSAPP_APP_SECRET:-staging-app-secret}" \
       ELAKKU_WHATSAPP_VERIFY="${STAGING_WHATSAPP_VERIFY:-staging-verify}" \
       ELAKKU_WHATSAPP_NUMBER="${STAGING_WHATSAPP_NUMBER:-910000000000}"
cmd="${1:-serve}"
if [ "$cmd" = serve ]; then
  exec .venv/bin/python -m app.hosted serve --host 127.0.0.1 --port "${STAGING_PORT:-8090}"
fi
exec .venv/bin/python -m app.hosted "$@"
