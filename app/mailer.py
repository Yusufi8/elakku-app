"""Send email applications from your own Gmail: on the laptop through the Gmail connection you already have (its app
password also sends mail), and online through a small Google Apps Script you run in your own Google account
(Render's free plan blocks normal email sending, and this needs no Google Cloud project).

Elakku posts {secret, to, subject, body, attachments} to the script's web-app address; the script checks the
secret and sends the mail with GmailApp, so it leaves from your address and stays in your Sent folder. The
address and secret are stored with your other connection secrets, never in the database.

Every send is one you asked for on a job you approved: by pressing Send, or, when you turned on "send email
applications when I approve", by approving the job's CV. Elakku sends only to an address written in the job's
description (or one you typed), never twice for the same job, and at most DAILY_LIMIT a day.

Each send is written down before it goes out (the send ledger, sent_emails.json): "sending", then "sent". One that
failed before the mail was handed over is marked "failed" and can be sent again; one whose fate is unknown (the
connection dropped while sending) is marked "uncertain" and is never sent again by itself: check your Sent folder.
"""
import base64
import html
import json
import re
import secrets as _secrets
import smtplib
import socket
from datetime import date, datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

import httpx

from .config import DATA_DIR, HOSTED, log
from .connectors.secrets import delete_secret, get_secret, set_secret

URL_KEY, SECRET_KEY = "mail_helper_url", "mail_helper_secret"
LOG = DATA_DIR / "sent_emails.json"
DAILY_LIMIT = 10
SCRIPT_URL = re.compile(r"^https://script\.google\.com/macros/s/[\w-]+/exec$")
EMAIL = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

# Pasted by you at script.google.com. The secret is filled in when the Connections page shows it.
SCRIPT = """// Elakku mail helper: sends job applications from this Gmail account when Elakku asks with the secret.
const SECRET = '%(secret)s';
const MAX_PER_DAY = %(limit)d;

function doPost(e) {
  const req = JSON.parse(e.postData.contents);
  if (req.secret !== SECRET) return reply({ok: false, error: 'wrong secret'});
  if (req.ping) return reply({ok: true, from: Session.getEffectiveUser().getEmail()});
  const props = PropertiesService.getScriptProperties();
  const key = 'sent-' + Utilities.formatDate(new Date(), 'Asia/Kolkata', 'yyyy-MM-dd');
  const sent = Number(props.getProperty(key) || 0);
  if (sent >= MAX_PER_DAY) return reply({ok: false, error: 'daily limit reached'});
  const files = (req.attachments || []).map(function (a) {
    return Utilities.newBlob(Utilities.base64Decode(a.data), a.mimeType, a.name);
  });
  GmailApp.sendEmail(req.to, req.subject, req.body, {attachments: files, name: req.fromName || ''});
  props.setProperty(key, String(sent + 1));
  return reply({ok: true});
}

function reply(o) {
  return ContentService.createTextOutput(JSON.stringify(o)).setMimeType(ContentService.MimeType.JSON);
}
"""


def secret() -> str:
    """The secret the script checks, made once."""
    s = get_secret(SECRET_KEY)
    if not s:
        s = _secrets.token_urlsafe(24)
        set_secret(SECRET_KEY, s)
    return s


def script_text() -> str:
    return SCRIPT % {"secret": secret(), "limit": DAILY_LIMIT}


def url() -> str:
    return get_secret(URL_KEY) or ""


def _gmail_login() -> tuple[str, str] | None:
    """The connected Gmail address and app password, where mail can be sent with them: on a real computer (the laptop,
    or the online version run on it), not on Render, whose free plan blocks Gmail's mail port."""
    from .config import on_computer
    if not on_computer():
        return None
    from .connectors import gmail
    if not gmail.is_connected():
        return None
    return gmail.load_settings()["email"], get_secret(gmail.SECRET_NAME)


LAPTOP_DAYS = 3  # online, the laptop counts as the way to send while it asked for work in the last few days


def laptop_seen() -> datetime | None:
    """Online: when the laptop's Elakku last asked for work (app/worker.py), or None."""
    from .approve import laptop_seen as seen
    return seen()


def _laptop() -> bool:
    seen = laptop_seen()
    return bool(HOSTED and seen and (datetime.now() - seen).days < LAPTOP_DAYS)


def how() -> str:
    """"helper" (the Google Apps Script), "gmail" (the Gmail connection on this computer), "laptop" (online: handed to
    the laptop's Elakku, which sends with its own Gmail connection when it's on) or "" (not set up)."""
    return "helper" if url() else "gmail" if _gmail_login() else "laptop" if _laptop() else ""


def ready() -> bool:
    return bool(how())


class Uncertain(ValueError):
    """The mail may or may not have gone out."""


QUEUED = "queued"  # what _deliver returns when the email waits for the laptop


class Blob:
    """An attachment that came as bytes (the laptop sends what the online Elakku handed it)."""

    def __init__(self, name: str, data: bytes):
        self.name, self._data = name, data

    def read_bytes(self) -> bytes:
        return self._data


def laptop_send(email: dict) -> dict:
    """On the laptop: send one email the online Elakku handed over, with this laptop's Gmail connection.
    {"sent": True, "message_id"} or {"error", "uncertain"}."""
    if not _gmail_login():
        return {"error": "Gmail isn't connected in Elakku on your laptop (Connections → Gmail there). Nothing was sent."}
    files = [Blob(f["name"], base64.b64decode(f["data"])) for f in email.get("files") or []]
    try:
        mid = _send_gmail(email["to"], email["subject"], email["body"], files, email.get("from_name") or "",
                          email.get("in_reply_to") or "")
    except Uncertain as e:
        return {"error": str(e), "uncertain": True}
    except (ValueError, KeyError) as e:
        return {"error": str(e)}
    return {"sent": True, "message_id": mid}


def _send_gmail(to: str, subject: str, body: str, files: list, from_name: str, in_reply_to: str = "") -> str:
    """Send through Gmail's own mail server with the app password (`in_reply_to`: the email this one answers, so it
    stays in the same thread). Returns the Message-ID."""
    address, password = _gmail_login()
    msg = EmailMessage()
    msg["From"] = formataddr((from_name, address))
    msg["To"], msg["Subject"] = to, subject
    msg["Message-ID"] = make_msgid(domain=address.split("@")[-1])
    if in_reply_to:
        msg["In-Reply-To"] = msg["References"] = in_reply_to
    msg.set_content(body)
    for f in files:
        msg.add_attachment(f.read_bytes(), maintype="application", subtype="pdf", filename=f.name)
    try:
        server = smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60)
        server.login(address, password)
    except (OSError, smtplib.SMTPException):
        raise ValueError("Gmail didn't let Elakku send (check the internet connection and the Gmail connection under "
                         "Connections). Nothing was sent.")
    try:
        server.send_message(msg)
    except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused, smtplib.SMTPDataError) as e:
        raise ValueError(f"Gmail refused the email ({type(e).__name__}). Nothing was sent.")
    except (OSError, smtplib.SMTPException):
        raise Uncertain("The connection to Gmail dropped while sending, so it may or may not have gone out.")
    finally:
        try:
            server.quit()
        except (OSError, smtplib.SMTPException):
            pass
    return msg["Message-ID"]


def _send_helper(to: str, subject: str, body: str, files: list, from_name: str, in_reply_to: str = "") -> str:
    attachments = [{"name": f.name, "mimeType": "application/pdf", "data": base64.b64encode(f.read_bytes()).decode()}
                   for f in files]
    try:
        _post({"to": to, "subject": subject, "body": body, "attachments": attachments, "fromName": from_name}, timeout=90)
    except ValueError as e:
        if "Check the internet connection" in str(e):  # the request may have reached Google before it failed
            raise Uncertain("The mail helper didn't answer in time, so the email may or may not have gone out.")
        raise
    return ""


def _why_not_json(r: httpx.Response) -> str:
    """Google answered with a web page instead of the script's reply: say which setting to change, from the page."""
    text = r.text or ""
    error = re.search(r"(?:Exception|TypeError|ReferenceError|SyntaxError|Error):[^<\n]{0,160}", text)
    if r.url.host == "accounts.google.com" or "ServiceLogin" in text or r.status_code in (401, 403):
        return ("Google asked to sign in, so the script isn't open to Elakku. At script.google.com: Deploy → Manage "
                "deployments → the pencil → Execute as: Me, Who has access: Anyone → Deploy (the address stays the same).")
    if "Script function not found: doPost" in text:
        return ("The script Google runs has no doPost: paste the whole script from this page, press Save (the disk "
                "icon), then Deploy → New deployment, and paste the new …/exec address.")
    if r.status_code == 404:
        return ("Google has no web app at that address (archived, or copied from an old deployment). At "
                "script.google.com: Deploy → Manage deployments, copy the Web app URL, and paste it again.")
    if error:
        return (f"The script stopped with \"{html.unescape(error.group(0)).strip()}\". Paste the script from this page "
                "again, press Save, then Deploy → Manage deployments → the pencil → Version: New version → Deploy.")
    return (f"The mail helper answered with a web page (code {r.status_code}), not its reply. Check that it's deployed "
            "as a Web app with Execute as: Me and Who has access: Anyone, and that you pasted the …/exec address.")


def _post(payload: dict, timeout: float = 60) -> dict:
    try:
        r = httpx.post(url(), json={"secret": secret(), **payload}, timeout=timeout, follow_redirects=True)
    except httpx.HTTPError:
        raise ValueError("Couldn't reach your Google mail helper. Check the internet connection and try again.")
    try:
        data = r.json()
    except ValueError:
        raise ValueError(_why_not_json(r))
    if not data.get("ok"):
        raise ValueError({"wrong secret": "The mail helper has a different secret: paste the script from this page again.",
                          "daily limit reached": f"Today's limit of {DAILY_LIMIT} emails is reached. Try tomorrow."}
                         .get(data.get("error"), f"The mail helper said: {data.get('error') or 'unknown error'}"))
    return data


def connect(address: str) -> str:
    """Save the script's web-app address after checking it answers with the right secret. Returns the Gmail it sends from."""
    address = address.strip()
    if not SCRIPT_URL.match(address):
        raise ValueError("Paste the web-app address Google shows after Deploy: https://script.google.com/macros/s/…/exec")
    old = url()
    set_secret(URL_KEY, address)
    try:
        return _post({"ping": True}).get("from", "")
    except ValueError:
        if old:
            set_secret(URL_KEY, old)
        else:
            delete_secret(URL_KEY)
        raise


def disconnect() -> None:
    delete_secret(URL_KEY)


# --- sending applications ------------------------------------------------------------------------------

def _log() -> list[dict]:
    try:
        return json.loads(LOG.read_text()) if LOG.exists() else []
    except ValueError:
        return []


def _write_log(entries: list[dict]) -> None:
    LOG.write_text(json.dumps(entries, indent=2))


def sent_for(job_id: int, kind: str = "application") -> dict | None:
    """The send of this kind for this job that counts: sent, being sent, or of unknown fate (a failed one doesn't)."""
    return next((e for e in _log() if e.get("job_id") == job_id and e.get("kind", "application") == kind
                 and e.get("status", "sent") not in ("failed", "bounced")), None)


def _deliver(job_id: int, kind: str, to: str, subject: str, body: str, files: list, from_name: str,
             in_reply_to: str = "") -> str:
    """Send one email through the send ledger: written as "sending" before it goes, then "sent", "failed" or
    "uncertain". Returns the Message-ID (Gmail) or "" (helper); raises ValueError when it wasn't sent."""
    via = how()
    entry = {"job_id": job_id, "kind": kind, "to": to, "subject": subject, "at": datetime.now().isoformat(timespec="seconds"),
             "files": [f.name for f in files], "status": "queued" if via == "laptop" else "sending", "via": via,
             "message_id": ""}
    if via == "laptop":  # online with no mail helper: the laptop sends it when it's next on (app/worker.py)
        from . import approve
        _write_log(_log() + [entry])
        approve.queue_email(job_id, {"ledger_at": entry["at"], "ledger_kind": kind, "to": to, "subject": subject,
                                     "body": body, "from_name": from_name, "in_reply_to": in_reply_to,
                                     "files": [{"path": str(getattr(f, "path", f)), "name": f.name} for f in files]})
        return QUEUED
    _write_log(_log() + [entry])

    def settle(**changes):
        entries = _log()
        for e in entries:
            if e.get("job_id") == job_id and e.get("at") == entry["at"] and e.get("status") == "sending":
                e.update(changes)
        _write_log(entries)

    send = _send_helper if how() == "helper" else _send_gmail
    try:
        message_id = send(to, subject, body, files, from_name, in_reply_to)
    except Uncertain as e:
        settle(status="uncertain")
        raise ValueError(f"{e} Check your Gmail Sent folder. Elakku won't send it again by itself.")
    except Exception:
        settle(status="failed")
        raise
    settle(status="sent", message_id=message_id)
    return message_id


def settle(job_id: int, at: str, **changes) -> dict | None:
    """Record what happened to a send handed to the laptop (queued → sending → sent / failed / uncertain)."""
    entries, hit = _log(), None
    for e in entries:
        if e.get("job_id") == job_id and e.get("at") == at and e.get("status") in ("queued", "sending"):
            e.update(changes)
            hit = e
    _write_log(entries)
    return hit


def waiting_note(seen: datetime | None = None) -> str:
    """How soon an email handed to the laptop goes out, in words."""
    seen = seen or laptop_seen()
    if not seen:
        return "when your laptop's Elakku is next on"
    mins = int((datetime.now() - seen).total_seconds() // 60)
    if mins <= 2:
        return "within a minute or two, from your laptop"
    ago = f"{mins} minutes" if mins < 120 else f"{mins // 60} hours" if mins < 2880 else f"{mins // 1440} days"
    return f"as soon as your laptop's Elakku is on again (last on {ago} ago)"


def sent_today() -> int:
    today = date.today().isoformat()
    return sum(1 for e in _log() if e.get("at", "").startswith(today) and e.get("status", "sent") != "failed")


def draft(job, profile: dict) -> dict:
    """What would be sent for this job: to, subject, body, attachments, and the reasons it can't be sent yet."""
    from . import cvdoc
    from .channels import detect
    from .letters import application_email
    from .packages import output_path
    approved = next((v for v in job.cv_versions if v.status == "Approved"), None)
    d = {"to": (detect(job).get("email") or "").strip(), "subject": "", "body": "", "files": [], "blockers": []}
    if not approved:
        d["blockers"].append("Approve the CV first.")
        return d
    from types import SimpleNamespace
    cv = (cvdoc.letter_source(json.loads(approved.doc_json)) if approved.doc_json
          else SimpleNamespace(**json.loads(approved.package_json)["formats"]["2"]["tailored"]))
    email = application_email(profile, job, cv)
    d.update(subject=email["subject"], body=email["body"])
    files = json.loads(approved.files_json)
    from .cvpics import named_cv
    for key in ("cv_2page_pdf",):
        if files.get(key):  # attached as "Your Name - Job Title.pdf"
            d["files"].append(named_cv(output_path(files[key]), profile, job))
    if not d["files"]:
        d["blockers"].append("The approved CV has no PDF yet: open it and save once.")
    earlier = sent_for(job.id)
    if earlier and earlier.get("status") == "queued":
        d["blockers"].append(f"Already approved on {earlier['at'][:10]}: it goes out {waiting_note()}.")
    elif earlier and earlier.get("status") in ("sending", "uncertain"):
        d["blockers"].append(f"An earlier send on {earlier['at'][:10]} may not have gone out: check your Gmail Sent folder, "
                             "and mark the job Applied if it's there.")
    elif earlier:
        d["blockers"].append(f"Already sent on {earlier['at'][:10]}.")
    return d


def own_address(profile: dict) -> str:
    """Your own address: the connected Gmail, else the profile's."""
    login = _gmail_login()
    return (login[0] if login else "") or ((profile.get("contact") or {}).get("email") or "").strip()


def send_application(db, job, profile: dict, to: str = "", with_letter: bool = False, body: str = "") -> str:
    """Send the approved application for this job. `to` must be the address in the job's description, or one
    you typed yourself; `body` is the email text as you finished it (the generated text has an [ADD: …] line
    for you to fill). Raises ValueError with the reason it can't be sent."""
    from .tracking import cv_sent, mark_applied
    if not ready():
        raise ValueError("Set up email sending first: Connections → Email sending.")
    d = draft(job, profile)
    if d["blockers"]:
        raise ValueError(" ".join(d["blockers"]))
    to = (to or d["to"]).strip()
    body = (body or d["body"]).strip()
    if re.search(r"\[(ADD|CHECK):[^\]]*\]", body):
        raise ValueError("The email still has an [ADD: …] or [CHECK: …] line: write it in your own words first.")
    if not EMAIL.match(to):
        raise ValueError("There's no email address to send to. Type the employer's address.")
    if sent_today() >= DAILY_LIMIT:
        raise ValueError(f"Today's limit of {DAILY_LIMIT} emails is reached. Try tomorrow.")
    files = list(d["files"])
    if with_letter:
        from .packages import output_path
        approved = next(v for v in job.cv_versions if v.status == "Approved")
        letter = json.loads(approved.files_json).get("cover_pdf")
        if letter:
            from .cvpics import Named, send_name
            files.append(Named(output_path(letter), send_name(profile.get("name") or "", job.title, what="Cover letter")))
    from . import settings
    if settings.test_mode():  # to you, not the employer: the job stays as it was, and can be sent for real later
        me = own_address(profile)
        if not EMAIL.match(me):
            raise ValueError("Test mode needs your own email address in your profile (Contact).")
        got = _deliver(job.id, "test", me, f"[Test: would go to {to}] {d['subject']}", body, files, profile.get("name", ""))
        if got == QUEUED:
            return f"🧪 Test mode: it goes to you ({me}), not to {to}, {waiting_note()}. You'll get a message here when it's sent."
        log.info("Test application for job #%s sent to the owner", job.id)
        return f"🧪 Test mode: sent to you ({me}), not to {to}. Check your inbox; nothing reached the employer."
    # Written down before it goes, so a crash or a dropped connection can never lead to sending it twice.
    try:
        got = _deliver(job.id, "application", to, d["subject"], body, files, profile.get("name", ""))
    except ValueError as e:
        if "Sent folder" in str(e):
            raise ValueError(f"{e} If it's there, mark the job Applied.")
        raise
    if got == QUEUED:  # marked Applied when the laptop says it went
        log.info("Application for job #%s handed to the laptop", job.id)
        return f"📮 Approved. It goes to {to} {waiting_note()}, from your Gmail. You'll get a message here when it's sent."
    mark_applied(db, job, "email", cv_version=cv_sent(job, "cv_2page_pdf"), note=f"sent from Elakku to {to}")
    log.info("Application for job #%s sent by email", job.id)
    return f"Sent to {to}: {d['subject']}. The job is marked Applied, with a follow-up in a week."


def follow_up_draft(job, profile: dict) -> dict | None:
    """The follow-up to send for a job applied to by email from Elakku: {"to", "subject", "body", "blockers"}, as a
    reply in the application's thread. None when it wasn't applied to by email from here."""
    from .letters import follow_up_email
    from .tracking import MAX_FOLLOW_UPS
    first = sent_for(job.id)
    if not first or first.get("status", "sent") != "sent":
        return None
    email = follow_up_email(profile, job)
    body = email["body"].replace("[ADD: name, or Hiring Team]", "Hiring Team")
    blockers = []
    if (job.follow_ups or 0) >= MAX_FOLLOW_UPS:
        blockers.append(f"You've followed up {MAX_FOLLOW_UPS} times: more rarely helps.")
    if job.status not in ("Applied", "Recruiter Contacted"):
        blockers.append("They've answered already.")
    if not ready():
        blockers.append("Set up email sending first: Connections → Email sending.")
    subject = first["subject"] if first["subject"].lower().startswith("re:") else f"Re: {first['subject']}"
    return {"to": first["to"], "subject": subject, "body": body, "blockers": blockers}


def send_follow_up(db, job, profile: dict, body: str = "") -> str:
    """Send the follow-up you OK'd, in the same thread as the application, and log it (app/tracking.py)."""
    from .tracking import follow_up_done
    d = follow_up_draft(job, profile)
    if d is None:
        raise ValueError("This job wasn't applied to by email from Elakku: follow up the way you applied.")
    if d["blockers"]:
        raise ValueError(" ".join(d["blockers"]))
    body = (body or d["body"]).strip()
    if re.search(r"\[(ADD|CHECK):[^\]]*\]", body):
        raise ValueError("The email still has an [ADD: …] or [CHECK: …] line: write it in your own words first.")
    if sent_today() >= DAILY_LIMIT:
        raise ValueError(f"Today's limit of {DAILY_LIMIT} emails is reached. Try tomorrow.")
    got = _deliver(job.id, f"follow_up_{(job.follow_ups or 0) + 1}", d["to"], d["subject"], body, [],
                   profile.get("name", ""), in_reply_to=sent_for(job.id).get("message_id", ""))
    if got == QUEUED:  # logged as done when the laptop says it went
        return f"📮 The follow-up goes to {d['to']} {waiting_note()}. You'll get a message here when it's sent."
    follow_up_done(db, job, note=f"sent from Elakku to {d['to']}")
    return f"Follow-up sent to {d['to']}, in the same thread as your application."


def on_approval(db, job, profile: dict) -> str:
    """After a job's CV is approved: when you turned on "send email applications when I approve", send the
    application now if it goes by email, nothing may stop it (app/knockout.py) and nothing is missing. Returns what
    happened, or "" when there's nothing to say (not an email job, or the setting is off)."""
    from . import settings
    from .knockout import stops
    if not settings.load().get("auto_email"):
        return ""
    d = draft(job, profile)
    if not d["to"]:
        return ""  # applied to on a form, not by email
    if not ready():
        return "Not sent: set up email sending under Connections first."
    blocked = stops(job, profile)
    if blocked:
        return f"Not sent by itself: {blocked[0]['text']} Send it from Ready to send if you still want to."
    try:
        return send_application(db, job, profile)
    except ValueError as e:
        return f"Not sent: {e}"


def to_yourself(subject: str, body: str) -> bool:
    """A note to your own address (the approval digest): from your Gmail to your Gmail, outside the send ledger.
    Returns whether it went."""
    from .connectors import gmail
    me = gmail.load_settings().get("email") or ""
    if how() not in ("helper", "gmail") or not EMAIL.match(me):  # not worth a trip through the laptop
        return False
    try:
        (_send_helper if how() == "helper" else _send_gmail)(me, subject, body, [], "Elakku")
        return True
    except (ValueError, OSError) as e:
        log.warning("Approval email not sent: %s", e)
        return False


def approval_digest(db) -> tuple[str, str]:
    """Subject and text of the approval email: each job with a CV ready, how Elakku would apply, and the link to its
    review screen. The link only opens the screen (signed in); approving there is a button, so a mail scanner that
    opens links can't approve anything."""
    from . import morning
    from .approve import method_for, site_label
    from .config import LINK_URL
    jobs = morning.waiting(db)[:10]
    if not jobs:
        return "", ""
    how_ = {"form": "Elakku fills and submits their form", "email": "Elakku emails them your CV from your Gmail"}
    lines = [f"{len(jobs)} application{'s' if len(jobs) > 1 else ''} ready for your OK. Open one, check the CV and what "
             "Elakku will send, and tap Approve.", ""]
    for j in jobs:
        m = method_for(j)
        lines += [f"{j.score or '?'} · {j.title} · {j.company}",
                  f"   {how_.get(m) or 'You apply on ' + site_label(j) + ' with the CV'}",
                  f"   Approve: {LINK_URL}/jobs/{j.id}/approve", ""]
    return f"Elakku: {len(jobs)} application{'s' if len(jobs) > 1 else ''} to approve", "\n".join(lines)
