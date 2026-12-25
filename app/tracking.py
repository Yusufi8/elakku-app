"""Applying and following up: record how you applied, plan the follow-up, and show what to do today."""
import re
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy.orm import Session

from .channels import CHANNELS
from .db import Feedback, Job, STATUSES
from .services import change_status

AFTER_APPLY = STATUSES[STATUSES.index("Applied"):STATUSES.index("Offer Received") + 1]
POSITIVE = {"Recruiter Contacted", "Interview Scheduled", "Interview Completed", "Offer Received"}
DEFAULT_FOLLOW_UP_DAYS = 7
# Every status that means you chose to go for a job (the Saved stage of the board).
CHOSEN = ("Shortlisted", "CV Generated", "Awaiting Review", "Approved")
NO_REPLY_DAYS = 30  # applied this long ago with no reply: most likely closed


def mark_applied(db: Session, job: Job, channel: str, applied_on: date | None = None, follow_up_days: int | None = None,
                 cv_version: str = "", note: str = "") -> None:
    """You applied (outside Elakku): record the channel, date and CV version, and schedule a follow-up."""
    if channel not in CHANNELS:
        raise ValueError(f"Unknown channel: {channel}")
    applied_on = applied_on or date.today()
    job.apply_channel = channel
    job.applied_date = applied_on
    if cv_version:
        job.cv_version = cv_version
    days = DEFAULT_FOLLOW_UP_DAYS if follow_up_days is None else follow_up_days
    job.follow_up_date = applied_on + timedelta(days=days) if days > 0 else None
    label = CHANNELS[channel]["label"]
    if job.status not in AFTER_APPLY:
        change_status(db, job, "Applied", f"via {label}" + (f": {note}" if note else ""))
    db.add(Feedback(job_id=job.id, kind="applied", detail=f"{label}; CV {job.cv_version or 'not recorded'}"))
    db.commit()


PAGES = {"cv_1page_pdf": 1, "cv_2page_pdf": 2}


def cv_sent(job: Job, key: str = "") -> str:
    """The approved CV as mark_applied keeps it: "v3 1-page (Functional)" when Elakku knows which PDF went (`key`, as in
    files_json), else "v3 (Functional)". Insights reads the base CV and the pages from it."""
    from .base_cvs import BASE_CVS
    v = next((v for v in job.cv_versions if v.status == "Approved"), None)
    if not v:
        return ""
    label = BASE_CVS.get(v.base_key, {}).get("label", "")
    return f"v{v.version}" + (f" {PAGES[key]}-page" if key in PAGES else "") + (f" ({label})" if label else "")


def pages_of(cv_version: str) -> str:
    m = re.search(r"\b([12])-page\b", cv_version or "")
    return f"{m.group(1)}-page" if m else ""


MAX_FOLLOW_UPS = 2 # after two follow-ups with no answer, more rarely help (career-ops' cadence): no more reminders


def follow_up_done(db: Session, job: Job, next_in_days: int = 7, note: str = "") -> None:
    """You followed up today: log it and schedule the next reminder (0 = no more reminders; none after the
    MAX_FOLLOW_UPS-th)."""
    job.follow_ups = (job.follow_ups or 0) + 1
    last = job.follow_ups >= MAX_FOLLOW_UPS
    job.follow_up_date = date.today() + timedelta(days=next_in_days) if next_in_days > 0 and not last else None
    stamp = date.today().strftime("%d %b %Y")
    job.notes = ((job.notes + "\n" if job.notes else "") + f"[{stamp}] Followed up ({job.follow_ups} of {MAX_FOLLOW_UPS})"
                 + (f": {note}" if note else "") + (" No more reminders." if last else ""))
    db.commit()


def no_reply_days(job: Job, today: date | None = None) -> int:
    """Days since you applied with nothing heard back, once that passes NO_REPLY_DAYS; else 0."""
    today = today or date.today()
    if job.status != "Applied" or not job.applied_date:
        return 0
    if job.follow_up_date and job.follow_up_date > today:  # you're still chasing it
        return 0
    days = (today - job.applied_date).days
    return days if days >= NO_REPLY_DAYS else 0


def close_no_reply(db: Session, job: Job) -> None:
    days = no_reply_days(job)
    job.follow_up_date = None
    change_status(db, job, "Rejected", f"No reply after {days} days" if days else "No reply")
    db.add(Feedback(job_id=job.id, kind="no_reply", detail=f"{job.title} @ {job.company}"))
    db.commit()


def week_progress(jobs: list[Job], goal: int, today: date | None = None) -> dict:
    """Applications sent since Monday against your weekly goal."""
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    sent = sum(1 for j in jobs if j.applied_date and j.applied_date >= monday)
    saved = sum(1 for j in jobs if any(h.to_status in CHOSEN and h.changed_at.date() >= monday for h in j.history))
    return {"sent": sent, "goal": goal, "saved": saved, "pct": min(100, round(100 * sent / goal)) if goal else 0,
            "days_left": 6 - today.weekday()}


def today_queue(jobs: list[Job], today: date | None = None, bar: int = 60) -> dict[str, list[Job]]:
    """What needs you today, in the order you'd do it."""
    today = today or date.today()
    active = [j for j in jobs if j.status not in ("Rejected", "Not Interested")]

    def latest(j):
        return j.cv_versions[0] if j.cv_versions else None

    return {
        "follow_up": sorted((j for j in active if j.follow_up_date and j.follow_up_date <= today and j.status in AFTER_APPLY),
                            key=lambda j: j.follow_up_date),
        "ready_to_apply": [j for j in active if j.status == "Approved"],
        "review": [j for j in active if latest(j) and latest(j).status == "Awaiting Review"],
        "no_reply": sorted((j for j in active if no_reply_days(j, today)), key=lambda j: j.applied_date),
        "new_matches": sorted((j for j in active if j.status in ("Discovered", "Verified", "Shortlisted")
                               and not j.cv_versions and (j.score or 0) >= bar),
                              key=lambda j: j.score or 0, reverse=True)[:8],
    }


APPLY_RECOMMENDATIONS = ("Strong apply", "Apply")
NOT_YET_APPLIED = ("Discovered", "Verified", "Shortlisted", "CV Generated", "Awaiting Review", "Approved")


def apply_list(jobs: list[Job], size: int = 7, today: date | None = None) -> list[dict]:
    """This week's short list: the best live jobs you haven't applied to, each with its next step.
    Strong matches come first; within them, match score and job quality decide. Low-quality or closed postings,
    and jobs you've set aside, never appear."""
    from .quality import job_quality
    rows = []
    for j in jobs:
        if j.status not in NOT_YET_APPLIED or j.recommendation not in APPLY_RECOMMENDATIONS or j.verify_state == "expired":
            continue
        q = job_quality(j, today)
        if q.level == "Low":
            continue
        latest = j.cv_versions[0] if j.cv_versions else None
        if latest and latest.status == "Approved":
            step = ("apply", "Apply now")
        elif latest and latest.status == "Awaiting Review":
            step = ("review", "Review the CV")
        else:
            step = ("cv", "Make the CV")
        rank = (j.recommendation == "Strong apply", (j.score or 0) + 2 * q.points)
        rows.append({"job": j, "quality": q, "step": step, "cv": latest, "rank": rank})
    rows.sort(key=lambda r: r["rank"], reverse=True)
    return rows[:size]


INTERVIEW = {"Interview Scheduled", "Interview Completed", "Offer Received"}
OUTCOME_DAYS = 21  # applied this long ago with no reply counts as a "no" when suggesting a score bar
MIN_FOR_BAR = 15  # applications with an outcome before a bar is suggested; fewer is noise
MIN_EACH_SIDE = 5


def _reached(j: Job, statuses) -> bool:
    return j.status in statuses or any(h.to_status in statuses for h in j.history)


def age_when_applied(j: Job) -> str:
    """How long after posting you applied: early applications are read more (41% of all arrive within 48 hours)."""
    start = j.posted_date or (j.created_at.date() if j.created_at else None)
    if not (start and j.applied_date):
        return ""
    days = (j.applied_date - start).days
    return "Within 2 days" if days <= 2 else "3 to 7 days" if days <= 7 else "8 to 30 days" if days <= 30 else "Over 30 days"


def country_of(j: Job) -> str:
    from .eligibility import detect_country
    return detect_country(j.location or "") or ("Remote" if j.work_arrangement == "remote" else "")


def suggest_bar(applied: list[Job], current: int, today: date | None = None) -> dict:
    """The score bar your own results point to: the score under which replies clearly fell away. Needs enough
    applications with an outcome (a reply, a rejection or three weeks of silence); says how many more otherwise."""
    today = today or date.today()
    done = [j for j in applied if j.score is not None and (_reached(j, POSITIVE) or j.status == "Rejected" or
            (j.applied_date and (today - j.applied_date).days >= OUTCOME_DAYS))]
    if len(done) < MIN_FOR_BAR:
        return {"need": MIN_FOR_BAR - len(done), "have": len(done)}
    rate = lambda js: sum(_reached(j, POSITIVE) for j in js) / len(js)
    best = None
    for bar in range(40, 91, 5):
        above, below = [j for j in done if j.score >= bar], [j for j in done if j.score < bar]
        if len(above) < MIN_EACH_SIDE or len(below) < MIN_EACH_SIDE:
            continue
        gap = rate(above) - rate(below)
        if rate(below) <= rate(above) / 2 and (best is None or gap > best[1]):
            best = (bar, gap, round(100 * rate(above)), round(100 * rate(below)))
    if not best:
        return {"bar": None, "have": len(done)}  # lower scores did about as well: the score isn't what decides
    bar, _, up, down = best
    return {"bar": bar, "have": len(done), "above": up, "below": down, "change": bar != current}


def insights(jobs: list[Job], bar: int = 60) -> dict:
    """Applications and replies by channel, base CV, source, score, how early you applied and country: what is
    working, and the score bar your own results suggest."""
    applied = [j for j in jobs if j.applied_date or j.status in AFTER_APPLY]

    def group(key):
        rows = defaultdict(lambda: {"applied": 0, "positive": 0, "interview": 0, "rejected": 0, "waiting": 0})
        for j in applied:
            r = rows[key(j) or "not recorded"]
            r["applied"] += 1
            if j.status in POSITIVE:
                r["positive"] += 1
            elif j.status == "Rejected":
                r["rejected"] += 1
            else:
                r["waiting"] += 1
            r["interview"] += _reached(j, INTERVIEW)
        for r in rows.values():
            r["positive_rate"] = round(100 * r["positive"] / r["applied"]) if r["applied"] else 0
            r["interview_rate"] = round(100 * r["interview"] / r["applied"]) if r["applied"] else 0
        return dict(sorted(rows.items(), key=lambda kv: -kv[1]["applied"]))

    base_of = lambda j: (j.cv_version.split("(", 1)[1].rstrip(")") if "(" in (j.cv_version or "") else "")
    ages = group(age_when_applied)
    order = ["Within 2 days", "3 to 7 days", "8 to 30 days", "Over 30 days", "not recorded"]
    return {
        "total_jobs": len(jobs),
        "applied": len(applied),
        "by_status": {s: sum(j.status == s for j in jobs) for s in STATUSES if any(j.status == s for j in jobs)},
        "by_channel": group(lambda j: CHANNELS.get(j.apply_channel, {}).get("label", "")),
        "by_cv": group(base_of),
        "by_pages": dict(sorted(group(lambda j: pages_of(j.cv_version)).items())),  # 1-page, 2-page, not recorded
        "by_source": group(lambda j: j.source),
        "avg_score_applied": round(sum(j.score or 0 for j in applied) / len(applied)) if applied else None,
        "by_score": group(lambda j: "75 and up" if (j.score or 0) >= 75 else ("60 to 74" if (j.score or 0) >= 60 else "under 60")),
        "by_age": {k: ages[k] for k in order if k in ages},
        "by_country": group(country_of),
        "bar": suggest_bar(applied, bar),
        "funnel": funnel(jobs, applied),
    }


def funnel(jobs: list[Job], applied: list[Job]) -> dict:
    """How far applications got, each step as a share of the one before, plus typical days to a first reply."""
    reached = lambda statuses: [j for j in applied if any(h.to_status in statuses for h in j.history) or j.status in statuses]
    replied = reached(POSITIVE)
    interview = reached({"Interview Scheduled", "Interview Completed", "Offer Received"})
    offer = reached({"Offer Received"})
    chosen = [j for j in jobs if j in applied or j.status in CHOSEN or any(h.to_status in CHOSEN for h in j.history)]
    steps = [("Saved", len(chosen)),
             ("Applied", len(applied)), ("Got a reply", len(replied)), ("Interview", len(interview)), ("Offer", len(offer))]
    out, prev = [], None
    for name, n in steps:
        out.append({"step": name, "n": n, "rate": round(100 * n / prev) if prev else None})
        prev = n or None
    waits = []
    for j in replied:
        first = next((h.changed_at.date() for h in j.history if h.to_status in POSITIVE and j.applied_date
                      and h.changed_at.date() >= j.applied_date), None)
        if first:
            waits.append((first - j.applied_date).days)
    waits.sort()
    return {"steps": out, "days_to_reply": waits[len(waits) // 2] if waits else None}
