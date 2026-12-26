"""Going live (docs/plan-2027-01-sprint13.md): while test mode is on, every approval goes to your own Gmail and forms
stop before Submit. This says where each waiting CV would go once it's off, for the notice on Today and /live in
Telegram. Only the owner turns test mode off: nothing here changes it."""
from sqlalchemy.orm import Session

from .db import Job

KINDS = ("email", "guess", "form", "yourself")
WORDS = {"email": "to the company's own address", "guess": "to a guessed address", "form": "through the company's form",
         "yourself": "on a job site, where you apply yourself"}


def where(job: Job) -> str:
    """Where this job's application would go: one of KINDS, from the addresses already looked up (no network)."""
    from . import tgui
    method, found = tgui.how_it_goes(job, look=False)
    if method == "form":
        return "form"
    if method == "email":
        to = tgui._email_to(job)
        if not to:
            return "yourself"  # you'd be asked for the address
        return "guess" if found and found.get("guess") and found.get("email") == to else "email"
    return "yourself"


def readiness(db: Session) -> dict:
    """The CVs waiting for your OK and the approved ones not sent yet, counted by where they'd go."""
    from . import morning
    jobs = morning.waiting(db) + [j for j in db.query(Job).filter(Job.status == "Approved").all()]
    jobs = list({j.id: j for j in jobs}.values())
    counts = dict.fromkeys(KINDS, 0)
    for job in jobs:
        try:
            counts[where(job)] += 1
        except Exception:  # one odd job mustn't hide the notice
            counts["yourself"] += 1
    return {"total": len(jobs), "counts": counts,
            "parts": [f"{counts[k]} {WORDS[k]}" for k in KINDS if counts[k]]}


def summary(r: dict) -> str:
    """'27 CVs are ready: 18 to the company's own address, 2 to a guessed address, 7 on a job site…'"""
    if not r["total"]:
        return "No CVs are waiting right now."
    return f"{r['total']} CV{'s are' if r['total'] != 1 else ' is'} ready: " + ", ".join(r["parts"]) + "."
