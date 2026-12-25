"""One screen per job to review and approve: the CV made for it, and exactly what Elakku will send and where. One
press of Approve approves the CV and applies:

- a company's own form: Elakku fills it in a background browser first (app/autoapply.py) and shows you a picture
  with the questions only you can answer; on Approve it fills it again with your answers and submits it.
- email: a short note with your CV attached, sent from your Gmail.
- LinkedIn, Indeed, Naukri and other job sites: their rules don't allow filling by a tool, so you get the link and
  the CV to upload there; Elakku records it when you say you applied.
"""
import json
import threading
from datetime import datetime, timedelta

from .channels import CHANNELS, detect
from .config import DATA_DIR, OUTPUT_DIR, log

PREVIEWS = OUTPUT_DIR / "form-previews"
# Online there's no browser, so forms are filled by Elakku on your laptop (app/worker.py): it asks this queue for
# work every minute while it's on. Each task: {"id", "job_id", "kind": "preview" | "submit", "answers", "notify",
# "status": "waiting" | "taken" | "done", "at"}.
TASKS = DATA_DIR / "worker_tasks.json"
SEEN = DATA_DIR / "worker_seen.txt"
_running: set[int] = set()
_lock = threading.Lock()


def method_for(job, chosen: str = "") -> str:
    """"form", "email" or "site" (you apply on the job site yourself)."""
    if chosen in ("form", "email", "site"):
        return chosen
    key = detect(job)["key"]
    if key == "email":
        return "email"
    if key in ("ats", "company_website"):
        return "form"
    return "site"


def _preview_path(job_id: int):
    return PREVIEWS / f"job-{job_id}.json"


def preview_for(job) -> dict | None:
    try:
        return json.loads(_preview_path(job.id).read_text())
    except (FileNotFoundError, ValueError):
        return None


def preview_running(job_id: int) -> bool:
    return job_id in _running


def start_preview(job_id: int, yours: dict | None = None, notify: bool = False) -> None:
    """Fill the job's form in the background (about 15 seconds); the review page refreshes until it's there.
    `notify`: send the picture to your Telegram chat when it's ready."""
    with _lock:
        if job_id in _running:
            return
        _running.add(job_id)

    def run():
        from . import autoapply
        from .db import Job, SessionLocal
        db = SessionLocal()
        try:
            job = db.get(Job, job_id)
            if job is None:  # deleted meanwhile (or another database, in the tests)
                return
            try:
                result = autoapply.preview(db, job, yours)
            except Exception as e:  # the page didn't open, timed out, or isn't a form
                log.warning("Form preview for job %s failed: %s", job_id, e)
                result = {"url": job.apply_url or job.job_url, "filled": [], "ask": [], "shot": "",
                          "blockers": [f"Elakku couldn't open the form ({type(e).__name__}). Try again, or send it by email."]}
            PREVIEWS.mkdir(parents=True, exist_ok=True)
            _preview_path(job_id).write_text(json.dumps(result, ensure_ascii=False, indent=1))
            if notify:
                from . import tgui
                tgui.preview_done(job_id)
        finally:
            db.close()
            with _lock:
                _running.discard(job_id)

    threading.Thread(target=run, daemon=True, name=f"form-preview-{job_id}").start()


def answers_from(form) -> dict:
    """Your answers typed on the review page: fields q_<n> (the question) and a_<n> (your answer)."""
    out = {}
    for key, question in form.items():
        if key.startswith("q_"):
            answer = str(form.get("a_" + key[2:], "")).strip()
            if answer:
                out[str(question)] = answer
    return out


def site_label(job) -> str:
    return CHANNELS.get(detect(job)["key"], {}).get("label", "the job site")


# --- the laptop's queue (online) ----------------------------------------------------------------------------------

def tasks() -> list[dict]:
    try:
        return json.loads(TASKS.read_text())
    except (FileNotFoundError, ValueError):
        return []


def _save_tasks(items: list[dict]) -> None:
    week_ago = (datetime.now() - timedelta(days=7)).isoformat()
    TASKS.write_text(json.dumps([t for t in items if t["status"] != "done" or t["at"] > week_ago], ensure_ascii=False))


def queue(job_id: int, kind: str, answers: dict | None = None, notify: bool = False) -> None:
    """Ask for this job's form to be filled (or submitted): by the laptop when it's on, else by the cloud browser when
    it's set up (app/cloudbrowser.py). A task already waiting for it is kept, not doubled."""
    from . import settings
    if kind == "submit" and settings.test_mode():  # test mode: filled again, never submitted
        kind = "preview"
    with _lock:
        items = tasks()
        task = next((t for t in items if t["job_id"] == job_id and t["status"] in ("waiting", "taken") and t["kind"] == kind), None)
        if task:
            task.update(answers=answers or task.get("answers") or {}, notify=notify or task.get("notify", False))
        else:
            task = {"id": max((t["id"] for t in items), default=0) + 1, "job_id": job_id, "kind": kind,
                    "answers": answers or {}, "notify": notify, "status": "waiting", "at": datetime.now().isoformat()}
            items.append(task)
        _save_tasks(items)
    if task["status"] == "waiting" and kind != "analyse":  # a second read needs the laptop's AI, not a browser
        from . import cloudbrowser
        cloudbrowser.dispatch(task["id"])


def queue_email(job_id: int, email: dict) -> dict:
    """Online with no mail helper: hand one email to the laptop, which sends it with its own Gmail connection
    (app/worker.py). Never doubled: the send ledger already counts it (app/mailer.py, status "queued")."""
    with _lock:
        items = tasks()
        task = {"id": max((t["id"] for t in items), default=0) + 1, "job_id": job_id, "kind": "email", "email": email,
                "answers": {}, "notify": True, "status": "waiting", "at": datetime.now().isoformat()}
        items.append(task)
        _save_tasks(items)
    return task


def queued(job_id: int, kind: str = "") -> dict | None:
    return next((t for t in tasks() if t["job_id"] == job_id and t["status"] in ("waiting", "taken")
                 and (not kind or t["kind"] == kind)), None)


def take() -> dict | None:
    """The laptop asks for work: the oldest waiting task, now marked taken. A task taken over 10 minutes ago and
    never finished is given out again only for a preview (a submit is never repeated)."""
    SEEN.write_text(datetime.now().isoformat())
    with _lock:
        items = tasks()
        stale = (datetime.now() - timedelta(minutes=10)).isoformat()
        for t in items:
            if t["status"] == "taken" and t["kind"] in ("preview", "analyse") and t["at"] < stale:
                t["status"] = "waiting"
        waiting = [t for t in items if t["status"] == "waiting"]
        task = (next((t for t in waiting if t["kind"] == "email"), None)  # emails first, then forms
                or next((t for t in waiting if t["kind"] != "analyse"), None) or next(iter(waiting), None))
        if task:
            task.update(status="taken", at=datetime.now().isoformat())
        if items != tasks():  # unchanged when there's nothing to do: an unchanged file needs no new saved copy online
            _save_tasks(items)
        return task


def finish(task_id: int) -> dict | None:
    with _lock:
        items = tasks()
        task = next((t for t in items if t["id"] == task_id), None)
        if task:
            task.update(status="done", at=datetime.now().isoformat())
            _save_tasks(items)
        return task


def laptop_seen() -> datetime | None:
    try:
        return datetime.fromisoformat(SEEN.read_text().strip())
    except (FileNotFoundError, ValueError):
        return None


def can_fill() -> str:
    """Who fills forms now: "here" (this laptop), "laptop" (yours, for the online Elakku), "cloud", or ""."""
    from . import autoapply, cloudbrowser
    if autoapply.available():
        return "here"
    if laptop_on():
        return "laptop"
    return "cloud" if cloudbrowser.configured() else ""


def laptop_on() -> bool:
    seen = laptop_seen()
    return bool(seen and datetime.now() - seen < timedelta(minutes=5))


def fill_form(job_id: int, answers: dict | None = None, notify: bool = False) -> str:
    """Fill the form: here when this Elakku has the browser (the laptop), otherwise through the laptop's queue.
    Returns a line saying which."""
    from . import autoapply
    if autoapply.available():
        start_preview(job_id, answers, notify)
        return "filling"
    queue(job_id, "preview", answers, notify)
    return "queued"


def is_filling(job_id: int) -> bool:
    return preview_running(job_id) or bool(queued(job_id, "preview"))


# --- one task, wherever it runs (the laptop: app/worker.py; the cloud browser: app/cloudbrowser.py) --------------

def take_task(task_id: int) -> dict | None:
    """This waiting task, now taken (so nothing else picks it up)."""
    with _lock:
        items = tasks()
        task = next((t for t in items if t["id"] == task_id and t["status"] == "waiting"), None)
        if task:
            task.update(status="taken", at=datetime.now().isoformat())
            _save_tasks(items)
        return task


def task_payload(db, task: dict) -> dict | None:
    """What the browser needs for a taken task: the page, your details, answers, and the CV. None when the task
    can't run (the job is gone, or its form was already submitted: never twice); the task is then closed."""
    import base64
    from . import autoapply
    from .db import Job
    from .extension_api import fill
    from .packages import output_path
    job = db.get(Job, task["job_id"])
    url = (job.apply_url or job.job_url) if job else ""
    if not job:
        finish(task["id"])
        return None
    if task["kind"] == "email":  # an email for the laptop to send (app/mailer.py: laptop_send)
        return _email_payload(task)
    if task["kind"] == "analyse":  # a second read (app/analysis.py): the posting is all the laptop needs
        return {"task": {**task, "title": job.title, "company": job.company},
                "job": {"title": job.title, "company": job.company, "location": job.location or "",
                        "description": job.description or ""}}
    if task["kind"] == "submit":
        try:
            autoapply.claim(job.id, url)  # taken now: never handed out again
        except ValueError:
            finish(task["id"])
            return None
    cv = None
    v = next((v for v in job.cv_versions if v.status == "Approved"), None) or (job.cv_versions[0] if job.cv_versions else None)
    files = json.loads(v.files_json or "{}") if v else {}
    for key in ("cv_2page_pdf", "cv_1page_pdf"):
        p = output_path(files[key]) if files.get(key) else None
        if p and p.is_file():
            from .cvpics import send_name
            from .profile import load_profile
            cv = {"name": send_name(load_profile().get("name") or "", job.title) or p.name,  # "Your Name - Job Title.pdf"
                  "data": base64.b64encode(p.read_bytes()).decode()}
            break
    saved = (preview_for(job) or {}).get("memory") or {}  # your saved answers matched to this form's questions
    answers = {**saved, **(task.get("answers") or {})}
    return {"task": {**task, "answers": answers, "url": url, "title": job.title, "company": job.company},
            "fill": fill(url=url, job_id=job.id, db=db), "cv": cv}


def _email_payload(task: dict) -> dict | None:
    import base64
    from pathlib import Path
    from . import mailer
    e = task.get("email") or {}
    files = []
    for f in e.get("files") or []:
        p = Path(f["path"])
        if not p.is_file():
            finish(task["id"])
            mailer.settle(task["job_id"], e.get("ledger_at"), status="failed")
            _tell("⚠️ Not sent", f"The CV for {e.get('to')} wasn't found any more. Approve it again to send it.")
            return None
        files.append({"name": f["name"], "data": base64.b64encode(p.read_bytes()).decode()})
    mailer.settle(task["job_id"], e.get("ledger_at"), status="sending")  # handed over: never handed out twice
    return {"task": {**task, "title": e.get("subject", "")},
            "email": {k: e.get(k, "") for k in ("to", "subject", "body", "from_name", "in_reply_to")} | {"files": files}}


def _tell(title: str, body: str) -> None:
    try:
        from . import telegram
        telegram.notify(title, body)
    except Exception as e:  # a message that can't go doesn't undo the send
        log.info("Telegram note not sent: %s", e)


def _email_result(db, task: dict, job, d: dict) -> dict:
    """The laptop's answer for an email it was handed: record it in the send ledger, mark the job, and say so."""
    from . import mailer
    from .tracking import cv_sent, follow_up_done, mark_applied
    e = task.get("email") or {}
    kind, to = e.get("ledger_kind") or "application", e.get("to") or ""
    status = "sent" if d.get("sent") else "uncertain" if d.get("uncertain") else "failed"
    if not mailer.settle(task["job_id"], e.get("ledger_at"), status=status, message_id=d.get("message_id") or ""):
        return {"ok": True}  # already recorded (the same answer twice)
    if status == "sent":
        if job and kind == "application":
            mark_applied(db, job, "email", cv_version=cv_sent(job, "cv_2page_pdf"), note=f"sent from Elakku to {to}")
        elif job and kind.startswith("follow_up"):
            follow_up_done(db, job, note=f"sent from Elakku to {to}")
        what = {"application": "Applied", "test": "🧪 Test email sent to you"}.get(kind, "Follow-up sent")
        _tell(f"✅ {what}", f"{e.get('subject', '')}\nto {to}, from your Gmail (sent by your laptop)."
              + ("\nThe job is marked Applied, with a follow-up in a week." if kind == "application" else ""))
        log.info("Email for job #%s (%s) sent by the laptop", task["job_id"], kind)
    elif status == "uncertain":
        _tell("❓ Maybe sent", f"{d.get('error', '')} Check your Gmail Sent folder for \"{e.get('subject', '')}\"; "
              "Elakku won't send it again by itself.")
    else:
        _tell("⚠️ Not sent", f"{e.get('subject', '')} to {to}: {d.get('error') or 'the laptop could not send it.'} "
              "You can send it again from the job.")
    return {"ok": True}


def task_result(db, task_id: int, d: dict) -> dict:
    """A task's result from whichever browser ran it: keep the preview (with your saved answers matched to its
    questions), or record what happened on Submit, and tell Telegram."""
    import base64
    from . import autoapply, proof, tgui
    from .answers import match
    from .db import Job
    task = finish(task_id)
    job = db.get(Job, task["job_id"]) if task else None
    if task and task["kind"] == "email":
        return _email_result(db, task, job, d)
    if not job:
        return {"ok": False}
    if task["kind"] == "analyse":
        from . import analysis
        if isinstance(d.get("analysis"), dict):
            analysis.save(job, d["analysis"])  # checked again against the posting here
            db.commit()
        else:
            log.info("Second read of job #%s not done on the laptop: %s", job.id, str(d.get("error") or "")[:200])
        return {"ok": True}
    picture = base64.b64decode(d.get("picture") or "") if d.get("picture") else b""
    if task["kind"] == "preview":
        memory, ask = {}, []
        for a in d.get("ask") or []:
            got = match(db, a["q"], job.company or "", a.get("options") or [])
            if got:
                memory[a["q"]] = got
            else:
                ask.append(a)
        result = {"url": d.get("url") or job.apply_url, "ask": ask, "memory": memory, "blockers": d.get("blockers") or [],
                  "emails": d.get("emails") or [],
                  "filled": (d.get("filled") or []) + [{"q": q, "a": a} for q, a in memory.items()],
                  "shot": autoapply.keep_picture(job.id, "preview", picture) if picture else ""}
        PREVIEWS.mkdir(parents=True, exist_ok=True)
        _preview_path(job.id).write_text(json.dumps(result, ensure_ascii=False, indent=1))
        if task.get("notify"):
            tgui.preview_done(job.id)
        return {"ok": True}
    url = job.apply_url or job.job_url
    if not d.get("submitted"):
        autoapply.mark(job.id, url, "stopped", d.get("reasons"))
        msg = "Not sent: " + "; ".join(d.get("reasons") or ["the form wasn't ready"]) + "."
    else:
        text, new = str(d.get("text") or ""), str(d.get("new") or "")
        autoapply.mark(job.id, url, "submitted" if proof.confirmed(new or text) else "uncertain")
        msg = autoapply.record(db, job, task.get("answers") or {}, text, picture, new or None)
    tgui.send([{"text": f"{job.title} at {job.company}: {msg}"}])
    return {"ok": True, "message": msg}
