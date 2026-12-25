"""Settings for the online version, from environment variables (see deploy/.env.example)."""
import os
import secrets
from pathlib import Path

from ..config import ROOT, _path

HOSTED_ROOT = _path(os.environ.get("ELAKKU_HOSTED_ROOT", "hosted-data"))
USERS_DIR = HOSTED_ROOT / "users"
# Workspace sockets. Unix socket paths must stay under ~100 characters, so a deep folder falls back to a
# short private one in the system's temporary folder.
RUN_DIR = Path(os.environ.get("ELAKKU_RUN_DIR") or HOSTED_ROOT / "run")
if len(str(RUN_DIR / "u0000000.sock")) > 100:
    import hashlib
    import tempfile
    RUN_DIR = Path(tempfile.gettempdir()) / f"elakku-{hashlib.sha1(str(HOSTED_ROOT).encode()).hexdigest()[:10]}"
BACKUPS_DIR = HOSTED_ROOT / "backups"
STORE_PATH = HOSTED_ROOT / "gateway.db"

APP_NAME = os.environ.get("ELAKKU_APP_NAME", "Elakku")
# e.g. https://jobs.example.com. Render gives its own address, so nothing needs setting there.
PUBLIC_URL = (os.environ.get("ELAKKU_PUBLIC_URL") or os.environ.get("RENDER_EXTERNAL_URL") or "").rstrip("/")
if PUBLIC_URL:
    os.environ["ELAKKU_PUBLIC_URL"] = PUBLIC_URL  # the workspaces' links (in Telegram and emails) too
CONTACT_EMAIL = os.environ.get("ELAKKU_CONTACT_EMAIL", "")                # privacy and grievance contact
OPERATOR = os.environ.get("ELAKKU_OPERATOR", "")                          # who runs this server (person or company)
SERVER_REGION = os.environ.get("ELAKKU_SERVER_REGION", "")                # e.g. "Oracle Cloud, Mumbai (India)"
INBOUND_DOMAIN = os.environ.get("ELAKKU_INBOUND_DOMAIN", "")              # e.g. in.example.com (email forwarding)
INBOUND_SECRET = os.environ.get("ELAKKU_INBOUND_SECRET", "")              # shared with the email worker
IDLE_MINUTES = int(os.environ.get("ELAKKU_IDLE_MINUTES", "20"))
MAX_WORKSPACES = int(os.environ.get("ELAKKU_MAX_WORKSPACES", "40"))     # running at once; the least recent is stopped
KEEP_WARM = int(os.environ.get("ELAKKU_KEEP_WARM", "2"))               # the most recent workspaces never stop for idling
TRUST_PROXY = os.environ.get("ELAKKU_TRUST_PROXY", "1") == "1"            # behind Caddy: read the client IP it adds
# Which address a visitor comes from, for the sign-in and connection limits. The first X-Forwarded-For entry is
# whatever the visitor's browser sent, so it's never used. Render sits behind Cloudflare, which always writes
# CF-Connecting-IP itself (a visitor's own value is replaced); elsewhere the entry the nearest proxy added (the last
# one, or PROXY_HOPS from the end when there are several proxies, e.g. Cloudflare in front of Caddy).
CLIENT_IP_HEADER = os.environ.get("ELAKKU_CLIENT_IP_HEADER", "cf-connecting-ip" if os.environ.get("RENDER") else "").lower()
PROXY_HOPS = max(1, int(os.environ.get("ELAKKU_PROXY_HOPS", "1")))
BACKUP_KEEP = int(os.environ.get("ELAKKU_BACKUP_KEEP", "7"))
RCLONE_REMOTE = os.environ.get("ELAKKU_RCLONE_REMOTE", "")                # e.g. r2:elakku-backups (optional)
TELEGRAM_TOKEN = os.environ.get("ELAKKU_TELEGRAM_TOKEN", "")              # the server's bot, from @BotFather (optional)
# Keeping the data elsewhere, for hosts whose disk is wiped on every restart (see app/hosted/sync.py).
SYNC_REMOTE = os.environ.get("ELAKKU_SYNC_REMOTE", "")                    # hf:<user>/<dataset>, or folder:/path
SYNC_TOKEN = os.environ.get("ELAKKU_SYNC_TOKEN", "")                      # Hugging Face token for that dataset only
SYNC_KEY = os.environ.get("ELAKKU_SYNC_KEY", "")                          # long random text that locks the snapshots
SYNC_MINUTES = int(os.environ.get("ELAKKU_SYNC_MINUTES", "30"))  # and on every stop; each save is a few MB of a free plan's traffic
SYNC_KEEP = int(os.environ.get("ELAKKU_SYNC_KEEP", "5"))                 # newest snapshots kept (none older than BACKUP_KEEP days)
CRON_SECRET = os.environ.get("ELAKKU_CRON_SECRET", "")                    # lets .github/workflows/daily.yml start the daily search

# Plans (see app/hosted/billing.py). Prices are in paise (₹99 = 9900). Without Razorpay keys there is no paid plan
# and no AI limit.
OPERATOR_ADDRESS = os.environ.get("ELAKKU_OPERATOR_ADDRESS", "")          # shown on the contact page (Razorpay asks for it)
RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID", "")
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET", "")
RAZORPAY_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET", "")
PRICE_30 = int(os.environ.get("ELAKKU_PRICE_30_DAYS", "9900"))
PRICE_90 = int(os.environ.get("ELAKKU_PRICE_90_DAYS", "24900"))
FREE_AI_PER_MONTH = int(os.environ.get("ELAKKU_FREE_AI_PER_MONTH", "10"))
PRO_AI_PER_MONTH = int(os.environ.get("ELAKKU_PRO_AI_PER_MONTH", "300"))
REFUND_DAYS = int(os.environ.get("ELAKKU_REFUND_DAYS", "7"))

for d in (HOSTED_ROOT, USERS_DIR, RUN_DIR, BACKUPS_DIR):
    d.mkdir(parents=True, exist_ok=True)
RUN_DIR.chmod(0o700)

# Or the bot a laptop's Elakku handed over (POST /api/telegram/adopt): kept with the server's other keys, which are
# saved with the data (app/hosted/sync.py), so it survives restarts without being set on the host.
TELEGRAM_FILE = HOSTED_ROOT / "telegram_token.key"
if not TELEGRAM_TOKEN and TELEGRAM_FILE.exists():
    TELEGRAM_TOKEN = TELEGRAM_FILE.read_text().strip()
if TELEGRAM_TOKEN:
    os.environ["ELAKKU_TELEGRAM_TOKEN"] = TELEGRAM_TOKEN  # what the workspaces are given (app/hosted/workspaces.py)


def _secret(name: str) -> str:
    """A random secret kept in the data folder, created on first use (or taken from the environment)."""
    env = os.environ.get(f"ELAKKU_{name.upper()}")
    if env:
        return env
    path = HOSTED_ROOT / f"{name}.key"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text().strip()


SESSION_SECRET = _secret("session_secret")
GATEWAY_SECRET = _secret("gateway_secret")
