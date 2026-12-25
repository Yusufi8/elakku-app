"""Accounts and invite codes. Passwords are stored only as salted scrypt hashes."""
import hmac
import secrets
import sqlite3
import string
import time
from contextlib import closing
from datetime import datetime

from ..auth import hash_password, verify_password
from .config import INBOUND_DOMAIN, STORE_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, name TEXT NOT NULL DEFAULT '', pw TEXT NOT NULL,
  created TEXT NOT NULL, session_v INTEGER NOT NULL DEFAULT 1, inbox TEXT UNIQUE NOT NULL,
  admin INTEGER NOT NULL DEFAULT 0, consent TEXT NOT NULL DEFAULT '', last_seen TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS invites (
  code TEXT PRIMARY KEY, note TEXT NOT NULL DEFAULT '', created TEXT NOT NULL, used_by INTEGER, used_at TEXT);
CREATE TABLE IF NOT EXISTS usage (uid INTEGER NOT NULL, month TEXT NOT NULL, ai INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (uid, month));
CREATE TABLE IF NOT EXISTS payments (
  id INTEGER PRIMARY KEY, uid INTEGER NOT NULL, order_id TEXT UNIQUE NOT NULL, payment_id TEXT NOT NULL DEFAULT '',
  plan TEXT NOT NULL, amount INTEGER NOT NULL, days INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'created',
  created TEXT NOT NULL, paid_at TEXT NOT NULL DEFAULT '', refund_id TEXT NOT NULL DEFAULT '', refunded_at TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS requests (
  id INTEGER PRIMARY KEY, uid INTEGER, email TEXT NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL,
  created TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', reply TEXT NOT NULL DEFAULT '', resolved_at TEXT NOT NULL DEFAULT '');
CREATE TABLE IF NOT EXISTS notices (id INTEGER PRIMARY KEY, text TEXT NOT NULL, created TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS ended_sessions (sig TEXT PRIMARY KEY, until INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS pairs (code TEXT PRIMARY KEY, secret TEXT NOT NULL, created REAL NOT NULL, uid INTEGER);
CREATE TABLE IF NOT EXISTS resets (digest TEXT PRIMARY KEY, uid INTEGER NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS wa_usage (month TEXT PRIMARY KEY, sent INTEGER NOT NULL DEFAULT 0);
"""
ALPHABET = string.ascii_lowercase + string.digits


# Columns added after the first release: (name, definition).
LATER_COLUMNS = [("api_key", "TEXT NOT NULL DEFAULT ''"), ("cal_token", "TEXT NOT NULL DEFAULT ''"),
                 ("tg_code", "TEXT NOT NULL DEFAULT ''"), ("tg_chat", "TEXT NOT NULL DEFAULT ''"),
                 ("pro_until", "TEXT NOT NULL DEFAULT ''"), ("consent_version", "TEXT NOT NULL DEFAULT ''"),
                 ("tg_code_at", "REAL NOT NULL DEFAULT 0"), ("device_key", "TEXT NOT NULL DEFAULT ''"),
                 ("wa_number", "TEXT NOT NULL DEFAULT ''"), ("wa_code", "TEXT NOT NULL DEFAULT ''"),
                 ("wa_code_at", "REAL NOT NULL DEFAULT 0"), ("wa_last_in", "REAL NOT NULL DEFAULT 0")]
TG_CODE_MINUTES = 15  # a Telegram link code works this long
PAIR_HOURS = 24  # a laptop's connection request waits this long for the person's Connect
RESET_MINUTES = 30  # a link to set a new password works this long, once


def _db() -> sqlite3.Connection:
    con = sqlite3.connect(STORE_PATH)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    have = {r["name"] for r in con.execute("PRAGMA table_info(users)")}
    for name, ddl in LATER_COLUMNS:
        if name not in have:
            con.execute(f"ALTER TABLE users ADD COLUMN {name} {ddl}")
    return con


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _token(n: int) -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(n))


def inbox_address(user) -> str:
    return f"u-{user['inbox']}@{INBOUND_DOMAIN}" if INBOUND_DOMAIN and user else ""


# --- invites ---------------------------------------------------------------------------------------------

def create_invite(note: str = "") -> str:
    code = "-".join(_token(4) for _ in range(3))
    with closing(_db()) as con, con:
        con.execute("INSERT INTO invites (code, note, created) VALUES (?, ?, ?)", (code, note, _now()))
    return code


SETUP_NOTE = "owner setup"


def setup_code() -> str:
    """The code that makes the first account on an empty server (shown only in the server's log, which only the
    person running it can read). The same code until it's used, so a restart doesn't change it."""
    with closing(_db()) as con:
        row = con.execute("SELECT code FROM invites WHERE note = ? AND used_by IS NULL ORDER BY created DESC LIMIT 1",
                          (SETUP_NOTE,)).fetchone()
    return row["code"] if row else create_invite(SETUP_NOTE)


def invite_open(code: str) -> bool:
    with closing(_db()) as con:
        row = con.execute("SELECT used_by FROM invites WHERE code = ?", ((code or "").strip().lower(),)).fetchone()
    return row is not None and row["used_by"] is None


def invites() -> list[sqlite3.Row]:
    with closing(_db()) as con:
        return con.execute("SELECT i.*, u.email FROM invites i LEFT JOIN users u ON u.id = i.used_by "
                           "ORDER BY i.created DESC").fetchall()


# --- users -----------------------------------------------------------------------------------------------

def create_user(email: str, name: str, password: str, invite: str, consent: str, consent_version: str = "") -> int:
    """Uses up the invite. Raises ValueError with a message for the person when something is wrong."""
    email, invite = email.strip().lower(), invite.strip().lower()
    with closing(_db()) as con, con:
        row = con.execute("SELECT used_by FROM invites WHERE code = ?", (invite,)).fetchone()
        if row is None or row["used_by"] is not None:
            raise ValueError("That invite code isn't valid or was already used.")
        if con.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
            raise ValueError("There's already an account with that email. Sign in instead.")
        cur = con.execute("INSERT INTO users (email, name, pw, created, inbox, consent, consent_version) VALUES (?, ?, ?, ?, ?, ?, ?)",
                          (email, name.strip()[:100], hash_password(password), _now(), _token(12), consent, consent_version))
        con.execute("UPDATE invites SET used_by = ?, used_at = ? WHERE code = ?", (cur.lastrowid, _now(), invite))
        return cur.lastrowid


def get(uid: int):
    with closing(_db()) as con:
        return con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()


def by_email(email: str):
    with closing(_db()) as con:
        return con.execute("SELECT * FROM users WHERE email = ?", ((email or "").strip().lower(),)).fetchone()


def by_inbox(token: str):
    with closing(_db()) as con:
        return con.execute("SELECT * FROM users WHERE inbox = ?", (token,)).fetchone()


def users() -> list[sqlite3.Row]:
    with closing(_db()) as con:
        return con.execute("SELECT * FROM users ORDER BY id").fetchall()


def check_login(email: str, password: str):
    user = by_email(email)
    # Hash even when the email is unknown, so timing doesn't reveal which emails have accounts.
    ok = verify_password(password, user["pw"] if user else "scrypt$00$00")
    return user if user and ok else None


def set_password(uid: int, password: str) -> None:
    """Also ends every other session (the session version changes)."""
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET pw = ?, session_v = session_v + 1 WHERE id = ?", (hash_password(password), uid))
        con.execute("DELETE FROM resets WHERE uid = ?", (uid,))


# --- forgot password: a one-time link sent to the person's own Telegram chat ------------------------------------

def new_reset(uid: int, limit: bool = True) -> str | None:
    """A link's secret for setting a new password; only its hash is kept, and only the newest link works. None when
    one was made less than a minute ago (asking again doesn't flood the chat); limit=False for the operator's own
    `reset-password` command on the server's machine."""
    token, now = secrets.token_urlsafe(32), time.time()
    with closing(_db()) as con, con:
        con.execute("DELETE FROM resets WHERE created < ?", (now - RESET_MINUTES * 60,))
        if limit and con.execute("SELECT 1 FROM resets WHERE uid = ? AND created > ?", (uid, now - 60)).fetchone():
            return None
        con.execute("DELETE FROM resets WHERE uid = ?", (uid,))
        con.execute("INSERT INTO resets (digest, uid, created) VALUES (?, ?, ?)", (_digest(token), uid, now))
    return token


def reset_user(token: str):
    """The account a reset link is for, while it's unused and under RESET_MINUTES old."""
    if not token:
        return None
    with closing(_db()) as con:
        return con.execute("SELECT u.* FROM resets r JOIN users u ON u.id = r.uid WHERE r.digest = ? AND r.created > ?",
                           (_digest(token), time.time() - RESET_MINUTES * 60)).fetchone()


def use_reset(token: str, password: str):
    """Sets the new password and uses the link up, in one step; every session ends. The account, or None when the
    link is wrong, expired or already used."""
    user = reset_user(token)
    if not user:
        return None
    with closing(_db()) as con, con:
        if con.execute("DELETE FROM resets WHERE digest = ? AND created > ?",
                       (_digest(token), time.time() - RESET_MINUTES * 60)).rowcount != 1:
            return None  # used a moment ago
        con.execute("DELETE FROM resets WHERE uid = ?", (user["id"],))
        con.execute("UPDATE users SET pw = ?, session_v = session_v + 1 WHERE id = ?", (hash_password(password), user["id"]))
    return get(user["id"])


def end_sessions(uid: int) -> None:
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET session_v = session_v + 1 WHERE id = ?", (uid,))


def end_session(sig: str, until: int) -> None:
    """Sign out one device: its session cookie stops working, though it hasn't expired yet."""
    with closing(_db()) as con, con:
        con.execute("DELETE FROM ended_sessions WHERE until < ?", (int(time.time()),))
        con.execute("INSERT OR IGNORE INTO ended_sessions (sig, until) VALUES (?, ?)", (sig, until))


def session_ended(sig: str) -> bool:
    with closing(_db()) as con:
        return con.execute("SELECT 1 FROM ended_sessions WHERE sig = ?", (sig,)).fetchone() is not None


def touch(uid: int) -> None:
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET last_seen = ? WHERE id = ?", (_now(), uid))


def _digest(secret: str) -> str:
    import hashlib
    return hashlib.sha256(secret.encode()).hexdigest()


def new_api_key(uid: int) -> str:
    """A key for the browser extension. Only its hash is kept; a new key replaces the old one."""
    key = "jp_" + secrets.token_urlsafe(30)
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET api_key = ? WHERE id = ?", (_digest(key), uid))
    return key


def by_api_key(key: str):
    """The browser extension's key, or the laptop's (each replaced on its own)."""
    if not key or not key.startswith("jp_"):
        return None
    with closing(_db()) as con:
        return con.execute("SELECT * FROM users WHERE api_key = ?1 OR device_key = ?1", (_digest(key),)).fetchone()


# --- connecting a laptop without copying a key: it asks for a code, you press Connect online, it collects its key --

def new_pair() -> tuple[str, str]:
    """A code to show the person and a secret only the asking laptop knows."""
    code, secret = _token(8), secrets.token_urlsafe(24)
    with closing(_db()) as con, con:
        con.execute("DELETE FROM pairs WHERE created < ?", (time.time() - PAIR_HOURS * 3600,))
        if con.execute("SELECT COUNT(*) FROM pairs").fetchone()[0] >= 500:
            raise ValueError("Too many laptops are waiting to connect. Try again in a while.")
        con.execute("INSERT INTO pairs (code, secret, created) VALUES (?, ?, ?)", (code, _digest(secret), time.time()))
    return code, secret


def pair_waiting(code: str):
    with closing(_db()) as con:
        return con.execute("SELECT * FROM pairs WHERE code = ? AND created > ?", (code or "", time.time() - PAIR_HOURS * 3600)).fetchone()


# Connect is pressed right after the laptop asks; an older request is refused, so a link someone sends you
# (a request they started) has stopped working long before you might open it.
APPROVE_MINUTES = 15


def approve_pair(code: str, uid: int) -> bool:
    with closing(_db()) as con, con:
        return con.execute("UPDATE pairs SET uid = ? WHERE code = ? AND uid IS NULL AND created > ?",
                           (uid, code or "", time.time() - APPROVE_MINUTES * 60)).rowcount == 1


def claim_pair(code: str, secret: str) -> str | None:
    """The laptop's key once the person pressed Connect (given once; a new one replaces the laptop's old key).
    "" while still waiting; None for a wrong or expired code."""
    row = pair_waiting(code)
    if not row or not hmac.compare_digest(row["secret"], _digest(secret or "")):
        return None
    if not row["uid"]:
        return ""
    key = "jp_" + secrets.token_urlsafe(30)
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET device_key = ? WHERE id = ?", (_digest(key), row["uid"]))
        con.execute("DELETE FROM pairs WHERE code = ?", (code,))
    return key


def remove_device_key(uid: int) -> None:
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET device_key = '' WHERE id = ?", (uid,))


def remove_api_key(uid: int) -> None:
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET api_key = '' WHERE id = ?", (uid,))


def new_calendar_token(uid: int) -> str:
    """A secret link for calendar apps (they can't sign in). Only its hash is kept; a new one replaces the old."""
    token = secrets.token_urlsafe(24)
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET cal_token = ? WHERE id = ?", (_digest(token), uid))
    return token


def by_calendar_token(token: str):
    if not token:
        return None
    with closing(_db()) as con:
        return con.execute("SELECT * FROM users WHERE cal_token = ?", (_digest(token),)).fetchone()


def remove_calendar_token(uid: int) -> None:
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET cal_token = '' WHERE id = ?", (uid,))


def new_telegram_code(uid: int) -> str:
    code = secrets.token_urlsafe(9)
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET tg_code = ?, tg_code_at = ? WHERE id = ?", (code, time.time(), uid))
    return code


def link_telegram(code: str, chat: str):
    """/start <code> from Telegram: links that chat to the account the code belongs to (one use)."""
    if not code:
        return None
    with closing(_db()) as con, con:
        user = con.execute("SELECT * FROM users WHERE tg_code = ? AND tg_code_at > ?",
                           (code, time.time() - TG_CODE_MINUTES * 60)).fetchone()
        if user:
            con.execute("UPDATE users SET tg_chat = '' WHERE tg_chat = ?", (chat,))  # a chat belongs to one account
            con.execute("UPDATE users SET tg_chat = ?, tg_code = '' WHERE id = ?", (chat, user["id"]))
        return user


def set_telegram_chat(uid: int, chat: str) -> None:
    """Link a chat the person's own laptop already talks to (handed over with the laptop's bot)."""
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET tg_chat = '' WHERE tg_chat = ?", (chat,))  # a chat belongs to one account
        con.execute("UPDATE users SET tg_chat = ?, tg_code = '' WHERE id = ?", (chat, uid))


def is_owner(user) -> bool:
    """Whoever runs this server: an admin, or on a server without one, its first account."""
    if user["admin"]:
        return True
    with closing(_db()) as con:
        return not con.execute("SELECT 1 FROM users WHERE admin = 1").fetchone() and \
            con.execute("SELECT MIN(id) FROM users").fetchone()[0] == user["id"]


def by_telegram_chat(chat: str):
    if not chat:
        return None
    with closing(_db()) as con:
        return con.execute("SELECT * FROM users WHERE tg_chat = ?", (chat,)).fetchone()


def unlink_telegram(uid: int) -> None:
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET tg_chat = '', tg_code = '' WHERE id = ?", (uid,))


# --- WhatsApp (app/hosted/whatsapp.py): one number for the server; each person links their own -------------------

def new_whatsapp_code(uid: int) -> str:
    """A short code to send from WhatsApp ("link 4k7q2m"): easy to type if the prefilled message is lost."""
    code = "".join(secrets.choice(ALPHABET) for _ in range(6))
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET wa_code = ?, wa_code_at = ? WHERE id = ?", (code, time.time(), uid))
    return code


def link_whatsapp(code: str, number: str):
    """"link CODE" from a WhatsApp number: links it to the account the code belongs to (one use, 15 minutes)."""
    code = (code or "").strip().lower()
    if not code or not number:
        return None
    with closing(_db()) as con, con:
        user = con.execute("SELECT * FROM users WHERE wa_code = ? AND wa_code_at > ?",
                           (code, time.time() - TG_CODE_MINUTES * 60)).fetchone()
        if user:
            con.execute("UPDATE users SET wa_number = '' WHERE wa_number = ?", (number,))  # a number belongs to one account
            con.execute("UPDATE users SET wa_number = ?, wa_code = '', wa_last_in = ? WHERE id = ?",
                        (number, time.time(), user["id"]))
        return user


def by_whatsapp(number: str):
    if not number:
        return None
    with closing(_db()) as con:
        return con.execute("SELECT * FROM users WHERE wa_number = ?", (number,)).fetchone()


def whatsapp_heard(uid: int, at: float | None = None) -> None:
    """The person wrote to Elakku on WhatsApp: the 24-hour window is open again."""
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET wa_last_in = ? WHERE id = ?", (at or time.time(), uid))


def unlink_whatsapp(uid: int) -> None:
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET wa_number = '', wa_code = '', wa_last_in = 0 WHERE id = ?", (uid,))


def whatsapp_sent(month: str) -> int:
    with closing(_db()) as con:
        row = con.execute("SELECT sent FROM wa_usage WHERE month = ?", (month,)).fetchone()
        return row["sent"] if row else 0


def count_whatsapp(month: str, n: int = 1) -> None:
    with closing(_db()) as con, con:
        con.execute("INSERT INTO wa_usage (month, sent) VALUES (?, ?) ON CONFLICT(month) DO UPDATE SET sent = sent + ?",
                    (month, n, n))


def make_admin(email: str) -> bool:
    with closing(_db()) as con, con:
        return con.execute("UPDATE users SET admin = 1 WHERE email = ?", (email.strip().lower(),)).rowcount == 1


def delete_user(uid: int) -> None:
    """Payments stay (tax records need them) but lose the link to the person; usage and requests go."""
    with closing(_db()) as con, con:
        con.execute("UPDATE payments SET uid = 0 WHERE uid = ?", (uid,))
        con.execute("DELETE FROM usage WHERE uid = ?", (uid,))
        con.execute("DELETE FROM resets WHERE uid = ?", (uid,))
        con.execute("UPDATE requests SET uid = NULL, email = 'deleted account' WHERE uid = ?", (uid,))
        con.execute("UPDATE invites SET used_by = 0 WHERE used_by = ?", (uid,))  # stays used; no link to the person
        con.execute("DELETE FROM users WHERE id = ?", (uid,))


# --- consent --------------------------------------------------------------------------------------------

def record_consent(uid: int, version: str) -> None:
    with closing(_db()) as con, con:
        con.execute("UPDATE users SET consent = ?, consent_version = ? WHERE id = ?", (_now(), version, uid))


# --- plans, AI use and payments ---------------------------------------------------------------------------

def _month() -> str:
    return datetime.now().strftime("%Y-%m")


def ai_used(uid: int) -> int:
    with closing(_db()) as con:
        row = con.execute("SELECT ai FROM usage WHERE uid = ? AND month = ?", (uid, _month())).fetchone()
    return row["ai"] if row else 0


def count_ai(uid: int) -> None:
    with closing(_db()) as con, con:
        con.execute("INSERT INTO usage (uid, month, ai) VALUES (?, ?, 1) ON CONFLICT(uid, month) DO UPDATE SET ai = ai + 1",
                    (uid, _month()))


def is_pro(user) -> bool:
    return bool(user and user["pro_until"] and user["pro_until"] > _now())


def new_payment(uid: int, order_id: str, plan: str, amount: int, days: int) -> None:
    with closing(_db()) as con, con:
        con.execute("INSERT INTO payments (uid, order_id, plan, amount, days, created) VALUES (?, ?, ?, ?, ?, ?)",
                    (uid, order_id, plan, amount, days, _now()))


def payment(order_id: str = "", payment_id: str = ""):
    with closing(_db()) as con:
        if order_id:
            return con.execute("SELECT * FROM payments WHERE order_id = ?", (order_id,)).fetchone()
        return con.execute("SELECT * FROM payments WHERE payment_id = ? AND payment_id != ''", (payment_id,)).fetchone()


def payments(uid: int | None = None) -> list:
    with closing(_db()) as con:
        if uid is None:
            return con.execute("SELECT p.*, u.email FROM payments p LEFT JOIN users u ON u.id = p.uid "
                               "WHERE p.status != 'created' ORDER BY p.created DESC").fetchall()
        return con.execute("SELECT * FROM payments WHERE uid = ? AND status != 'created' ORDER BY created DESC", (uid,)).fetchall()


def mark_paid(order_id: str, payment_id: str) -> bool:
    """Record a successful payment once (the browser and Razorpay's webhook may both report it) and extend Pro."""
    from datetime import timedelta
    with closing(_db()) as con, con:
        p = con.execute("SELECT * FROM payments WHERE order_id = ?", (order_id,)).fetchone()
        if not p or p["status"] != "created":
            return False
        u = con.execute("SELECT pro_until FROM users WHERE id = ?", (p["uid"],)).fetchone()
        start = max(datetime.now(), datetime.fromisoformat(u["pro_until"])) if u and u["pro_until"] else datetime.now()
        until = (start + timedelta(days=p["days"])).isoformat(timespec="seconds")
        con.execute("UPDATE payments SET status = 'paid', payment_id = ?, paid_at = ? WHERE id = ?", (payment_id, _now(), p["id"]))
        con.execute("UPDATE users SET pro_until = ? WHERE id = ?", (until, p["uid"]))
        return True


def mark_refunded(payment_id: str, refund_id: str) -> bool:
    """A refund takes back the days that payment added (never below today)."""
    from datetime import timedelta
    with closing(_db()) as con, con:
        p = con.execute("SELECT * FROM payments WHERE payment_id = ? AND payment_id != ''", (payment_id,)).fetchone()
        if not p or p["status"] == "refunded":
            return False
        con.execute("UPDATE payments SET status = 'refunded', refund_id = ?, refunded_at = ? WHERE id = ?", (refund_id, _now(), p["id"]))
        u = con.execute("SELECT pro_until FROM users WHERE id = ?", (p["uid"],)).fetchone()
        if u and u["pro_until"]:
            until = max(datetime.now(), datetime.fromisoformat(u["pro_until"]) - timedelta(days=p["days"]))
            con.execute("UPDATE users SET pro_until = ? WHERE id = ?",
                        ("" if until <= datetime.now() else until.isoformat(timespec="seconds"), p["uid"]))
        return True


def grant_pro(uid: int, days: int) -> None:
    """Admin: give Pro for free (testers, friends, apologies)."""
    from datetime import timedelta
    with closing(_db()) as con, con:
        u = con.execute("SELECT pro_until FROM users WHERE id = ?", (uid,)).fetchone()
        start = max(datetime.now(), datetime.fromisoformat(u["pro_until"])) if u and u["pro_until"] else datetime.now()
        con.execute("UPDATE users SET pro_until = ? WHERE id = ?", ((start + timedelta(days=days)).isoformat(timespec="seconds"), uid))


# --- data requests and notices ----------------------------------------------------------------------------

def add_request(uid: int, email: str, kind: str, message: str) -> int:
    with closing(_db()) as con, con:
        return con.execute("INSERT INTO requests (uid, email, kind, message, created) VALUES (?, ?, ?, ?, ?)",
                           (uid, email, kind, message[:4000], _now())).lastrowid


def requests_for(uid: int | None = None) -> list:
    with closing(_db()) as con:
        if uid is None:
            return con.execute("SELECT * FROM requests ORDER BY status = 'resolved', created DESC").fetchall()
        return con.execute("SELECT * FROM requests WHERE uid = ? ORDER BY created DESC", (uid,)).fetchall()


def resolve_request(rid: int, reply: str) -> None:
    with closing(_db()) as con, con:
        con.execute("UPDATE requests SET status = 'resolved', reply = ?, resolved_at = ? WHERE id = ?", (reply[:4000], _now(), rid))


def add_notice(text: str) -> None:
    with closing(_db()) as con, con:
        con.execute("UPDATE notices SET active = 0")
        if text.strip():
            con.execute("INSERT INTO notices (text, created) VALUES (?, ?)", (text.strip()[:1000], _now()))


def notice() -> str:
    with closing(_db()) as con:
        row = con.execute("SELECT text FROM notices WHERE active = 1 ORDER BY id DESC LIMIT 1").fetchone()
    return row["text"] if row else ""
