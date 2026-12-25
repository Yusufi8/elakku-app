#!/bin/sh
# One-time setup of the always-on Elakku server (Ubuntu, e.g. Oracle Cloud Always Free). Run it on the server,
# from the cloned repository:
#     ~/elakku/deploy/server/setup.sh you@example.com "Your Name"
# It opens the web ports, installs Docker, writes deploy/.env, starts Elakku with HTTPS, turns on automatic
# updates from GitHub and prints the link to create your account. Safe to run again.
set -eu
EMAIL="${1:?Usage: setup.sh you@example.com \"Your Name\" [https://<name>.netlify.app]}"
NAME="${2:?Usage: setup.sh you@example.com \"Your Name\" [https://<name>.netlify.app]}"
FRONT_DOOR="${3:-https://elakku.netlify.app}"
DEPLOY="$(cd "$(dirname "$0")/.." && pwd)"
cd "$DEPLOY"

echo "1/5  Opening ports 80 and 443 (Oracle's Ubuntu blocks them inside the server too)"
if ! sudo iptables -C INPUT -p tcp -m multiport --dports 80,443 -j ACCEPT 2>/dev/null; then
  sudo iptables -I INPUT 6 -p tcp -m multiport --dports 80,443 -j ACCEPT
  command -v netfilter-persistent >/dev/null && sudo netfilter-persistent save
fi

echo "2/5  Installing Docker"
command -v docker >/dev/null || curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker "$USER"

echo "3/5  Writing deploy/.env"
if [ ! -f .env ]; then
  ip="$(curl -fsS https://api.ipify.org)"
  domain="$(echo "$ip" | tr . -).sslip.io"
  sed -e "s#^ELAKKU_DOMAIN=.*#ELAKKU_DOMAIN=$domain#" \
      -e "s#^ELAKKU_PUBLIC_URL=.*#ELAKKU_PUBLIC_URL=$FRONT_DOOR#" \
      -e "s#^ELAKKU_OPERATOR=.*#ELAKKU_OPERATOR=$NAME#" \
      -e "s#^ELAKKU_CONTACT_EMAIL=.*#ELAKKU_CONTACT_EMAIL=$EMAIL#" .env.example > .env
  chmod 600 .env
fi
domain="$(sed -n 's/^ELAKKU_DOMAIN=//p' .env)"

echo "4/5  Starting Elakku (the first build takes about 10 minutes)"
sudo docker compose up -d --build
sudo docker compose exec -T ollama ollama pull "$(sed -n 's/^OLLAMA_MODEL=//p' .env)" >/dev/null || \
  echo "     The local AI model didn't download; run again later, or use Claude with your own key."

echo "5/5  Turning on automatic updates from GitHub (every 5 minutes)"
sudo tee /etc/systemd/system/elakku-update.service >/dev/null <<EOF
[Unit]
Description=Update Elakku when GitHub has new commits
[Service]
Type=oneshot
User=$USER
ExecStart=$DEPLOY/server/update.sh
EOF
sudo tee /etc/systemd/system/elakku-update.timer >/dev/null <<EOF
[Unit]
Description=Check GitHub for Elakku updates every 5 minutes
[Timer]
OnBootSec=2min
OnUnitActiveSec=5min
[Install]
WantedBy=timers.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now elakku-update.timer
git -C "$DEPLOY/.." rev-parse HEAD > "$DEPLOY/.deployed"

echo
echo "Done. This server's own address: https://$domain"
if ! sudo docker compose exec -T elakku python -m app.hosted users | grep -q .; then
  code="$(sudo docker compose exec -T elakku python -m app.hosted invite me | head -1)"
  echo "Create your account (once Netlify forwards to this server, or right now at the server's own address):"
  echo "    $FRONT_DOOR/signup?invite=$code"
  echo "    https://$domain/signup?invite=$code"
fi
