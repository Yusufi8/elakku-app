"""Store connector passwords in the system keyring (GNOME Keyring / KWallet), never in the database or .env.

If no keyring is available, falls back to data/secrets.json readable only by you,
and says so on the Connections page. Online, every account uses its own data/secrets.json (never the server's
keyring), with each value encrypted by a key kept outside the account's folder, so a copy of the folder alone
doesn't give away a Gmail app password or an AI key.
"""
import base64
import hashlib
import json
import os
import time

from ..config import DATA_DIR, GATEWAY_SECRET, HOSTED, log

SERVICE = "elakku"
OLD_SERVICE = "jobpilot"  # where passwords were kept before the rename: moved over the first time they're read
FALLBACK = DATA_DIR / "secrets.json"


def lock_for(seed: str):
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(f"secrets:{seed}".encode()).digest()))


def _lock():
    """The online version's lock for stored values: made from this account's own gateway key (kept outside its folder)."""
    if not (HOSTED and GATEWAY_SECRET):
        return None
    return lock_for(GATEWAY_SECRET)


def relock(path, old_seed: str, new_seed: str) -> int:
    """Values locked with old_seed's key are locked again with new_seed's; how many. Used by the gateway when each
    account got its own key (December 2026): until then every account's values were locked with the server's one."""
    from cryptography.fernet import InvalidToken
    if not (old_seed and new_seed) or not path.exists():
        return 0
    data, old, new, moved = json.loads(path.read_text()), lock_for(old_seed), lock_for(new_seed), 0
    for name, value in data.items():
        if not (isinstance(value, str) and value.startswith("enc:")):
            continue
        try:
            new.decrypt(value[4:].encode())
            continue  # already on the new key
        except InvalidToken:
            pass
        try:
            data[name] = "enc:" + new.encrypt(old.decrypt(value[4:].encode())).decode()
            moved += 1
        except InvalidToken:
            pass  # neither key opens it: left as it is (the person connects it again)
    if moved:
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data))
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    return moved


def _keyring():
    if HOSTED:
        return None  # the server's keyring isn't the account's: each account keeps its own file
    try:
        import keyring
        from keyring.backends.fail import Keyring as FailKeyring
        from keyring.backends.null import Keyring as NullKeyring
        kr = keyring.get_keyring()
        # The null keyring keeps nothing and says nothing: a key "saved" there was lost (30 Dec, found by the smoke test)
        return None if isinstance(kr, (FailKeyring, NullKeyring)) else keyring
    except Exception:  # no keyring library or no backend
        return None


def backend_name() -> str:
    kr = _keyring()
    if HOSTED:
        return "your account's private folder on the server, encrypted"
    return f"system keyring ({type(kr.get_keyring()).__name__})" if kr else "file data/secrets.json (only you can read it)"


def _read_fallback() -> dict:
    return json.loads(FALLBACK.read_text()) if FALLBACK.exists() else {}


# The system keyring answers over D-Bus, about 16 ms a read, and a page may ask for several secrets: keep what it
# says for a short while. Short, so a secret changed by another process is seen soon. The file store is quick: not kept.
_CACHE: dict[str, tuple[float, str | None]] = {}
CACHE_SECONDS = 30


def set_secret(name: str, value: str) -> None:
    _CACHE.pop(name, None)
    kr = _keyring()
    if kr:
        try:
            kr.set_password(SERVICE, name, value)
            return
        except Exception as e:
            log.warning("Keyring write failed (%s); using the protected file", type(e).__name__)
    data = _read_fallback()
    lock = _lock()
    data[name] = "enc:" + lock.encrypt(value.encode()).decode() if lock else value
    FALLBACK.write_text(json.dumps(data))
    os.chmod(FALLBACK, 0o600)


def get_secret(name: str) -> str | None:
    if _keyring() is None:
        return _read_secret(name)
    hit = _CACHE.get(name)
    if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    value = _read_secret(name)
    _CACHE[name] = (time.monotonic(), value)
    return value


_told: set[str] = set()


def _keyring_trouble(e: Exception) -> None:
    """Said once per kind of trouble: a background service often has no keyring at all (then the encrypted file is
    used), and a warning on every read filled the log."""
    kind = type(e).__name__
    if kind not in _told:
        _told.add(kind)
        log.warning("The system keyring didn't answer (%s): using the encrypted file instead (said once)", kind)


def _read_secret(name: str) -> str | None:
    kr = _keyring()
    if kr:
        try:
            value = kr.get_password(SERVICE, name)
            if value is not None:
                return value
            value = kr.get_password(OLD_SERVICE, name)
            if value is not None:
                kr.set_password(SERVICE, name, value)
                return value
        except Exception as e:
            _keyring_trouble(e)
    value = _read_fallback().get(name)
    if isinstance(value, str) and value.startswith("enc:") and _lock():
        from cryptography.fernet import InvalidToken
        try:
            return _lock().decrypt(value[4:].encode()).decode()
        except InvalidToken:
            log.warning("A stored secret couldn't be opened with this server's key: connect it again")
            return None
    return value


def delete_secret(name: str) -> None:
    _CACHE.pop(name, None)
    kr = _keyring()
    if kr:
        try:
            kr.delete_password(SERVICE, name)
        except Exception:
            pass
        try:
            kr.delete_password(OLD_SERVICE, name)
        except Exception:
            pass
    data = _read_fallback()
    if name in data:
        del data[name]
        FALLBACK.write_text(json.dumps(data))
