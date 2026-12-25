"""How jobs read on screen: plain status words, five application stages, short salaries and the next step.

The tracker keeps its detailed statuses (other code and exports rely on them); this only changes the words
people see.
"""
import re
from datetime import date

# One word for each step, on every page and in Telegram: New → Saved → Making CV → To approve → Ready to send →
# Applied → Replied → Interview → Offer, or Not selected / Not for me.
LABELS = {
    "Discovered": "New", "Verified": "New", "Shortlisted": "Saved", "CV Generated": "Making CV",
    "Awaiting Review": "To approve", "Approved": "Ready to send", "Applied": "Applied",
    "Recruiter Contacted": "Replied", "Interview Scheduled": "Interview booked",
    "Interview Completed": "Interview done", "Offer Received": "Offer", "Rejected": "Not selected",
    "Not Interested": "Not for me",
}

# The applications board: everything you've chosen to pursue, in five stages.
STAGES = {
    "saved": ("Saved", ("Shortlisted", "CV Generated", "Awaiting Review", "Approved")),
    "applied": ("Applied", ("Applied", "Recruiter Contacted")),
    "interview": ("Interview", ("Interview Scheduled", "Interview Completed")),
    "offer": ("Offer", ("Offer Received",)),
    "closed": ("Closed", ("Rejected", "Not Interested")),
}
NEW = ("Discovered", "Verified")
CLOSED = STAGES["closed"][1]


def label(status: str) -> str:
    return LABELS.get(status, status)


# How well a job fits, in words: the score's verdict is advice, never a button.
VERDICTS = {"Strong apply": "Strong match", "Apply": "Good match", "Consider": "Possible match", "Skip": "Weak match",
            "Skip (blocked)": "Blocked"}


def verdict(rec: str) -> str:
    return VERDICTS.get(rec or "", rec or "")


CV_LABELS = {"Awaiting Review": "To approve", "Approved": "Approved", "Rejected": "Not used", "Superseded": "Replaced"}


def cv_label(status: str) -> str:
    """A CV version's state in the same words as the jobs'."""
    return CV_LABELS.get(status, status)


def tone(status: str) -> str:
    """Chip colour for a status."""
    if status in CLOSED:
        return "bad"
    if status in NEW:
        return ""
    return "ok" if status in ("Approved", *STAGES["applied"][1], *STAGES["interview"][1], *STAGES["offer"][1]) else "warn"


def stage(job) -> str | None:
    """Which board column a job sits in, or None when it isn't on the board (new jobs, or ones you passed on unseen)."""
    for key, (_, statuses) in STAGES.items():
        if job.status in statuses:
            if key == "closed" and job.status == "Not Interested" and not job.applied_date and not job.cv_versions:
                return None  # skipped from the job list: nothing to track
            return key
    return None


def board(jobs: list) -> dict:
    cols = {k: {"label": name, "jobs": []} for k, (name, _) in STAGES.items()}
    for j in jobs:
        key = stage(j)
        if key:
            cols[key]["jobs"].append(j)
    return cols


# --- salary ---------------------------------------------------------------------------------------------

SYMBOLS = {"INR": "₹", "EUR": "€", "USD": "$", "GBP": "£", "AED": "AED "}


def _short(n: float, symbol: str) -> str:
    if symbol == "₹" and n >= 100000:
        return f"{n / 100000:.1f}".rstrip("0").rstrip(".") + "L"
    if n >= 1000:
        return f"{n / 1000:.1f}".rstrip("0").rstrip(".") + "k"
    return f"{n:.0f}"


def salary(job) -> str:
    """'₹30k–70k / month' from what the posting says; empty when it says nothing."""
    text = (job.salary_text or "").strip()
    lo, hi = job.salary_min_annual, job.salary_max_annual
    if not (lo or hi):
        return re.sub(r"(\d),?(\d{3})\.00\b", r"\1\2", re.sub(r"\.00\b", "", text))
    cur = (job.salary_currency or "").upper()
    symbol = SYMBOLS.get(cur, "₹" if not cur or "₹" in text or "lakh" in text.lower() else cur + " ")
    monthly = bool(re.search(r"month|/\s*mo|\bpm\b|p\.m\.", text, re.I))
    lo, hi = [x / 12 if monthly and x else x for x in (lo, hi)]
    amount = symbol + "–".join(_short(x, symbol) for x in (lo, hi) if x) if lo != hi else symbol + _short(lo or hi, symbol)
    return f"{amount} / {'month' if monthly else 'yr'}"


def posted(d) -> str:
    if not d:
        return ""
    days = (date.today() - d).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 14:
        return f"{days} days ago"
    if days < 60:
        return f"{days // 7} weeks ago"
    return d.strftime("%d %b %Y")


def place(job) -> str:
    """'Pune · Hybrid', leaving out what the posting didn't say."""
    bits = [job.location] if job.location else []
    if job.work_arrangement and job.work_arrangement != "unknown":
        bits.append(job.work_arrangement.capitalize())
    return " · ".join(bits)


# --- the one thing to do next ---------------------------------------------------------------------------

def _blocker(job) -> str:
    """The first thing the score says rules this job out ("Needs French"), or ""."""
    import json
    try:
        return ((json.loads(getattr(job, "score_json", "") or "{}").get("hard_blockers")) or [""])[0]
    except ValueError:
        return ""


def next_action(job, version=None, approved=None, today: date | None = None, bar: int = 0, flags=()) -> dict:
    """The single next step for a job: text, a short why, and where it happens (a tab of the job page or a link)."""
    today = today or date.today()
    s = job.status
    if s in CLOSED:
        return {"text": label(s), "why": "This one is closed. Nothing to do.", "tab": "track", "do": ""}
    if s == "Offer Received":
        return {"text": "Decide on the offer", "why": "Note the offer and any deadline in Track.", "tab": "track",
                "do": "Add details"}
    if s == "Interview Scheduled":
        return {"text": "Prepare for the interview", "why": job.interview_dates or "Practise your answers.",
                "href": f"/jobs/{job.id}/prep", "do": "Open interview prep"}
    if job.applied_date or s in STAGES["applied"][1] or s == "Interview Completed":
        sent = f"You applied {posted(job.applied_date)}." if job.applied_date else "You've applied."
        from .tracking import no_reply_days
        if no_reply_days(job, today):
            return {"text": "No reply for a month", "why": f"{sent} Most companies that are interested reply sooner. "
                    "Close it to keep your board clear, or follow up once more.", "tab": "track", "do": "Close or follow up"}
        if job.follow_up_date and job.follow_up_date <= today:
            return {"text": "Follow up today", "why": sent, "tab": "track", "do": "Log your follow-up"}
        when = f" Follow up on {job.follow_up_date.strftime('%d %b')}." if job.follow_up_date else ""
        return {"text": "Wait for a reply", "why": sent + when, "tab": "track", "do": "See tracking"}
    if approved:
        return {"text": "Apply now", "why": "Your CV is approved. The apply steps are ready.", "tab": "apply",
                "do": "See how to apply"}
    blocker = _blocker(job)
    if blocker:
        return {"text": "Probably skip: " + blocker.rstrip("."), "blocked": True, "tab": "fit", "do": "See why",
                "why": "Approving still works if you know it's fine; otherwise skip it and Elakku learns.",
                "approve": f"/jobs/{job.id}/approve" if version else ""}
    if s in NEW and any(f["level"] == "bad" for f in flags):
        return {"text": "Read the warnings first", "why": flags[0]["text"].split(". ")[0] + ".", "tab": "fit",
                "do": "See warnings"}
    if s in NEW and bar and job.score is not None and job.score < bar and not version:
        return {"text": "Probably skip this one", "why": f"It scores {job.score}, below your apply bar of {bar}. "
                "Fewer, better-matched applications get more replies.", "tab": "fit", "do": "See why"}
    if version:
        return {"text": "Check and approve", "why": "The CV and what Elakku will send. Approve, and Elakku applies.",
                "href": f"/jobs/{job.id}/approve", "do": "Approve"}
    return {"text": "Create your CV for this job", "why": "Takes a few seconds, built only from your profile.", "tab": "cv",
            "do": "Create CV"}
