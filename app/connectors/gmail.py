"""Gmail connector: read job alerts and application emails, read-only, over IMAP with an app password.

What it reads: only emails from job platforms (LinkedIn, Indeed, Naukri, ...)
and emails about applications (confirmations, interviews, rejections), from
the last few days. It opens the mailbox read-only and fetches with BODY.PEEK,
so nothing is marked as read, moved, deleted or sent. It keeps the subject,
sender, date and a short snippet of each relevant email, never the whole email.

What it does with them:
- job alerts → new jobs (same filters, duplicate check and scoring as Job search);
- "your application was sent" → suggests marking that job Applied;
- interview invitations and rejections → suggests the status change.
Suggestions wait for you on the Today page; nothing changes on its own.
"""
import email
import hashlib
import imaplib
import json
import re
from datetime import datetime, timedelta
from email.header import decode_header, make_header
from email.policy import default as default_policy
from email.utils import parsedate_to_datetime

from ..config import DATA_DIR, log
from ..db import EmailEvent, Job, SessionLocal
from ..sources.alerts import BOILERPLATE, NOT_A_JOB, parse_alert, parse_links_with_titles
from .mailparse import (CHANNEL_OF, PLATFORMS, classify, html_to_text_with_links, is_ats_sender, match_job,
                        platform_of, snippet)
from .secrets import delete_secret, get_secret, set_secret

HOST = "imap.gmail.com"
SETTINGS = DATA_DIR / "connections.json"
SECRET_NAME = "gmail-app-password"
MAX_MESSAGES = 300
STATUS_FOR = {"applied": "Applied", "rejected": "Rejected", "interview": "Interview Scheduled"}


class GmailError(Exception):
    """A connection problem explained in plain words."""


# --- settings -----------------------------------------------------------------

def load_settings() -> dict:
    data = json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}
    return data.get("gmail", {})


def save_settings(gmail: dict) -> None:
    data = json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}
    data["gmail"] = gmail
    SETTINGS.write_text(json.dumps(data, indent=2, default=str))


def is_connected() -> bool:
    s = load_settings()
    return bool(s.get("email")) and get_secret(SECRET_NAME) is not None


# --- IMAP ---------------------------------------------------------------------

def _open(address: str, app_password: str):
    try:
        imap = imaplib.IMAP4_SSL(HOST, 993, timeout=30)
    except OSError as e:
        raise GmailError(f"Couldn't reach Gmail ({type(e).__name__}). Check your internet connection.")
    try:
        imap.login(address, app_password.replace(" ", ""))
    except imaplib.IMAP4.error:
        raise GmailError("Gmail refused the login. Use an app password (16 letters), not your normal Gmail password, "
                         "and check the email address. App passwords need 2-Step Verification on your Google account.")
    for box in ('"[Gmail]/All Mail"', "INBOX"):
        typ, _ = imap.select(box, readonly=True)  # read-only: nothing gets marked as read or changed
        if typ == "OK":
            return imap
    imap.logout()
    raise GmailError("Couldn't open your mailbox.")


def test_connection(address: str, app_password: str) -> None:
    _open(address, app_password).logout()


def connect(address: str, app_password: str) -> None:
    """Check the login, then store the address (settings file) and password (keyring)."""
    address = address.strip()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", address, re.I):
        raise GmailError("That doesn't look like an email address.")
    test_connection(address, app_password)
    set_secret(SECRET_NAME, app_password.replace(" ", ""))
    s = load_settings()
    s.update(email=address, connected_at=datetime.now().isoformat(timespec="seconds"),
             lookback_days=s.get("lookback_days", 14), platforms=s.get("platforms", list(PLATFORMS)))
    save_settings(s)
    log.info("Gmail connected for %s", address)


def disconnect() -> None:
    delete_secret(SECRET_NAME)
    s = load_settings()
    save_settings({k: v for k, v in s.items() if k in ("lookback_days", "platforms")})
    log.info("Gmail disconnected")


def build_queries(platforms: list[str], days: int) -> list[str]:
    """Gmail search queries (X-GM-RAW). Platform mail, plus application mail from any sender."""
    domains = [d for p in platforms for d in PLATFORMS.get(p, [])]
    from_part = " OR ".join(domains)
    return [
        f"from:({from_part}) newer_than:{days}d",
        f"newer_than:{days}d subject:(application OR applying OR applied OR interview OR shortlisted OR unfortunately)",
    ]


def _decode(value) -> str:
    try:
        return str(make_header(decode_header(value or "")))
    except Exception:
        return value or ""


def _content(part) -> str:
    """A part's text even when its charset is unknown or wrong: one odd email must not stop the sync."""
    try:
        return part.get_content()
    except (LookupError, UnicodeError, KeyError, AssertionError):
        return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")


def _received(msg):
    """The email's date in this computer's local time (naive), so 22:00 -0800 isn't stored a day early."""
    try:
        d = parsedate_to_datetime(msg["Date"]) if msg["Date"] else None
    except (TypeError, ValueError):
        return None
    return d.astimezone().replace(tzinfo=None) if d and d.tzinfo else d


def _body_text(msg) -> str:
    html_part = msg.get_body(preferencelist=("html",))
    if html_part is not None:
        return html_to_text_with_links(_content(html_part))
    text_part = msg.get_body(preferencelist=("plain",))
    return _content(text_part) if text_part is not None else ""


def fetch_messages(imap, queries: list[str], seen_ids: set[str]) -> list[dict]:
    uids = []
    for q in queries:
        typ, data = imap.uid("SEARCH", "X-GM-RAW", '"' + q.replace('"', "") + '"')
        if typ == "OK" and data and data[0]:
            uids += data[0].split()
    uids = list(dict.fromkeys(uids))[-MAX_MESSAGES:]
    out = []
    for uid in uids:
        typ, data = imap.uid("FETCH", uid, "(X-GM-MSGID BODY.PEEK[])")  # PEEK: doesn't mark as read
        if typ != "OK" or not data or not isinstance(data[0], tuple):
            continue
        meta, raw = data[0]
        gm = re.search(rb"X-GM-MSGID (\d+)", meta)
        message_id = f"gm:{gm.group(1).decode()}" if gm else f"uid:{uid.decode()}"
        if message_id in seen_ids:
            continue
        try:
            msg = email.message_from_bytes(raw, policy=default_policy)
            out.append({"message_id": message_id, "sender": _decode(msg["From"]), "subject": _decode(msg["Subject"]),
                        "received_at": _received(msg), "text": _body_text(msg), "replies_to": _replies_to(msg)})
        except Exception as e:  # skip just this email; the rest of the sync goes on
            log.warning("Skipped an unreadable email (%s): %s", message_id, type(e).__name__)
    return out


def _replies_to(msg) -> list[str]:
    """The Message-IDs this email answers (its thread), e.g. the application Elakku sent."""
    return re.findall(r"<[^<>\s]+>", f"{msg['In-Reply-To'] or ''} {msg['References'] or ''}")


def parse_raw(raw: bytes) -> dict:
    """One email as received (e.g. forwarded to your Elakku address), in the shape fetch_messages returns."""
    msg = email.message_from_bytes(raw, policy=default_policy)
    received = _received(msg)
    mid = (msg["Message-ID"] or "").strip() or f"sha:{hashlib.sha256(raw).hexdigest()[:24]}"
    return {"message_id": f"fwd:{mid}"[:300], "sender": _decode(msg["From"]), "subject": _decode(msg["Subject"]),
            "received_at": received or datetime.now(), "text": _body_text(msg), "replies_to": _replies_to(msg)}


def receive_forwarded(raw: bytes, ingest=None) -> dict:
    """A job email forwarded to Elakku (online version): alerts become jobs, replies become suggestions,
    exactly as with Gmail. The same email arriving twice is ignored."""
    if ingest is None:
        from ..discovery import ingest_raws
        ingest = ingest_raws
    m = parse_raw(raw)
    db = SessionLocal()
    try:
        if db.query(EmailEvent).filter(EmailEvent.message_id == m["message_id"]).first():
            return {"emails": 0, "duplicate": True}
        return process_messages(db, [m], ingest)
    finally:
        db.close()


# --- sync -----------------------------------------------------------------------

def looks_like_job(raw) -> bool:
    """Final check on anything read from an alert: headers like '2 new ... vacancies' or
    'These jobs match your saved job alert' are not jobs, whichever reader picked them up."""
    if NOT_A_JOB.search(raw.title) or BOILERPLATE.search(raw.title):
        return False
    return not re.search(r"(match your saved|job alert|jobs? for you)", raw.company or "", re.I)


def process_messages(db, messages: list[dict], ingest) -> dict:
    """Turn fetched emails into jobs and suggestions. `ingest(raws)` adds jobs and returns how many were added."""
    jobs = db.query(Job).all()
    counts = {"emails": 0, "alerts": 0, "jobs_found": 0, "jobs_added": 0, "suggestions": 0}
    for m in messages:
        kind = classify(m["sender"], m["subject"], m["text"])
        platform = platform_of(m["sender"]) or ("Company job system" if is_ats_sender(m["sender"]) else "")
        ev = EmailEvent(message_id=m["message_id"], received_at=m["received_at"], sender=m["sender"][:300],
                        subject=m["subject"][:500], snippet=snippet(m["text"]), platform=platform, kind=kind)
        if kind == "alert":
            source = f"{platform} alert (Gmail)"
            raws = parse_links_with_titles(m["text"], source) or parse_alert(m["text"])
            raws = [r for r in raws if looks_like_job(r)]
            for r in raws:
                r.source = source
            ev.jobs_found = len(raws)
            ev.jobs_added = ingest(raws) if raws else 0
            ev.state = "info"
            counts["alerts"] += 1
            counts["jobs_found"] += ev.jobs_found
            counts["jobs_added"] += ev.jobs_added
        elif (replied := reply_job(db, m)) and kind not in STATUS_FOR:
            # An answer to an application Elakku sent by email that isn't a plain "received"/"rejected"/"interview"
            # mail: someone wrote back. Suggested as Recruiter Contacted, for you to accept.
            ev.job_id = replied.id
            ev.suggested_status = "Recruiter Contacted"
            ev.state = "info" if replied.status not in ("Applied",) else "pending"
            counts["suggestions"] += ev.state == "pending"
        elif kind in STATUS_FOR:
            job = reply_job(db, m) or match_job(jobs, m["sender"], m["subject"], m["text"])
            ev.job_id = job.id if job else None
            ev.suggested_status = STATUS_FOR[kind]
            already = job is not None and (job.status == STATUS_FOR[kind] or (kind == "applied" and job.applied_date))
            ev.state = "info" if already else "pending"
            counts["suggestions"] += ev.state == "pending"
        else:
            ev.state = "info"
        db.add(ev)
        counts["emails"] += 1
    db.commit()
    return counts


def reply_job(db, m: dict):
    """The job whose emailed application this message answers: by its thread (the Message-ID Elakku sent), or else by
    coming from the address the application went to. None when it isn't a reply to one."""
    from .. import mailer
    sent = [e for e in mailer._log() if e.get("status", "sent") == "sent"]
    ids = set(m.get("replies_to") or [])
    hit = next((e for e in sent if e.get("message_id") and e["message_id"] in ids), None)
    if not hit:
        sender = (re.search(r"[\w.+-]+@[\w.-]+", m.get("sender") or "") or [""])[0].lower()
        hit = next((e for e in reversed(sent) if sender and e.get("to", "").lower() == sender), None)
    return db.get(Job, hit["job_id"]) if hit else None


def check_bounces(messages: list[dict]) -> list[str]:
    """Gmail's "Delivery Status Notification (Failure)" for an address an application went to: the address is marked
    bad (app/routes.py), the send is marked "bounced" so the job can be sent elsewhere, and you're told in Telegram.
    Returns the bounced addresses."""
    from .. import mailer, routes
    entries = mailer._log()
    sent_to = {e["to"].lower() for e in entries if e.get("to") and e.get("kind", "application") == "application"}
    out = []
    for m in messages:
        if not re.search(r"mailer-daemon|postmaster", m.get("sender") or "", re.I):
            continue
        body = (m.get("text") or "").lower()
        for address in sent_to:
            if address in body and address not in out:
                out.append(address)
    if not out:
        return []
    for e in entries:
        if (e.get("to") or "").lower() in out and e.get("status") == "sent":
            e["status"] = "bounced"
    mailer._write_log(entries)
    for address in out:
        routes.mark_bad(address)
    try:
        from .. import telegram
        telegram.notify("📭 An application email bounced", "Not delivered to " + ", ".join(out)
                        + ". Elakku won't use that address again; the job can be sent another way from its page.")
    except Exception:
        pass
    return out


def reply_queries(days: int) -> list[str]:
    """Searches for answers from the addresses applications were emailed to (they aren't job sites, so the other
    searches miss a plain "Thanks, can we talk?")."""
    from .. import mailer
    to = sorted({e["to"] for e in mailer._log() if e.get("status", "sent") == "sent" and e.get("to")})[-40:]
    return [f"from:({' OR '.join(to)}) newer_than:{days}d"] if to else []


def sync(ingest=None) -> dict:
    """Read new job-related emails. Returns counts; raises GmailError on connection problems."""
    s = load_settings()
    password = get_secret(SECRET_NAME)
    if not s.get("email") or not password:
        raise GmailError("Gmail isn't connected.")
    if ingest is None:
        from ..discovery import ingest_raws
        ingest = ingest_raws
    days = int(s.get("lookback_days", 14))
    if s.get("last_sync"):  # after the first sync, look back only a little past the last one
        since = datetime.fromisoformat(s["last_sync"])
        days = max(1, min(days, (datetime.now() - since).days + 2))
    db = SessionLocal()
    try:
        seen = {m for (m,) in db.query(EmailEvent.message_id).all()}
        imap = _open(s["email"], password)
        try:
            queries = build_queries(s.get("platforms", list(PLATFORMS)), days) + reply_queries(max(days, 30))
            messages = fetch_messages(imap, queries, seen)
            try:  # "Address not found" for an application Elakku emailed: that address is never used again
                check_bounces(fetch_messages(imap, [f"from:mailer-daemon newer_than:{max(days, 7)}d"], seen))
            except Exception as e:
                log.info("Bounce check skipped: %s", type(e).__name__)
        finally:
            try:
                imap.logout()
            except Exception:
                pass
        counts = process_messages(db, messages, ingest)
    finally:
        db.close()
    s["last_sync"] = datetime.now().isoformat(timespec="seconds")
    if counts["emails"]:  # keep the last sync that actually found something, so an empty re-check doesn't hide it
        s["last_result"] = counts
        s["last_result_at"] = s["last_sync"]
    save_settings(s)
    log.info("Gmail sync: %s", counts)
    return counts


# --- suggestions ------------------------------------------------------------------

def accept(db, event: EmailEvent) -> None:
    from ..services import change_status
    from ..tracking import mark_applied
    job = event.job
    if job is None:
        raise ValueError("This email isn't linked to a job. Add the job first, or dismiss it.")
    if event.kind == "applied":
        channel = CHANNEL_OF.get(event.platform) or ("ats" if event.platform == "Company job system" else "other")
        mark_applied(db, job, channel, (event.received_at or datetime.now()).date(),
                     note=f"from email: {event.subject[:80]}")
    else:
        change_status(db, job, event.suggested_status, f"from email: {event.subject[:80]}")
    if event.suggested_status == "Interview Scheduled":
        from ..notify import add_time, read_when
        when = read_when(f"{event.subject}\n{event.snippet or ''}", exact=True)  # else Telegram asks (app/automations.py)
        if when:
            job.interview_dates = add_time(job.interview_dates, when)
    event.state = "accepted"
    db.commit()


def dismiss(db, event: EmailEvent) -> None:
    event.state = "dismissed"
    db.commit()


def link(db, event: EmailEvent, job_id: int) -> None:
    event.job = db.get(Job, job_id)
    db.commit()


def pending(db) -> list[EmailEvent]:
    return db.query(EmailEvent).filter(EmailEvent.state == "pending").order_by(EmailEvent.received_at.desc()).all()


def recent(db, days: int = 14) -> list[EmailEvent]:
    since = datetime.now() - timedelta(days=days)
    return db.query(EmailEvent).filter(EmailEvent.seen_at >= since).order_by(EmailEvent.received_at.desc()).limit(50).all()
