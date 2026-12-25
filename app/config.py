"""Settings, loaded from environment variables and an optional .env file."""
import logging
import os
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import alias_env

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv() -> None:
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    for line in env_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip())


_load_dotenv()
alias_env()


def _path(value: str) -> Path:
    p = Path(value)
    return p if p.is_absolute() else ROOT / p


HOST = os.environ.get("ELAKKU_HOST", "127.0.0.1")
PORT = int(os.environ.get("ELAKKU_PORT", "8000"))
DATA_DIR = _path(os.environ.get("ELAKKU_DATA_DIR", "data"))
# Public data every account can share online (sponsor registers, Odoo's partner directory), fetched once for all of
# them; on a laptop, the data folder.
SHARED_DIR = _path(os.environ["ELAKKU_SHARED_DIR"]) if os.environ.get("ELAKKU_SHARED_DIR") else DATA_DIR
HTTP_TIMEOUT = float(os.environ.get("ELAKKU_HTTP_TIMEOUT", "15"))
DB_PATH = DATA_DIR / "elakku.db"
if not DB_PATH.exists() and (DATA_DIR / "jobpilot.db").exists():  # its name before the rename
    for end in ("", "-journal", "-wal", "-shm"):
        if (DATA_DIR / f"jobpilot.db{end}").exists():
            (DATA_DIR / f"jobpilot.db{end}").rename(DATA_DIR / f"elakku.db{end}")
PROFILE_PATH = DATA_DIR / "master_profile.json"
BACKUP_DIR = DATA_DIR / "backups"
OUTPUT_DIR = _path(os.environ.get("ELAKKU_OUTPUT_DIR", "output"))
LOG_DIR = _path(os.environ.get("ELAKKU_LOG_DIR", "logs"))

# Online (hosted) mode: this process is one person's workspace behind the sign-in gateway (app/hosted).
# It only answers requests carrying the gateway's secret; everything else about the app is unchanged.
HOSTED = os.environ.get("ELAKKU_HOSTED") == "1"
# A real computer (the laptop, or the online version run on one: the gateway sets ELAKKU_LOCAL_BROWSER there), not
# Render: it may open a browser to fill forms and send mail over Gmail's mail port, both of which Render's free plan can't.
def on_computer() -> bool:
    return not HOSTED or os.environ.get("ELAKKU_LOCAL_BROWSER") == "1"
GATEWAY_SECRET = os.environ.get("ELAKKU_GATEWAY_SECRET", "")
APP_NAME = os.environ.get("ELAKKU_APP_NAME", "Elakku")
# The address you open Elakku at from your other devices: the online version's https address, or on a laptop
# its Tailscale address (https://laptop.tail1234.ts.net). Telegram and phone alerts link there; empty on a laptop
# means links point to this computer only.
PUBLIC_URL = os.environ.get("ELAKKU_PUBLIC_URL", "").rstrip("/")
LINK_URL = PUBLIC_URL or f"http://127.0.0.1:{PORT}"
# The online Elakku this laptop connects to (Connections → Online Elakku); change it for your own server.
PROJECT_URL = os.environ.get("ELAKKU_PROJECT_URL", "https://github.com/Yusufi8/elakku-app")  # the public source code
ONLINE_URL = os.environ.get("ELAKKU_ONLINE_URL", "").rstrip("/")  # your online Elakku, when you run one

for d in (DATA_DIR, BACKUP_DIR, LOG_DIR):
    d.mkdir(parents=True, exist_ok=True)


def setup_logging() -> logging.Logger:
    logger = logging.getLogger("elakku")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    file_handler = RotatingFileHandler(LOG_DIR / "elakku.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(fmt)
    logger.addHandler(file_handler)
    stream = logging.StreamHandler()
    stream.setFormatter(fmt)
    logger.addHandler(stream)
    return logger


log = setup_logging()
