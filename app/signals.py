"""Warnings about a job before you spend time on it: possible scams, old or reposted listings, and
requirements you can't meet (notice period, degree, bond). Each warning says why, in plain words.

These are hints read from the posting, not verdicts: a flagged job may be fine, so nothing is hidden or
deleted automatically.
"""
import re
from datetime import date
from functools import lru_cache

# Things real employers don't ask for. One of these is enough to warn.
SCAM = [
    (r"\b(registration|training|security|processing|joining|onboarding|kit|refundable|interview)\s+(fee|fees|charges?|deposit|amount)\b",
     "asks you to pay a fee"),
    (r"\b(pay|deposit|transfer)\s+(rs\.?|inr|₹|\$)?\s?\d", "asks you to pay money"),
    (r"\b(aadhaa?r|pan card|bank (account|details)|otp)\b.{0,60}\b(send|share|submit|whatsapp)\b|"
     r"\b(send|share|submit)\b.{0,60}\b(aadhaa?r|pan card|bank (account|details)|otp)\b", "asks for ID or bank details up front"),
    (r"\b(no interview|without interview|direct joining|guaranteed (job|placement|selection))\b", "promises a job without an interview"),
    (r"\b(earn|income of|make)\s+(rs\.?|inr|₹)?\s?[\d,]+\s*(per|a|/)\s*(day|hour)\b.{0,80}\b(home|mobile|phone|part[- ]time)\b",
     "promises easy daily earnings from home"),
    (r"\b(telegram|whatsapp)\b.{0,40}\b(only|to apply|for (details|interview))\b", "wants contact only on WhatsApp or Telegram"),
]
# Personal mailboxes are normal for small Indian firms, so they only add weight to another sign.
FREE_MAIL = re.compile(r"[\w.+-]+@(gmail|yahoo|hotmail|outlook|rediffmail|ymail)\.(com|in)", re.I)
GHOST = re.compile(r"\b(talent (pool|community)|future (openings|opportunities)|always (hiring|looking)|"
                   r"evergreen|pipeline (role|requisition)|general application)\b", re.I)
BOND = re.compile(r"\b(service )?(bond|agreement)\b[^.\n]{0,60}\b(\d+(\.\d+)?)\s*(years?|yrs?|months?)\b|"
                  r"\b(\d+(\.\d+)?)\s*(years?|yrs?)\s+(service )?bond\b", re.I)
IMMEDIATE = re.compile(r"\bimmediate(ly)?\s+joiners?\b(\s+only)?|\bjoin\s+immediately\b|\bimmediate\s+joining\b", re.I)
# "notice period 0-30 days" -> the upper end, 30
NOTICE_DAYS = re.compile(r"\b(?:notice(?: period)?|join(?:ing)?(?: within)?)\b[^.\n]{0,40}?\b(?:\d{1,3}\s*(?:-|–|to)\s*)?"
                         r"(?P<n>\d{1,3})\s*(?P<unit>days?|weeks?|months?)\b", re.I)
DEGREES = {
    "B.E/B.Tech": r"\bb\.\s?e\b|\bb\.?\s?tech\b", "M.E/M.Tech": r"\bm\.\s?e\b|\bm\.?\s?tech\b",
    "MCA": r"\bmca\b", "BCA": r"\bbca\b", "B.Sc": r"\bb\.?\s?sc\b", "M.Sc": r"\bm\.?\s?sc\b", "MBA": r"\bmba\b",
    "B.Com": r"\bb\.?\s?com\b", "M.Com": r"\bm\.?\s?com\b", "CA": r"\bchartered accountant\b",
}
DEGREE_NAMES = {"B.E/B.Tech": r"bachelor of (engineering|technology)", "M.E/M.Tech": r"master of (engineering|technology)",
                "MCA": r"master of computer applications", "BCA": r"bachelor of computer applications",
                "B.Sc": r"bachelor of science", "M.Sc": r"master of science", "MBA": r"master of business",
                "B.Com": r"bachelor of commerce", "M.Com": r"master of commerce", "CA": r"chartered accountant"}
OLD_DAYS = 30


def notice_days(text: str) -> int | None:
    """'Immediate joiner' -> 0, '30 days' -> 30, '2 months' -> 60; None when it doesn't say."""
    t = (text or "").lower()
    if not t:
        return None
    if "immediate" in t:
        return 0
    m = re.search(r"(\d{1,3})\s*(day|week|month)", t)
    if not m:
        return None
    n = int(m.group(1))
    return n * {"day": 1, "week": 7, "month": 30}[m.group(2)]


def _degrees(text: str) -> set[str]:
    t = (text or "").lower()
    return {name for name, rx in DEGREES.items() if re.search(rx, t)} | \
           {name for name, rx in DEGREE_NAMES.items() if re.search(rx, t)}


@lru_cache(maxsize=4096)
def _scan(desc: str) -> dict:
    """What a posting's text says, read once per text: the regexes below are the slow part of a jobs page."""
    m, bond = NOTICE_DAYS.search(desc), BOND.search(desc)
    return {"scam": [why for rx, why in SCAM if re.search(rx, desc, re.I)], "free_mail": bool(FREE_MAIL.search(desc)),
            "ghost": bool(GHOST.search(desc)), "immediate": bool(IMMEDIATE.search(desc)),
            "notice": f"{m['n']} {m['unit']}" if m else "", "degrees": _degrees(desc),
            "any_degree": bool(re.search(r"\bany (graduate|degree)\b|\bor equivalent\b", desc, re.I)),
            "bond": bond.group(0).strip() if bond else ""}


def job_flags(job, profile: dict | None = None, today: date | None = None) -> list[dict]:
    """Warnings for one job: [{kind, level, text}], most serious first. level is 'bad' or 'warn'."""
    today = today or date.today()
    seen = _scan(job.description or "")
    flags = []

    # Possible scam
    reasons = seen["scam"]
    if reasons:
        free = " It also gives a personal email address." if seen["free_mail"] else ""
        flags.append({"kind": "scam", "level": "bad",
                      "text": f"Possible scam: the posting {' and '.join(dict.fromkeys(reasons))}. Real employers never charge "
                              f"you or ask for ID or bank details before an offer.{free}"})

    # Old, reposted or not a real opening
    if job.verify_state == "expired":
        flags.append({"kind": "closed", "level": "bad", "text": "The job link says it's closed or gone."})
    age = (today - job.posted_date).days if job.posted_date else None
    if age is not None and age > OLD_DAYS:
        flags.append({"kind": "old", "level": "warn",
                      "text": f"Posted {age} days ago. Old listings often aren't hiring any more; check the link first."})
    reposts = getattr(job, "repost_count", 0) or 0
    if reposts:
        flags.append({"kind": "repost", "level": "warn",
                      "text": f"Reposted {reposts} time{'s' if reposts > 1 else ''} since Elakku first saw it. A role that keeps coming back "
                              "may be hard to fill, or not really open. Worth asking someone there."})
    if seen["ghost"]:
        flags.append({"kind": "ghost", "level": "warn",
                      "text": "Reads like a general talent pool, not one open job. Replies from these are rare."})

    # Requirements you may not meet
    if profile:
        yours = notice_days((profile.get("application_facts") or {}).get("notice_period", ""))
        asked = 0 if seen["immediate"] else (notice_days(seen["notice"]) if seen["notice"] else None)
        if asked is not None and yours is not None and yours > asked:
            flags.append({"kind": "notice", "level": "bad",
                          "text": f"Wants people who can join {'immediately' if asked == 0 else f'within {asked} days'}; "
                                  f"your notice period is {yours} days."})
        # Only when the posting names specific degrees, not "any graduate".
        asked_deg = seen["degrees"]
        have_deg = _degrees(" ".join(e.get("degree", "") for e in profile.get("education", [])))
        if asked_deg and have_deg and not (asked_deg & have_deg) and not seen["any_degree"]:
            flags.append({"kind": "degree", "level": "warn",
                          "text": f"Asks for {', '.join(sorted(asked_deg))}; your degrees: {', '.join(sorted(have_deg))}. "
                                  "Some firms filter on this, others don't. Apply if the rest fits."})
    if seen["bond"]:
        flags.append({"kind": "bond", "level": "warn",
                      "text": f"Mentions a service bond ({seen['bond']}). Ask what leaving early would cost before you accept."})
    return flags


def risky(flags: list[dict]) -> bool:
    return any(f["level"] == "bad" for f in flags)


SHORT = {"scam": "Possible scam", "closed": "Link closed", "old": "Old posting", "repost": "Reposted",
         "ghost": "Talent pool", "notice": "Notice period", "degree": "Degree", "bond": "Bond"}


def chips(flags: list[dict]) -> list[dict]:
    """Short labels for job cards."""
    return [{"text": SHORT[f["kind"]], "level": f["level"]} for f in flags]
