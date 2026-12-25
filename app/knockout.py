"""The knock-out check before you apply: what will stop this application, or is worth checking first. Read from the
job's score (its hard blockers and concerns, app/scoring.py) and its warnings (closed, possible scam, old:
app/signals.py), so it says the same as the job's page. The idea is career-ops' pre-scan (MIT): years, work permit
and sponsorship, language and pay, checked before a form is filled, not after.

Each item: {"level": "stop" | "check", "kind", "text"}. "stop": the employer will very likely turn the application
down (or the job is gone, or may be a scam), so it asks you once more before opening the form. "check": worth a look
first; it doesn't hold anything up.
"""
import json
import re

KINDS = [  # which part of the application a concern is about, for its icon and order
    ("visa", re.compile(r"visa|sponsor|work (rights|authori[sz]ation|permit)|working from india", re.I)),
    ("language", re.compile(r"\b(german|french|dutch|spanish|italian|portuguese|polish|arabic|japanese|chinese|"
                            r"korean|swedish|danish|norwegian|finnish|turkish|russian|language)\b", re.I)),
    ("years", re.compile(r"\byears?\b", re.I)),
    ("pay", re.compile(r"\b(pay|salary|minimum)\b", re.I)),
    ("place", re.compile(r"\b(move|relocat\w*|place)\b", re.I)),
    ("details", re.compile(r"provisional|full job description", re.I)),
]
ORDER = {k: i for i, (k, _) in enumerate(KINDS)}
DETAILS = "Only a snippet of this job is saved: open the posting and read it before applying."


def _kind(text: str) -> str:
    return next((k for k, rx in KINDS if rx.search(text)), "")


def check(job, profile: dict | None = None) -> list[dict]:
    """Stops first, then checks, each kind once at most per level."""
    from .signals import job_flags
    score = json.loads(job.score_json or "{}")
    out = [{"level": "stop", "kind": _kind(b) or "other", "text": b} for b in score.get("hard_blockers") or []]
    for f in job_flags(job, profile):
        if f["kind"] in ("closed", "scam"):
            out.append({"level": "stop", "kind": f["kind"], "text": f["text"]})
        elif f["kind"] == "old":
            out.append({"level": "check", "kind": "old", "text": f["text"]})
    for c in score.get("concerns") or []:
        kind = _kind(c)
        if kind == "details":
            out.append({"level": "check", "kind": "details", "text": DETAILS})
        elif kind:
            out.append({"level": "check", "kind": kind, "text": c})
    seen, unique = set(), []
    for item in out:
        if (item["level"], item["text"]) not in seen:
            seen.add((item["level"], item["text"]))
            unique.append(item)
    return sorted(unique, key=lambda i: (i["level"] != "stop", ORDER.get(i["kind"], 99)))


def stops(job, profile: dict | None = None) -> list[dict]:
    return [i for i in check(job, profile) if i["level"] == "stop"]
