"""Job quality: is this a real, current opening worth your time? Separate from the match score, which says how
well the job fits you. Built only from facts Elakku already has about the job: the link check, the posting date,
reposts, where it was found and how much of the posting was read."""
from dataclasses import dataclass, field
from datetime import date

SHORT_DESCRIPTION = 200
FRESH_DAYS = 2  # 41% of applications arrive within 48 hours of posting (St. Louis Fed, 80M applications)
DIRECT_SOURCES = ("odoo partner", "greenhouse", "lever", "ashby", "workable", "browser extension", "careers")


@dataclass
class Quality:
    level: str                       # High | Medium | Low
    points: int
    good: list[str] = field(default_factory=list)
    bad: list[str] = field(default_factory=list)


def job_quality(job, today: date | None = None) -> Quality:
    today = today or date.today()
    q = Quality("Medium", 0)

    def plus(n: int, why: str) -> None:
        q.points += n
        q.good.append(why)

    def minus(n: int, why: str) -> None:
        q.points -= n
        q.bad.append(why)

    state = job.verify_state or "unchecked"
    if state == "active":
        plus(2, "link checked: the posting is live")
    elif state == "expired":
        minus(4, "the posting looks closed")
    elif state == "unverifiable":
        q.bad.append("the link couldn't be checked automatically")

    if job.posted_date:
        age = (today - job.posted_date).days
        if age <= FRESH_DAYS:  # most people apply in a posting's first two to four days: be among them
            plus(2, f"posted {'today' if age <= 0 else f'{age} day' + ('s' if age != 1 else '') + ' ago'}: apply early")
        elif age <= 14:
            plus(1, f"posted {age} days ago")
        elif age > 30:
            minus(1, f"posted {age} days ago")
    elif getattr(job, "created_at", None) and (today - job.created_at.date()).days <= FRESH_DAYS:
        plus(1, "new: found in the last two days")  # no posting date: when Elakku first saw it is the next best
    if (job.repost_count or 0) >= 2:
        minus(1, f"reposted {job.repost_count} times (may be hard to fill, or always open)")

    source, notes = (job.source or "").lower(), (job.notes or "").lower()
    if "recruiter for a client" in notes:
        minus(1, "posted by a recruiter for a client")
    elif any(s in source for s in DIRECT_SOURCES):
        plus(1, "from the employer's own site")
    elif "(job board)" in notes:
        q.bad.append("found on a job board: confirm on the employer's site")

    if len((job.description or "").strip()) < SHORT_DESCRIPTION:
        minus(2, "only a short description was read")
    if (job.company or "").strip().lower() in ("", "unknown company"):
        minus(1, "company not named")

    q.level = "High" if q.points >= 2 else "Low" if q.points < 0 else "Medium"
    return q
