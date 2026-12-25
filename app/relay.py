"""The always-on relay: a tiny Cloudflare Worker with its D1 database, in your own free Cloudflare account (relay/).
Telegram sends your taps there (a webhook that never sleeps), the swipe deck opens there inside Telegram, and your
own Elakku collects them over HTTPS whenever it's on. Nothing heavy runs there, so it stays far inside the free
allowance (100,000 requests a day); going over pauses it until midnight UTC, never for a month (Render's way).

If the relay stops answering for 10 minutes, Elakku takes the bot back and asks Telegram itself (long polling;
Telegram keeps messages 24 hours), and hands it back to the relay once it answers again: no single host can stop
the bot.

Set up once from Connections → Always on: you create a free Cloudflare account and an API token (template "Edit
Cloudflare Workers", plus D1 Edit) and paste it; Elakku creates the database, uploads the worker and points your
bot at it. The settings are kept in relay.json (only this account can read it).
"""
import json
import os
import secrets
import time
from pathlib import Path

import httpx

from .config import DATA_DIR, log

CF = "https://api.cloudflare.com/client/v4"
NAME = "elakku-relay"  # the worker's and the database's name in your Cloudflare account
CODE = Path(__file__).resolve().parent.parent / "relay"
# The online server keeps its own (app/hosted/gateway.py), and gives the owner's workspace its path.
CONFIG = Path(os.environ.get("ELAKKU_RELAY_CONFIG") or DATA_DIR / "relay.json")
DOWN_AFTER = 600  # seconds without an answer before Elakku asks Telegram itself
RETRY_EVERY = 600  # while asking Telegram itself: how often to try the relay again
COMPATIBILITY = "2026-12-01"


# --- settings ---------------------------------------------------------------------------------------------------

def load() -> dict:
    try:
        return json.loads(CONFIG.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def save(cfg: dict) -> None:
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(cfg, indent=1))
    try:
        os.chmod(CONFIG, 0o600)
    except OSError:
        pass


def configured(cfg: dict | None = None) -> bool:
    cfg = load() if cfg is None else cfg
    return bool(cfg.get("url") and cfg.get("key") and cfg.get("on", True))


def forget() -> None:
    CONFIG.unlink(missing_ok=True)


# --- talking to the relay ---------------------------------------------------------------------------------------

def _auth(cfg: dict) -> dict:
    return {"Authorization": f"Bearer {cfg['key']}"}


def health(cfg: dict | None = None) -> bool:
    cfg = cfg or load()
    try:
        r = httpx.get(cfg["url"] + "/health", timeout=10)
        return r.status_code == 200 and r.json().get("ok") is True
    except (httpx.HTTPError, ValueError, KeyError):
        return False


def pull(cfg: dict, limit: int = 50) -> list[dict]:
    """Taps and messages waiting in the relay (each is handed out again after 2 minutes until acknowledged)."""
    r = httpx.get(cfg["url"] + "/pull", params={"limit": limit}, headers=_auth(cfg), timeout=20)
    r.raise_for_status()
    return r.json().get("updates") or []


def ack(cfg: dict, ids: list[int]) -> None:
    if ids:
        httpx.post(cfg["url"] + "/ack", json={"ids": ids}, headers=_auth(cfg), timeout=20).raise_for_status()


def push_deck(cards: list[dict], cfg: dict | None = None) -> bool:
    """Today's swipe deck for the Mini App (job cards only: title, company, place, pay, fit, flags, link)."""
    cfg = cfg or load()
    if not configured(cfg):
        return False
    try:
        httpx.put(cfg["url"] + "/deck", json={"cards": cards, "at": int(time.time())}, headers=_auth(cfg),
                  timeout=20).raise_for_status()
        return True
    except httpx.HTTPError as e:
        log.info("Relay: the swipe deck wasn't saved (%s)", type(e).__name__)
        return False


def app_url(cfg: dict | None = None) -> str:
    """The swipe deck's address inside Telegram, when the relay is set up."""
    cfg = cfg or load()
    return cfg["url"] + "/app" if configured(cfg) else ""


def swipe_update(u: dict) -> dict:
    """A swipe from the Mini App, as the button tap it stands for (✅ = make my CV, ⏰ = tomorrow, ❌ = not for me)."""
    s = u.get("elakku_swipe") or {}
    code = {"yes": "cv", "later": "lt", "no": "no"}.get(s.get("action"), "")
    if not code or not str(s.get("job_id", "")).isdigit():
        return {}
    return {"update_id": u.get("update_id"),
            "callback_query": {"id": "", "data": f"{code}:{int(s['job_id'])}", "from": {"id": s.get("chat_id")},
                               "message": {"chat": {"id": s.get("chat_id")}}}}


# --- the bot's feed: the relay, or Telegram itself when the relay is down ---------------------------------------

class Feed:
    """Where this Elakku gets the bot's updates: the relay while it answers, else Telegram's own long polling (and
    back again). `updates()` returns Telegram-shaped updates; call `done(updates)` after handling them."""

    def __init__(self, tok: str, cfg: dict | None = None, clock=time.time):
        self.tok, self.cfg, self.clock = tok, cfg if cfg is not None else load(), clock
        self.had_relay = configured(self.cfg)
        self.mode = "relay" if self.had_relay else "poll"
        self.failing_since = 0.0
        self.last_try = 0.0
        self.offset = 0
        self.idle_since = clock()

    def _tg(self, method: str, wait: float = 20, **params):
        r = httpx.post(f"https://api.telegram.org/bot{self.tok}/{method}", json=params, timeout=wait)
        data = r.json()
        if not data.get("ok"):
            raise ValueError(data.get("description", "Telegram refused the request"))
        return data["result"]

    def point_bot_at_relay(self) -> None:
        self._tg("setWebhook", url=self.cfg["url"] + "/tg", secret_token=self.cfg["tg_secret"],
                 allowed_updates=["message", "callback_query"])

    def wait(self) -> float:
        """Seconds to wait before the next pull: soon after activity, slower when quiet (fewer requests)."""
        if self.mode != "relay":
            return 0
        quiet = self.clock() - self.idle_since
        return 2 if quiet < 120 else 5 if quiet < 900 else 15

    def updates(self) -> list[dict]:
        if self.mode == "relay":
            try:
                got = pull(self.cfg)
                self.failing_since = 0.0
            except (httpx.HTTPError, ValueError) as e:
                now = self.clock()
                self.failing_since = self.failing_since or now
                if now - self.failing_since >= DOWN_AFTER:
                    log.warning("Relay: no answer for %d minutes (%s); asking Telegram directly", DOWN_AFTER // 60,
                                type(e).__name__)
                    try:
                        self._tg("deleteWebhook")
                        self.mode, self.last_try = "poll", now
                    except (httpx.HTTPError, ValueError) as e2:
                        log.warning("Telegram: %s", e2)
                return []
            if got:
                self.idle_since = self.clock()
            return [swipe_update(u) if "elakku_swipe" in u else u for u in got]
        if configured(self.cfg) and self.clock() - self.last_try >= RETRY_EVERY:  # the relay may be back
            self.last_try = self.clock()
            if health(self.cfg):
                try:
                    self.point_bot_at_relay()
                    self.mode, self.failing_since, self.idle_since = "relay", 0.0, self.clock()
                    log.info("Relay: answering again; the bot is back on it")
                    return []
                except (httpx.HTTPError, ValueError) as e:
                    log.warning("Relay: couldn't point the bot at it: %s", e)
        got = self._tg("getUpdates", wait=65, offset=self.offset, timeout=50)
        if got:
            self.offset = got[-1]["update_id"] + 1
        return got

    def done(self, updates: list[dict]) -> None:
        if self.mode == "relay":
            try:
                ack(self.cfg, [u["update_id"] for u in updates if u.get("update_id") is not None])
            except httpx.HTTPError as e:
                log.info("Relay: acknowledgement failed (%s); the updates come again in 2 minutes", type(e).__name__)


# --- setting it up in your Cloudflare account -------------------------------------------------------------------

def _cf(method: str, path: str, token: str, **kw):
    r = httpx.request(method, CF + path, headers={"Authorization": f"Bearer {token}", **kw.pop("headers", {})},
                      timeout=60, **kw)
    try:
        data = r.json()
    except ValueError:
        raise ValueError(f"Cloudflare answered {r.status_code} without details. Try again in a minute.")
    if not data.get("success"):
        errs = "; ".join(str(e.get("message", e)) for e in data.get("errors") or []) or f"HTTP {r.status_code}"
        if r.status_code in (401, 403):
            errs += (". The token needs these permissions: Account → Workers Scripts: Edit, Account → D1: Edit, "
                     "Account → Account Settings: Read (the template \"Edit Cloudflare Workers\" plus D1 Edit)")
        raise ValueError(f"Cloudflare refused: {errs}")
    return data.get("result")


def _modules() -> dict[str, tuple[str, bytes, str]]:
    return {"worker.js": ("worker.js", (CODE / "worker.js").read_bytes(), "application/javascript+module"),
            "core.js": ("core.js", (CODE / "core.js").read_bytes(), "application/javascript+module"),
            "miniapp.html": ("miniapp.html", (CODE / "miniapp.html").read_bytes(), "text/plain")}


def deploy(api_token: str, bot_token: str, owner_id: str = "") -> dict:
    """Create (or update) the relay in your Cloudflare account and point your bot at it. Returns the settings.
    Raises ValueError with what to do when Cloudflare refuses."""
    api_token = api_token.strip()
    old = load()
    accounts = _cf("GET", "/accounts", api_token) or []
    if not accounts:
        raise ValueError("This token can't see any Cloudflare account. Make it for your account (Account Resources: "
                         "All accounts, or yours).")
    acc = old.get("account") if old.get("account") in [a["id"] for a in accounts] else accounts[0]["id"]
    dbs = _cf("GET", f"/accounts/{acc}/d1/database", api_token, params={"name": NAME}) or []
    db = next((d["uuid"] for d in dbs if d.get("name") == NAME), "") or \
        _cf("POST", f"/accounts/{acc}/d1/database", api_token, json={"name": NAME})["uuid"]
    _cf("POST", f"/accounts/{acc}/d1/database/{db}/query", api_token, json={"sql": (CODE / "schema.sql").read_text()})
    key = old.get("key") or secrets.token_urlsafe(32)
    tg_secret = old.get("tg_secret") or secrets.token_hex(24)
    meta = {"main_module": "worker.js", "compatibility_date": COMPATIBILITY,
            "bindings": [{"type": "d1", "name": "DB", "id": db},
                         {"type": "secret_text", "name": "RELAY_KEY", "text": key},
                         {"type": "secret_text", "name": "TG_SECRET", "text": tg_secret},
                         {"type": "secret_text", "name": "BOT_TOKEN", "text": bot_token},
                         {"type": "plain_text", "name": "OWNER_ID", "text": str(owner_id or "")}]}
    files = {"metadata": (None, json.dumps(meta), "application/json"), **_modules()}
    _cf("PUT", f"/accounts/{acc}/workers/scripts/{NAME}", api_token, files=files)
    _cf("PUT", f"/accounts/{acc}/workers/scripts/{NAME}/schedules", api_token, json=[{"cron": "17 3 * * *"}])
    try:
        sub = (_cf("GET", f"/accounts/{acc}/workers/subdomain", api_token) or {}).get("subdomain")
    except ValueError:
        sub = ""
    if not sub:  # a brand-new account has no workers.dev name yet: pick one
        sub = (_cf("PUT", f"/accounts/{acc}/workers/subdomain", api_token,
                   json={"subdomain": f"elakku-{secrets.token_hex(3)}"}) or {}).get("subdomain")
    _cf("POST", f"/accounts/{acc}/workers/scripts/{NAME}/subdomain", api_token,
        json={"enabled": True, "previews_enabled": False})
    cfg = {"url": f"https://{NAME}.{sub}.workers.dev", "key": key, "tg_secret": tg_secret, "account": acc, "db": db,
           "api_token": api_token, "owner_id": str(owner_id or ""), "on": True,
           "at": time.strftime("%Y-%m-%d %H:%M")}
    for _ in range(12):  # a new workers.dev address takes a few seconds to answer
        if health(cfg):
            break
        time.sleep(5)
    else:
        save({**cfg, "on": False})
        raise ValueError(f"The relay was created at {cfg['url']} but doesn't answer yet. Wait a minute and press "
                         "Set up again (nothing is lost).")
    save(cfg)
    Feed(bot_token, cfg).point_bot_at_relay()
    log.info("Relay ready at %s", cfg["url"])
    return cfg


def status(cfg: dict | None = None) -> dict:
    """For the Connections page: {"on", "url", "ok", "at"} (never the keys)."""
    cfg = load() if cfg is None else cfg
    return {"on": configured(cfg), "url": cfg.get("url", ""), "at": cfg.get("at", ""),
            "ok": health(cfg) if configured(cfg) else False}
