"""The morning queue: after the daily search, Elakku makes the CV and cover letter for the best new jobs by
itself, then sends one message to approve them (Telegram, phone alert, or the Today page).

Approving runs the same checks as approving by hand: every line of the CV and letter must be backed by your
profile, or the job stays in the queue with the reason. Skipping sets the job aside as "Not Interested", and the
reason is kept as feedback. Nothing is ever sent or submitted from here.
"""
import json
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from . import settings
from .config import LINK_URL, log
from .db import Feedback, Job
from .packages import generate_package, review
from .services import change_status
from .tracking import apply_list

SKIP_NOTE = "Skipped in the morning queue"
RECHECK_AFTER = 3  # days: a posting checked longer ago than this is read again before you're asked about it
RECHECK_LIMIT = 30  # postings per run, one polite read each
FRESH_LIMIT = 2  # CVs the afternoon check makes for strong new jobs


def recheck(db: Session, limit: int = RECHECK_LIMIT, now: datetime | None = None) -> list[Job]:
    """Before asking for your OK or making a CV: read again the postings of the jobs waiting for you (CV to approve,
    approved and not applied, next in line for a CV) that weren't checked in the last few days. Up to a fifth of
    postings are never filled, and a closed one wastes your approval. Returns the jobs found closed since.
    A site that fails to answer today doesn't undo an earlier "still open"."""
    from .services import verify_link
    now = now or datetime.now()
    prefs = settings.load()
    nxt = {j.id for j in to_prepare(db.query(Job).all(), 2 * max(1, prefs["auto_prepare"]), prefs["apply_bar"])}
    todo = [j for j in db.query(Job).filter(Job.status.in_(("Discovered", "Verified", "Shortlisted", "CV Generated",
                                                             "Awaiting Review", "Approved"))).all()
            if j.verify_state != "expired" and (j.last_verified is None or j.last_verified < now - timedelta(days=RECHECK_AFTER))
            and (j.id in nxt or (j.cv_versions and j.cv_versions[0].status in ("Awaiting Review", "Approved")))]
    todo.sort(key=lambda j: j.score or 0, reverse=True)
    closed = []
    for job in todo[:limit]:
        before, note = job.verify_state, job.verify_note
        try:
            verify_link(db, job)
        except Exception as e:  # one odd page must not stop the morning
            db.rollback()
            log.warning("Couldn't recheck job #%s: %s", job.id, e)
            continue
        if job.verify_state == "unverifiable" and before == "active":
            job.verify_state, job.verify_note = "active", f"{note} (today's check couldn't load it: {job.verify_note})"
            db.commit()
        elif job.verify_state == "expired":
            closed.append(job)
    return closed


def closed_note(jobs: list[Job]) -> str:
    """One line for the morning message about postings that closed since."""
    if not jobs:
        return ""
    names = ", ".join(f"{j.title} at {j.company}" for j in jobs[:3]) + (f" and {len(jobs) - 3} more" if len(jobs) > 3 else "")
    return f"Closed since: {names}. Taken off your list.\n"


def fresh(db: Session, since: datetime, limit: int = FRESH_LIMIT) -> list[Job]:
    """The afternoon check: make the CV now for the strongest jobs it found, so you can apply the day they're
    posted. Only clear matches (a strong apply, or 10 points above your bar), and only when the CV queue is on."""
    prefs = settings.load()
    if not prefs["auto_prepare"]:
        return []
    new = [j for j in to_prepare(db.query(Job).all(), 50, prefs["apply_bar"])
           if j.created_at and j.created_at >= since
           and (j.recommendation == "Strong apply" or (j.score or 0) >= prefs["apply_bar"] + 10)]
    made = []
    for job in new[:limit]:
        try:
            generate_package(db, job)
            made.append(job)
        except Exception:
            db.rollback()
            log.exception("Afternoon check: couldn't prepare job #%s", job.id)
    return made


def to_prepare(jobs: list[Job], limit: int, bar: int) -> list[Job]:
    """The best live jobs above your bar that have no CV yet, best first (the apply list's own ranking)."""
    from .chat import shown
    jobs = shown(jobs)  # no CV for a company you said to skip
    rows = apply_list(jobs, size=len(jobs) or 1)
    picks = [r["job"] for r in rows if r["step"][0] == "cv" and (r["job"].score or 0) >= bar]
    from .training import rank  # your own job-picking model, once it beats today's score (app/training.py)
    return rank(picks[:max(limit * 4, 20)])[:limit] if limit else []


def prepare(db: Session) -> list[Job]:
    """Make the CV and letter for today's best new jobs. One that fails is logged and left for later."""
    prefs = settings.load()
    if not prefs["auto_prepare"]:
        return []
    # No pile of unread CVs: while a week's worth (your weekly goal) waits for your OK, no new ones are made; below that,
    # only enough to reach it (the daily maximum still applies).
    room = max(0, prefs["weekly_applications"] - len(waiting(db)))
    made = []
    for job in to_prepare(db.query(Job).all(), min(prefs["auto_prepare"], room), prefs["apply_bar"]):
        try:
            generate_package(db, job)
            made.append(job)
        except Exception:
            db.rollback()
            log.exception("Morning queue: couldn't prepare job #%s", job.id)
    return made


def tailor(db: Session) -> list[dict]:
    """After the CVs are made: the AI tailors each waiting CV to its job (best job first, untailored ones only), so
    the swipe deck shows the tailored CV. Off when auto_tailor is 0 or no AI is set up."""
    from .ai import ai_status
    from .autotailor import DONE, tailor_waiting
    prefs = settings.load()
    if not prefs["auto_tailor"] or not ai_status()["available"]:
        return []
    todo = [j.cv_versions[0] for j in waiting(db)
            if DONE not in json.loads(j.cv_versions[0].package_json or "{}")][:max(1, prefs["deck_size"])]
    return tailor_waiting(db, todo)


def waiting(db: Session) -> list[Job]:
    """Jobs whose newest CV waits for your OK, best score first. Jobs that closed since, or that something now
    stops (a blocker found after the CV was made), aren't asked about: they stay on their own page."""
    jobs = [j for j in db.query(Job).all() if j.status not in ("Rejected", "Not Interested")
            and j.cv_versions and j.cv_versions[0].status == "Awaiting Review"
            and j.verify_state != "expired" and not (j.recommendation or "").startswith("Skip")]
    from .chat import shown
    return sorted(shown(jobs), key=lambda j: j.score or 0, reverse=True)


def approve(db: Session, job: Job) -> str:
    """Approve the job's newest CV. Returns a short line saying what happened."""
    v = job.cv_versions[0] if job.cv_versions else None
    if not v or v.status != "Awaiting Review":
        return f"{job.title} at {job.company}: nothing waiting to approve."
    try:
        review(db, v, approve=True, note="Approved in the morning queue")
    except ValueError as e:
        db.rollback()
        return f"{job.title} at {job.company}: not approved. {e} {LINK_URL}/cv/{v.id}"
    from . import mailer
    from .channels import detect
    from .profile import load_profile
    sent = mailer.on_approval(db, job, load_profile())
    if sent:
        return f"Approved: {job.title} at {job.company}. {sent}"
    if mailer.ready() and detect(job).get("email") and not mailer.sent_for(job.id):
        return (f"Approved: {job.title} at {job.company}. It applies by email: write its one personal line and press "
                f"Send on {LINK_URL}/jobs/{job.id}#apply")
    return f"Approved: {job.title} at {job.company}. Ready to send: {LINK_URL}/jobs/{job.id}#apply"


def approve_all(db: Session) -> list[str]:
    return [approve(db, job) for job in waiting(db)]


def skip(db: Session, job: Job) -> str:
    v = job.cv_versions[0] if job.cv_versions else None
    if v and v.status == "Awaiting Review":
        review(db, v, approve=False, note=SKIP_NOTE)
    change_status(db, job, "Not Interested", SKIP_NOTE)
    db.add(Feedback(job_id=job.id, kind="not_interested", detail=SKIP_NOTE))
    db.commit()
    return f"Skipped: {job.title} at {job.company}."


def message(jobs: list[Job], made: int = 0) -> tuple[str, str]:
    """Title and text of the morning message. In Telegram each /command is a tap."""
    if not jobs:
        return "", ""
    title = (f"Elakku: {made} new CV(s) ready to approve" if made else f"Elakku: {len(jobs)} CV(s) waiting for you")
    lines = []
    for j in jobs[:10]:
        lines.append(f"{j.score} · {j.title} at {j.company}{' · ' + j.location if j.location else ''}\n"
                     f"   /approve_{j.id}   /skip_{j.id}   {LINK_URL}/cv/{j.cv_versions[0].id}")
    more = f"\n…and {len(jobs) - 10} more on the Today page." if len(jobs) > 10 else ""
    after = ("🧪 Test mode is on: approving sends the CV to you, not the employer. Turn it off on Today or with /live."
             if settings.test_mode() else
             "A job that applies by email is sent as soon as you approve it (your setting); the rest wait for you "
             "under Ready to send." if settings.load().get("auto_email") else
             "Nothing is sent to employers: you still apply yourself.")
    return title, ("\n\n".join(lines) + more + f"\n\n/approve_all approves every one. {after}")
