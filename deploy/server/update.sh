#!/bin/sh
# Runs every 5 minutes on the server (elakku-update.timer, set up by setup.sh). When main on GitHub has commits
# this server hasn't deployed yet, it pulls them and rebuilds. If the build fails, the running version stays and
# the next run tries again. Log: journalctl -u elakku-update
set -eu
DEPLOY="$(cd "$(dirname "$0")/.." && pwd)"
cd "$DEPLOY/.."
git fetch -q origin main
new="$(git rev-parse origin/main)"
[ "$new" = "$(cat "$DEPLOY/.deployed" 2>/dev/null)" ] && exit 0
git merge -q --ff-only origin/main
cd "$DEPLOY"
docker compose up -d --build
docker image prune -f >/dev/null
echo "$new" > .deployed
echo "Updated to $(git rev-parse --short "$new")"
