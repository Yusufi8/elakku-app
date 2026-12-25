"""Sign-in for your other devices (phone, second laptop).

On the computer Elakku runs on, nothing changes: no password is asked. Any other device must sign in
with your password, and can't see anything until a password is set on the laptop. Requests that come
through a proxy or tunnel (they carry X-Forwarded-For and similar headers) count as other devices,
even though they arrive from 127.0.0.1.

The password is stored only as a salted scrypt hash in data/auth.json. A signed-in device keeps a
signed cookie for 30 days; "Sign out all devices" replaces the signing key, which ends every session.
"""
import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import socket
import subprocess
import time
from urllib.parse import urlsplit

from .config import DATA_DIR, PUBLIC_URL, ROOT

SETTINGS = DATA_DIR / "auth.json"
COOKIE = "elakku_session"
OLD_COOKIE = "jobpilot_session"  # from before the rename: still accepted until it runs out
SESSION_DAYS = 30
MIN_LENGTH = 8
LOCAL_ADDRESSES = {"127.0.0.1", "::1", "localhost"}
# Any of these means the request came through a proxy or tunnel (Caddy, nginx, Cloudflare, Tailscale Serve or
# Funnel, Netlify), so it counts as another device even though it arrives from 127.0.0.1.
PROXY_HEADERS = ("x-forwarded-for", "forwarded", "x-real-ip", "cf-connecting-ip", "tailscale-user-login",
                 "tailscale-funnel-request", "x-forwarded-host", "x-forwarded-proto", "via", "x-nf-client-connection-ip")
MAX_FAILURES, WINDOW = 8, 15 * 60  # wrong passwords allowed per device address per 15 minutes
_failures: dict[str, list[float]] = {}


def _load() -> dict:
    return json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}


def _save(data: dict) -> None:
    SETTINGS.write_text(json.dumps(data, indent=2))
    os.chmod(SETTINGS, 0o600)


def _hash(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**14, r=8, p=1, dklen=32)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${salt.hex()}${_hash(password, salt).hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, salt, digest = (stored or "").split("$")
    except ValueError:
        return False
    return hmac.compare_digest(_hash(password, bytes.fromhex(salt)).hex(), digest)


def has_password() -> bool:
    return bool(_load().get("hash"))


def set_password(password: str) -> None:
    if len(password) < MIN_LENGTH:
        raise ValueError(f"Use at least {MIN_LENGTH} characters.")
    _save({"hash": hash_password(password), "secret": secrets.token_hex(32)})


def check_password(password: str) -> bool:
    return verify_password(password, _load().get("hash", ""))


def remove_password() -> None:
    SETTINGS.unlink(missing_ok=True)


def sign_out_everywhere() -> None:
    data = _load()
    if data:
        data["secret"] = secrets.token_hex(32)
        _save(data)


# --- sessions -------------------------------------------------------------------------------------------

def _sign(text: str, secret: str) -> str:
    return hmac.new(secret.encode(), text.encode(), hashlib.sha256).hexdigest()


def new_session() -> str:
    expires = str(int(time.time()) + SESSION_DAYS * 86400)
    return f"{expires}.{_sign(expires, _load()['secret'])}"


def valid_session(value: str | None) -> bool:
    secret = _load().get("secret")
    if not value or not secret or "." not in value:
        return False
    expires, sig = value.split(".", 1)
    return expires.isdigit() and int(expires) > time.time() and hmac.compare_digest(sig, _sign(expires, secret))


# --- who is asking ------------------------------------------------------------------------------------------

def is_local(request) -> bool:
    """True only for a browser on this computer, not one reaching it through a proxy or tunnel."""
    host = request.client.host if request.client else ""
    return host in LOCAL_ADDRESSES and not any(h in request.headers for h in PROXY_HEADERS)


def safe_next(path: str) -> str:
    """Where to go after signing in: only a path on this site, never another site."""
    return path if re.fullmatch(r"/(?![/\\])[^\s]*", path or "") else "/"


def too_many_failures(address: str) -> bool:
    now = time.time()
    recent = [t for t in _failures.get(address, []) if now - t < WINDOW]
    if recent:
        _failures[address] = recent
    else:
        _failures.pop(address, None)  # only addresses with recent failures are kept, so the table can't grow for ever
    return len(recent) >= MAX_FAILURES


def record_failure(address: str) -> None:
    if len(_failures) > 10_000:  # many made-up addresses: drop the ones whose failures are over
        now = time.time()
        for a in [a for a, ts in _failures.items() if not ts or now - ts[-1] >= WINDOW]:
            del _failures[a]
    _failures.setdefault(address, []).append(time.time())


# --- other websites -------------------------------------------------------------------------------------------
# This computer never needs a password, so a web page you open here could make your browser send a form to
# Elakku (set a password, delete jobs). Changes are only accepted from Elakku's own pages or the extension,
# and only under Elakku's own address, not a website's name made to point at this computer (DNS rebinding).

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _name(netloc: str) -> str:
    """'Laptop.local:8000' -> 'laptop.local'; '[::1]:8000' -> '::1'."""
    host = netloc.strip().lower().rsplit("@", 1)[-1]
    if host.startswith("["):
        return host[1:].split("]", 1)[0]
    return host.rsplit(":", 1)[0] if host.count(":") == 1 else host


def allowed_host(netloc: str) -> bool:
    """Addresses Elakku answers to: this computer, an IP address (Wi-Fi, Tailscale), a one-word device name,
    a Tailscale name (….ts.net), a ….local name, or the address set in ELAKKU_PUBLIC_URL."""
    name = _name(netloc)
    if not name or "." not in name or name.endswith((".ts.net", ".local", ".localhost")):
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        from . import share  # the private link, only while sharing is on (app/share.py)
        if share.host() and name == _name(share.host()):
            return True
        return bool(PUBLIC_URL) and name == _name(urlsplit(PUBLIC_URL).netloc)


def from_extension(headers) -> bool:
    """The browser extension's header (X-JobPilot-Extension from extensions installed before the rename)."""
    return "1" in (headers.get("x-elakku-extension"), headers.get("x-jobpilot-extension"))


def from_other_site(request) -> bool:
    """True for a change (a form sent with POST and the like) that another website's page made the browser send."""
    h = request.headers
    if request.method not in UNSAFE_METHODS or from_extension(h):
        return False  # a web page can't add the extension's header without Elakku's permission, which it never gives
    own = {h.get("host", "").lower()} | {x.strip().lower() for x in h.get("x-forwarded-host", "").split(",") if x.strip()}
    if PUBLIC_URL:  # your own public address, e.g. a Netlify site that forwards to this computer (deploy/netlify/)
        own.add(urlsplit(PUBLIC_URL).netloc.lower())
    from . import share
    if share.host():  # the private link while sharing is on (app/share.py)
        own.add(share.host().lower())
    origin = h.get("origin")
    if origin:  # Tailscale's HTTPS address passes the phone's own address on in X-Forwarded-Host
        return urlsplit(origin).netloc.lower() not in own
    if h.get("sec-fetch-site") == "cross-site":
        return True
    referer = h.get("referer")
    return bool(referer) and urlsplit(referer).netloc.lower() not in own


# --- reaching Elakku from other devices -----------------------------------------------------------------

def addresses(port: int) -> list[dict]:
    """Links other devices can use: this computer on your Wi-Fi, and on Tailscale when it's installed."""
    out = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))  # picks the outgoing network interface; no packet is sent
            out.append({"label": "Same Wi-Fi", "url": f"http://{s.getsockname()[0]}:{port}"})
    except OSError:
        pass
    try:
        ip = subprocess.run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=5).stdout.split()
        if ip:
            out.append({"label": "Tailscale (anywhere)", "url": f"http://{ip[0]}:{port}"})
    except (OSError, subprocess.TimeoutExpired):
        pass
    return out


def set_listen_host(host: str) -> None:
    """Write ELAKKU_HOST into .env (used the next time Elakku starts), replacing any older ELAKKU_HOST or JOBPILOT_HOST line."""
    env = ROOT / ".env"
    lines = env.read_text(encoding="utf-8").splitlines() if env.exists() else []
    lines = [l for l in lines if not l.strip().startswith(("JOBPILOT_HOST=", "ELAKKU_HOST="))] + [f"ELAKKU_HOST={host}"]
    env.write_text("\n".join(lines) + "\n", encoding="utf-8")
