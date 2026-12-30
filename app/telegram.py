"""Elakku in Telegram: ask what to do today, see new jobs, add a job by sending its link, and get
Elakku's alerts. The bot answers only the chat you linked; it never applies or messages anyone else.

On a laptop you make your own bot with @BotFather and paste its token under Connections; Elakku then
asks Telegram for new messages while it runs. Online, the server has one bot and the gateway passes each
linked person's messages to their own workspace (see app/hosted/gateway.py).
"""
import json
import os
import re
import secrets
import threading
import time
from datetime import date

import httpx

from .config import HOSTED, LINK_URL, log
from .connectors.secrets import delete_secret, get_secret, set_secret
from .notify import SETTINGS

API = "https://api.telegram.org/bot{token}/{method}"
FILE_API = "https://api.telegram.org/file/bot{token}/{path}"
SECRET_NAME = "telegram_bot_token"
HELP = ("Commands:\n/swipe: the next job, with buttons\n/review: the next CV waiting for your OK, with its PDF\n"
        "/today: what needs doing today\n/approve_all: approve every waiting CV\n"
        "/send_12: send job 12's approved application by email, from your Gmail\n"
        "/jobs: best new jobs\n/week: this week's progress\n"
        "Send a job link to save it. Elakku applies only when you tap Submit or Send.")


def load() -> dict:
    data = json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}
    return data.get("telegram", {})


def save(tg: dict) -> None:
    data = json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}
    data["telegram"] = tg
    SETTINGS.write_text(json.dumps(data, indent=2, default=str))


def token() -> str:
    """The laptop's own bot, or online, the server's bot (given to each workspace by the gateway)."""
    return os.environ.get("ELAKKU_TELEGRAM_TOKEN") if HOSTED else (get_secret(SECRET_NAME) or "")


def said(e: Exception) -> str:
    """A Telegram error in a few words for the log: Telegram's own words, or the error's kind with its text (a timeout
    has none: 30 Dec the log showed a bare "Telegram:"), never the bot's key (Telegram's addresses carry it)."""
    text = re.sub(r"bot\d+:[\w-]+", "bot…", str(e)).strip()
    if isinstance(e, ValueError) and text:
        return text
    return f"{type(e).__name__}: {text}" if text else type(e).__name__


def call(method: str, tok: str | None = None, wait: float = 20, **params) -> dict:
    """One Bot API request; `wait` is how long to wait for Telegram's answer."""
    tok = tok or token()
    r = httpx.post(API.format(token=tok, method=method), json=params, timeout=wait)
    data = r.json()
    if not data.get("ok"):
        raise ValueError(data.get("description", "Telegram refused the request"))
    return data["result"]


def download(file_id: str, limit: int) -> bytes:
    """A file sent to the bot (a CV): Telegram says where it is (getFile), then it's fetched from there. Reading stops
    after `limit` bytes, so a longer answer than that means the file is too big."""
    tok = token()
    path = call("getFile", tok, file_id=file_id)["file_path"]
    data = b""
    with httpx.stream("GET", FILE_API.format(token=tok, path=path), timeout=60) as r:
        if r.status_code != 200:  # not raise_for_status(): its message has the address, and the address has the token
            raise ValueError(f"Telegram couldn't send the file (HTTP {r.status_code})")
        for chunk in r.iter_bytes():
            data += chunk
            if len(data) > limit:
                break
    return data


def send(chat_id: str | int, text: str, tok: str | None = None) -> bool:
    try:
        call("sendMessage", tok, chat_id=chat_id, text=text[:4000], disable_web_page_preview=True)
        return True
    except (httpx.HTTPError, ValueError) as e:
        log.warning("Telegram message failed: %s", e)
        return False


def connect(bot_token: str) -> dict:
    """Check the token with Telegram, keep it in the keyring, and make a code to link your chat."""
    me = call("getMe", bot_token.strip())
    set_secret(SECRET_NAME, bot_token.strip())
    tg = {"bot": me["username"], "code": secrets.token_urlsafe(9), "chat_id": "", "offset": 0}
    save(tg)
    return tg


def disconnect() -> None:
    delete_secret(SECRET_NAME)
    save({})


def hand_over(url: str, key: str) -> str:
    """Give this laptop's bot to the online Elakku (app/hosted/gateway.py: /api/telegram/adopt) with your linked
    chat, so it answers you when the laptop is off. The token goes only to your own online Elakku, over HTTPS.
    Returns the bot's name, or "" when this laptop has no bot."""
    if HOSTED:  # the server's bot belongs to everyone on it; only a laptop's own bot is handed over
        return ""
    tok, tg = token(), load()
    if not tok:
        return ""
    r = httpx.post(url + "/api/telegram/adopt", json={"token": tok, "chat": str(tg.get("chat_id") or "")}, timeout=120,
                   headers={"Authorization": f"Bearer {key}", "X-Elakku-Extension": "1"})
    if r.status_code != 200:
        try:
            reason = r.json().get("detail") or r.text
        except ValueError:
            reason = r.text
        raise ValueError(str(reason)[:300])
    save({**load(), "online": url})
    return r.json().get("bot", "")


def notify(title: str, body: str) -> bool:
    """Send one of Elakku's alerts to the linked chat, if Telegram is set up."""
    other = False
    if not HOSTED:  # Discord too, when it's linked (app/discord_bot.py)
        try:
            from . import discord_bot
            other = discord_bot.linked() and discord_bot.notify(title, body)
        except Exception as e:
            log.info("Discord alert not sent: %s", e)
    chat = os.environ.get("ELAKKU_TELEGRAM_CHAT") if HOSTED else load().get("chat_id")
    if not chat or not token():
        return bool(other)
    return send(chat, f"{title}\n{body}".strip()) or bool(other)


# --- answering ------------------------------------------------------------------------------------------

def _url(path: str) -> str:
    """Links in the bot's replies: ELAKKU_PUBLIC_URL when set (your Tailscale or online address)."""
    return LINK_URL + path


def answer(text: str) -> str:
    """The reply to a message from the linked chat."""
    from . import settings
    from .db import Job, SessionLocal
    from .display import label
    from .tracking import today_queue, week_progress
    text = (text or "").strip()
    cmd = text.split()[0].split("@")[0].lower() if text else ""
    db = SessionLocal()
    try:
        jobs = db.query(Job).all()
        prefs = settings.load()
        if cmd in ("/start", "/help", ""):
            return HELP
        if cmd in ("/queue", "/approve_all", "/approveall") or re.fullmatch(r"/(approve|skip|send)_\d+", cmd):
            return queue_command(db, cmd)
        if cmd == "/today":
            q = today_queue(jobs, bar=prefs["apply_bar"])
            parts = []
            for key, name in (("follow_up", "Follow up"), ("review", "To approve"), ("ready_to_apply", "Ready to send"),
                              ("no_reply", "No reply for a month")):
                if q.get(key):
                    parts.append(f"{name}:\n" + "\n".join(f"• {j.title} at {j.company} {_url(f'/jobs/{j.id}')}" for j in q[key][:5]))
            if q["new_matches"]:
                parts.append(f"New matches ({len(q['new_matches'])}): send /jobs to see them.")
            w = week_progress(jobs, prefs["weekly_applications"])
            parts.append(f"This week: {w['sent']} of {w['goal']} applications.")
            return "\n\n".join(parts) if len(parts) > 1 else "Nothing due today. " + parts[-1]
        if cmd == "/jobs":
            new = sorted((j for j in jobs if j.status in ("Discovered", "Verified") and (j.score or 0) >= prefs["apply_bar"]),
                         key=lambda j: -(j.score or 0))[:5]
            if not new:
                return f"No new jobs scoring {prefs['apply_bar']}+ right now."
            return "\n\n".join(f"{j.score} · {j.title}\n{j.company}{' · ' + j.location if j.location else ''}\n{_url(f'/jobs/{j.id}')}" for j in new)
        if cmd == "/week":
            w = week_progress(jobs, prefs["weekly_applications"])
            return f"This week: {w['sent']} of {w['goal']} applications sent, {w['saved']} jobs saved, {w['days_left']} day(s) left."
        link = re.search(r"https?://\S+", text)
        if link:
            return add_link(db, link.group(0))
        return "I didn't get that.\n\n" + HELP
    finally:
        db.close()


def queue_command(db, cmd: str) -> str:
    """The morning queue in Telegram: /queue lists it, /approve_12 and /skip_12 act on one job, /approve_all on all."""
    from . import morning
    from .db import Job
    if cmd == "/queue":
        title, text = morning.message(morning.waiting(db))
        return f"{title.removeprefix('Elakku: ')}\n\n{text}" if text else "No CV is waiting for your OK."
    if cmd in ("/approve_all", "/approveall"):
        return "\n\n".join(morning.approve_all(db)) or "No CV is waiting for your OK."
    action, _, job_id = cmd.lstrip("/").partition("_")
    job = db.get(Job, int(job_id))
    if not job:
        return "That job isn't in Elakku any more."
    if action == "send":  # only to the address in the job's description, and only for an approved CV
        from . import mailer
        from .profile import load_profile
        try:
            return mailer.send_application(db, job, load_profile())  # refuses while the text has an [ADD: …] line
        except ValueError as e:
            return f"Not sent: {e} Finish it here: {_url(f'/jobs/{job.id}#apply')}"
    return morning.approve(db, job) if action == "approve" else morning.skip(db, job)


def add_link(db, url: str) -> str:
    from .capture import from_link
    from .db import Job
    from .services import add_job
    f = from_link(url)
    if not f.get("description"):
        return ("I couldn't read that page (the site doesn't allow it, or needs a login). Open it on your computer and use "
                "the Elakku extension or capture button. " + (f.get("note") or ""))
    job, created = add_job(db, Job(title=(f["title"] or "Untitled job")[:300], company=(f["company"] or "Unknown company")[:300],
                                   location=f.get("location", "")[:300], job_url=url, description=f["description"], source="Telegram"))
    return (f"{'Saved' if created else 'Already saved'}: {job.title} at {job.company}. Score {job.score} · {job.recommendation}\n"
            f"{_url(f'/jobs/{job.id}')}")


def handle_update(update: dict, tg: dict) -> dict:
    """One message from Telegram (laptop bot). Links the chat on /start <code>; ignores every other chat."""
    tap = update.get("callback_query") or {}
    msg = update.get("message") or tap.get("message") or {}
    chat = str((msg.get("chat") or {}).get("id", ""))
    text = (update.get("message") or {}).get("text") or ""
    if not chat:
        return tg
    if chat == tg.get("chat_id") and not text.startswith("/start "):
        from . import tgui
        tgui.handle(update)  # buttons, the CV, the form's picture and typed answers (app/tgui.py)
        return tg
    if text.startswith("/start ") and tg.get("code") and secrets.compare_digest(text.split(" ", 1)[1].strip(), tg["code"]):
        tg = {**tg, "chat_id": chat, "code": ""}
        save(tg)
        send(chat, "Linked. Elakku will answer you here and send its alerts.\n\n" + HELP)
    elif chat == tg.get("chat_id"):
        send(chat, answer(text))
    elif tg.get("code") and not tg.get("chat_id"):  # not linked yet: say how, without giving anything away
        send(chat, "This is a private Elakku bot, not linked to your chat yet. On your laptop, open Elakku → "
                   "Connections → Telegram and open the link shown there on this phone, or send /start followed by "
                   "the code at the end of that link.")
    else:
        send(chat, "This is a private Elakku bot.")
    return tg


# --- the laptop's message loop --------------------------------------------------------------------------

_started = False


def _only_copy(tok: str) -> bool:
    """Whether this is the only Elakku on this computer answering this bot. Two copies asking Telegram at once (a
    second server started for testing) take each other's messages; the first one keeps the bot."""
    import hashlib
    import tempfile
    from pathlib import Path
    path = Path(tempfile.gettempdir()) / f"elakku-telegram-{hashlib.sha256(tok.encode()).hexdigest()[:12]}.lock"
    global _lock
    f = open(path, "w")
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)  # held while this process runs
    except OSError:
        f.close()
        return False
    _lock = f
    return True


_lock = None


def start_polling() -> None:
    """Ask Telegram for new messages while Elakku runs (laptop only; one loop per process, one process per bot)."""
    global _started
    if _started or HOSTED or not token():
        return
    if not _only_copy(token()):
        log.info("Telegram: another Elakku on this computer answers this bot; this one only sends alerts")
        return
    _started = True

    feed = [None]

    def loop():
        last_check = 0.0
        while True:
            from . import worker
            if time.time() - last_check > 3600 and not worker.helper_only():  # once an hour: replies, follow-ups,
                last_check = time.time()  # Monday's summary (app/automations.py); online does it when this laptop helps
                try:
                    from . import automations
                    from .db import SessionLocal
                    s = SessionLocal()
                    try:
                        automations.run(s)
                    finally:
                        s.close()
                except Exception as e:
                    log.warning("Automations: %s", e)
            tok = token()
            if not tok or worker.helper_only():  # connected to the online Elakku: its bot answers, not this laptop's
                time.sleep(30 if not tok else 600)
                continue
            tg = load()
            try:
                from . import relay
                if feed[0] is None or feed[0].tok != tok or relay.configured() != feed[0].had_relay:
                    feed[0] = relay.Feed(tok)  # the always-on relay when it's set up, else Telegram itself
                    feed[0].offset = tg.get("offset", 0)
                f = feed[0]
                # Long polling: Telegram holds the request up to 50 s until a message arrives (or the relay's queue).
                updates = f.updates()
                for u in updates:
                    tg = handle_update(u, {**tg, "offset": f.offset if f.mode == "poll" else tg.get("offset", 0)})
                    save(tg)
                f.done(updates)
                if f.wait():
                    time.sleep(f.wait())
            except ValueError as e:
                if "webhook" in str(e).lower():  # the online Elakku answers this bot now: leave it to it
                    log.info("Telegram: the online Elakku answers this bot (webhook set); the laptop stays quiet")
                    time.sleep(600)
                else:
                    log.warning("Telegram: %s", said(e))
                    time.sleep(30)
            except httpx.HTTPError as e:
                log.warning("Telegram: %s", said(e))
                time.sleep(30)

    threading.Thread(target=loop, name="telegram", daemon=True).start()
