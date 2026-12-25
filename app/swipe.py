"""The swipe deck: today's best jobs as cards, one decision each. Yes approves the job's CV (or makes it when there
is none yet), No sets the job aside with a reason Elakku learns from, Later brings it back tomorrow.

The deck is the apply list (tracking.apply_list): the same ranking, the same rules about closed and low-quality
postings. Nothing here sends or submits anything; approving a CV only means it is ready for you to apply with.
"""
import json
import re
from datetime import date, datetime, time, timedelta

from sqlalchemy.orm import Session

from .channels import detect
from .db import Feedback, Job, StatusChange
from .packages import generate_package, review
from .services import change_status
from .signals import job_flags
from .tracking import apply_list

NO_NOTE = "Said no on the swipe deck"
PER_COMPANY = 2  # cards from one company in a day's deck; the others come on later days
PENALTY = 25     # how far a job moves down for each thing you said No to before (the score itself never changes)
COMPANY_WORDS = re.compile(r"\b(private|pvt|limited|ltd|llp|llc|inc|gmbh|sas|technologies|technology|software|solutions|"
                           r"infotech|infoware|services|systems|india|global|consulting)\b\.?")
CONTRACT = re.compile(r"\b(contract|contractual|freelanc\w*|temporary|part[- ]time)\b", re.I)
YES_NOTE = "Approved on the swipe deck"


OPEN_STATUSES = ("Discovered", "Verified", "Shortlisted")
SNIPPET = 300  # characters: what a LinkedIn or Indeed alert email gives, not a job description


def needs_details(jobs: list[Job], limit: int = 30) -> list[Job]:
    """Jobs found only as an alert email's title and company: they can't be judged, scored or applied to until their
    page is opened (the extension's Save then brings the full text and apply link in). Newest first."""
    out = [j for j in jobs if j.status in OPEN_STATUSES and j.job_url and len((j.description or "").strip()) < SNIPPET
           and j.verify_state not in ("expired", "closed")]
    return sorted(out, key=lambda j: j.created_at or datetime.min, reverse=True)[:limit]


def coverage(score: dict) -> dict:
    """How many of the skills the job asks for (required and preferred) you have: what recruiters' tools look at."""
    ex = score.get("extracted") or {}
    asked = set(ex.get("required_skills") or []) | set(ex.get("preferred_skills") or [])
    covered = asked & set(score.get("matching_skills") or [])
    return {"asked": len(asked), "covered": len(covered)}


def _why(job: Job) -> dict:
    """The few reasons a person needs on the front of a card: skills they have, skills asked for that they don't,
    and the place and visa lines, all from the job's own score breakdown."""
    s = json.loads(job.score_json or "{}")
    crit = {c.get("name"): c for c in s.get("criteria", [])}
    first = lambda name: ((crit.get(name) or {}).get("reasons") or [""])[0]
    return {"have": [k for k in s.get("matching_skills", [])][:5],
            "missing": [k for k in s.get("missing_required", [])][:3], **coverage(s),
            "place": first("Location / work arrangement"), "visa": first("Sponsorship / relocation"),
            "experience": first("Experience eligibility"), "blockers": s.get("hard_blockers", [])[:2],
            "criteria": s.get("criteria", [])}


def company_key(name: str) -> str:
    """The company without its legal and generic words: "Captivea Software Private Limited" -> "captivea"."""
    return " ".join(re.sub(r"[^a-z0-9 ]", " ", COMPANY_WORDS.sub(" ", (name or "").lower())).split())


def _place(job: Job) -> str:
    return (job.location or "").split(",")[0].strip().lower()


def lessons(said_no: list[tuple[Job, str]]) -> dict:
    """What your No reasons say about the jobs you don't want, from the jobs you said No to and why."""
    out = {"companies": {}, "places": {}, "pay": None, "years": None, "contract": None}
    for job, reason in said_no:
        r = (reason or "").lower()
        if r == "company":
            out["companies"][company_key(job.company)] = job.company
        elif r == "location" and _place(job):
            out["places"][_place(job)] = job.location.split(",")[0].strip()
        elif r == "salary too low" and job.salary_max_annual:
            pay = (job.salary_max_annual, (job.salary_currency or "INR").upper())
            if not out["pay"] or (pay[1] == out["pay"][1] and pay[0] > out["pay"][0]):
                out["pay"] = pay
        elif r == "too senior" and job.experience_min_years:
            out["years"] = min(out["years"] or 99, job.experience_min_years)
        elif r == "contract/freelance":
            out["contract"] = job.title
    return out


def _learned(job: Job, L: dict) -> tuple[bool, int, list[str]]:
    """(hide it, how far down it moves, why) for one job, from your earlier No reasons."""
    if company_key(job.company) in L["companies"]:
        return True, 0, []
    down, why = 0, []
    if _place(job) and _place(job) in L["places"]:
        down += PENALTY
        why.append(f"you said No to a job in {L['places'][_place(job)]} for its location")
    if L["pay"] and job.salary_max_annual and (job.salary_currency or "INR").upper() == L["pay"][1] \
            and job.salary_max_annual <= L["pay"][0]:
        down += PENALTY
        why.append("its pay is no higher than a job you said was too low")
    if L["years"] and job.experience_min_years and job.experience_min_years >= L["years"]:
        down += PENALTY
        why.append(f"it asks for {job.experience_min_years:g}+ years, like a job you said was too senior")
    if L["contract"] and CONTRACT.search(f"{job.title}\n{(job.description or '')[:1500]}"):
        down += PENALTY
        why.append("it looks like contract or freelance work, which you said No to")
    return False, down, why


def deck(jobs: list[Job], profile: dict, size: int = 10, today: date | None = None,
         said_no: list[tuple[Job, str]] | None = None) -> list[dict]:
    """Today's cards, best first: jobs that still need your decision. Approved ones wait under Ready to send, jobs
    you put off with Later stay out until the day after, a company gets at most two cards a day, and what you said
    No to before (said_no: (job, reason) pairs) moves similar jobs down or, for a company, out."""
    today = today or date.today()
    L = lessons(said_no or [])
    from .chat import shown
    live = [j for j in shown(jobs) if not (j.snoozed_until and j.snoozed_until > today)]  # not companies you said to skip
    rows = []
    for row in apply_list(live, size=len(live) or 1, today=today):
        if row["step"][0] == "apply":
            continue
        hide, down, why = _learned(row["job"], L)
        if hide:
            continue
        strong, points = row["rank"]
        rows.append({**row, "rank": (strong and not down, points - down), "learned": why})
    rows.sort(key=lambda r: r["rank"], reverse=True)
    cards, per_company = [], {}
    for row in rows:
        j = row["job"]
        key = company_key(j.company) or j.company
        if len(cards) >= size or per_company.get(key, 0) >= PER_COMPANY:
            continue
        per_company[key] = per_company.get(key, 0) + 1
        ch = detect(j)
        cards.append({**row, "why": _why(j), "flags": job_flags(j, profile), "channel": ch["label"],
                      "apply": apply_target(j, ch), "ai": _ai(row["cv"], profile),
                      "readback": json.loads(row["cv"].package_json or "{}").get("readback") or [] if row["cv"] else []})
    return cards


def apply_target(job: Job, ch: dict | None = None) -> dict:
    """Where Apply now goes once the CV is approved: the employer's form or the job board's page (the extension
    fills it there), or, for a job applied to by email, the Ready to send page that writes and sends that email."""
    ch = ch or detect(job)
    if ch["key"] == "email" or not ch["url"]:
        return {"url": f"/approve#ready-{job.id}", "label": "Write the email" if ch["key"] == "email" else "Apply now", "new_tab": False}
    return {"url": ch["url"], "label": f"Apply now on {ch['label'].split(' (')[0]}", "new_tab": True}


def _ai(v, profile: dict) -> dict | None:
    """What the AI changed on this card's CV, each line with the profile fact it rests on (app/evidence.py)."""
    from .autotailor import summary
    from .evidence import check_cv
    s = summary(v) if v else None
    if not s or s.get("status") != "done" or s.get("undone"):
        return s
    rows = {r["text"]: r for r in check_cv(json.loads(v.doc_json), profile)["rows"]}
    for c in s["changes"]:
        r = rows.get(c["new"])
        c["source"] = r["source"] if r else ""
    return s


def act(db: Session, job: Job, action: str, reason: str = "", today: date | None = None) -> dict:
    """One swipe. Returns {"ok", "message"} and, when Yes can't approve, the page where it can be fixed."""
    today = today or date.today()
    v = job.cv_versions[0] if job.cv_versions else None
    if action == "yes":
        if not v or v.status != "Awaiting Review":
            return {"ok": False, "message": "There's no CV waiting for your OK on this job."}
        try:
            review(db, v, approve=True, note=YES_NOTE)
        except ValueError as e:
            db.rollback()
            return {"ok": False, "message": f"Not approved: {e}", "fix": f"/cv/{v.id}"}
        from . import mailer
        from .profile import load_profile
        sent = mailer.on_approval(db, job, load_profile())
        if sent.startswith("Sent"):
            return {"ok": True, "message": f"Approved and applied: {job.title} at {job.company}. {sent}"}
        return {"ok": True, "message": f"Approved: {job.title} at {job.company}. It waits under Ready to send." + (f" {sent}" if sent else "")}
    if action == "no":
        reason = reason.strip()[:200]
        if v and v.status == "Awaiting Review":
            review(db, v, approve=False, note=NO_NOTE)
        change_status(db, job, "Not Interested", reason or NO_NOTE)
        db.add(Feedback(job_id=job.id, kind="not_interested", detail=reason or NO_NOTE))
        db.commit()
        return {"ok": True, "message": f"Set aside: {job.title} at {job.company}."}
    if action == "later":
        job.snoozed_until = today + timedelta(days=1)
        db.commit()
        return {"ok": True, "message": f"Later: {job.title} comes back tomorrow."}
    return {"ok": False, "message": "Unknown choice."}


def make_cv(db: Session, job: Job) -> dict:
    """Yes on a card without a CV: make the tailored CV and letter now, so the card shows them to approve."""
    if job.status in ("Discovered", "Verified"):
        change_status(db, job, "Shortlisted", "Chosen on the swipe deck")
    v = generate_package(db, job)
    return {"ok": True, "message": f"CV made for {job.title}. Check it, then say Yes to approve it.", "cv": v.id}


def progress(db: Session, today: date | None = None) -> dict:
    """Today's decisions, counted from the record: approvals and set-asides made today, any way."""
    today = today or date.today()
    start = datetime.combine(today, time.min)
    yes = db.query(StatusChange).filter(StatusChange.to_status == "Approved", StatusChange.changed_at >= start).count()
    no = db.query(Feedback).filter(Feedback.kind == "not_interested", Feedback.created_at >= start).count()
    ready = db.query(Job).filter(Job.status == "Approved").count()
    return {"yes": yes, "no": no, "ready": ready}


STAGES = [  # (key, heading, where a job in it opens)
    ("decide", "To decide", "/jobs/{id}"),
    ("later", "Later", "/jobs/{id}"),
    ("cv", "CV to check and approve", "/jobs/{id}/approve"),
    ("apply", "Approved, to apply", "/jobs/{id}/approve"),
    ("applied", "Applied and after", "/jobs/{id}#track"),
    ("no", "Said no", "/jobs/{id}"),
]


def stage(job: Job, today: date | None = None) -> str:
    """Where a job stands, in the order of the flow: decide → CV → apply → applied (or later, or no)."""
    from .tracking import AFTER_APPLY
    today = today or date.today()
    if job.status in AFTER_APPLY:
        return "applied"
    if job.status in ("Not Interested", "Rejected", "Closed"):
        return "no"
    v = job.cv_versions[0] if job.cv_versions else None
    if v and v.status == "Approved":
        return "apply"
    if v and v.status == "Awaiting Review":
        return "cv"
    if job.snoozed_until and job.snoozed_until > today:
        return "later"
    return "decide"


def board(jobs: list[Job], today: date | None = None) -> list[dict]:
    """Every job you have, grouped by stage, best score first in each: today's cards and all the earlier ones."""
    groups = {key: [] for key, _, _ in STAGES}
    for j in jobs:
        groups[stage(j, today)].append(j)
    return [{"key": key, "title": title, "href": href,
             "jobs": sorted(groups[key], key=lambda j: (-(j.score or 0), -(j.id or 0)))} for key, title, href in STAGES]
