"""Let GitHub's daily-search workflow start the search without a shared secret.

A GitHub Actions run can ask GitHub for a short-lived token signed by GitHub (OpenID Connect) that says which
repository, branch and workflow it comes from. The server checks GitHub's signature and those claims, so nothing
has to be copied into GitHub's or the host's settings by hand. Only the repository this server was deployed from
is accepted (Render names it in RENDER_GIT_REPO_SLUG; elsewhere set ELAKKU_CRON_REPO), and only its daily.yml
workflow on the main branch, started by the schedule or by hand.
"""
import base64
import json
import os
import threading
import time

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ISSUER = "https://token.actions.githubusercontent.com"
JWKS_URL = f"{ISSUER}/.well-known/jwks"
AUDIENCE = "elakku-daily-search"
WORKFLOW = ".github/workflows/daily.yml"
EVENTS = {"schedule", "workflow_dispatch"}
REPO = (os.environ.get("ELAKKU_CRON_REPO") or os.environ.get("RENDER_GIT_REPO_SLUG") or "").strip()

_keys: dict[str, rsa.RSAPublicKey] = {}
_fetched = 0.0
_lock = threading.Lock()


def _b64(part: str) -> bytes:
    return base64.urlsafe_b64decode(part + "=" * (-len(part) % 4))


def _key(kid: str) -> rsa.RSAPublicKey | None:
    """GitHub's signing key by its id, fetched again at most once a minute when an unknown one turns up."""
    global _fetched
    with _lock:
        if kid not in _keys and time.time() - _fetched > 60:
            _fetched = time.time()
            for k in httpx.get(JWKS_URL, timeout=10).json().get("keys", []):
                if k.get("kty") == "RSA" and k.get("kid"):
                    n, e = (int.from_bytes(_b64(k[x]), "big") for x in ("n", "e"))
                    _keys[k["kid"]] = rsa.RSAPublicNumbers(e, n).public_key()
        return _keys.get(kid)


def claims(token: str, repo: str = "", now: float | None = None) -> dict | None:
    """The token's claims when it is a valid token from this server's own daily.yml run, else None."""
    repo = repo or REPO
    try:
        head, body, sig = token.split(".")
        header, data = json.loads(_b64(head)), json.loads(_b64(body))
        if not repo or header.get("alg") != "RS256":
            return None
        key = _key(header.get("kid", ""))
        if not key:
            return None
        key.verify(_b64(sig), f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256())
    except (ValueError, KeyError, InvalidSignature, httpx.HTTPError):
        return None
    now = now or time.time()
    aud = data.get("aud")
    ok = (data.get("iss") == ISSUER and (aud == AUDIENCE or (isinstance(aud, list) and AUDIENCE in aud))
          and data.get("exp", 0) > now and data.get("nbf", 0) <= now + 60
          and data.get("repository", "").lower() == repo.lower() and data.get("ref") == "refs/heads/main"
          and data.get("event_name") in EVENTS
          and data.get("workflow_ref", "").lower().startswith(f"{repo}/{WORKFLOW}@refs/heads/main".lower()))
    return data if ok else None
