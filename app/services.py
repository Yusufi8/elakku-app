"""Job operations shared by the web pages and command-line tools."""
import json
import re
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from .config import log
from .db import Job, StatusChange, STATUSES
from .dedup import dedup_key, find_duplicate
from .extract import extract, parse_salary
from .fields import vocabulary
from .profile import load_profile
from .scoring import score_job
from .sources.fetch import allowed as robots_allowed, request as http_request

CLOSED_PATTERNS = re.compile(
    r"(no longer accepting applications|position (has been )?(filled|closed)|job (has )?expired|"
    r"this job is no longer available|posting (is )?(closed|not available)|job not found|"
    r"applications? (are )?closed|vacancy (has been )?filled)", re.I)
BLOCKED_HOSTS = ("linkedin.com", "naukri.com", "indeed.com", "glassdoor.", "foundit.in")


def apply_extraction(job: Job) -> None:
    """Fill empty fields from the description. Values typed in by the user are kept."""
    from .sources.odoo_partners import NAME as PARTNER_SITES, without_sample
    if getattr(job, "source", "") == PARTNER_SITES:  # saved before the sample job text was cut off when reading
        job.description = without_sample(job.description or "")
    ex = extract(job.description or "", job.title or "", job.location or "")
    if not job.experience_text and ex.experience_text:
        job.experience_text = ex.experience_text
        job.experience_min_years = ex.experience_min_years
    if not job.salary_text and ex.salary_text:
        job.salary_text = ex.salary_text
        job.salary_currency = ex.salary_currency
        job.salary_min_annual = ex.salary_min_annual
        job.salary_max_annual = ex.salary_max_annual
    elif job.salary_text and job.salary_max_annual is None:
        # Pay shown by the job board or alert email ("₹1.5 - 2 Lakh/Yr"): read it too, not only the description's.
        _, cur, low, high = parse_salary(job.salary_text)
        if high:
            job.salary_currency, job.salary_min_annual, job.salary_max_annual = cur, low, high
    if job.work_arrangement in (None, "", "unknown"):
        job.work_arrangement = ex.work_arrangement
    if job.sponsorship in (None, "", "unstated"):
        job.sponsorship = ex.sponsorship
    if job.relocation in (None, "", "unstated"):
        job.relocation = ex.relocation


def rescore_all_jobs(db: Session, profile: dict | None = None) -> int:
    """Re-read and re-score every saved job with the current rules. Returns how many."""
    profile = profile or load_profile()
    jobs = db.query(Job).all()
    for job in jobs:
        apply_extraction(job)
        rescore(job, profile)
    db.commit()
    return len(jobs)


def rescore(job: Job, profile: dict | None = None) -> None:
    profile = profile or load_profile()
    ex = extract(job.description or "", job.title or "", job.location or "", vocab=vocabulary(profile))
    result = score_job(job, ex, profile)
    job.score = result.total
    job.recommendation = result.recommendation
    data = result.to_dict()
    data["extracted"] = {"required_skills": ex.required_skills, "preferred_skills": ex.preferred_skills,
                         "odoo_versions": ex.odoo_versions, "other_erp": ex.other_erp}
    job.score_json = json.dumps(data, ensure_ascii=False)


def add_job(db: Session, job: Job) -> tuple[Job, bool]:
    """Insert a job unless it duplicates an existing one. Returns (job, created)."""
    from .profile import clean_text
    for name in ("title", "company", "location", "description"):  # control characters would break the DOCX files
        setattr(job, name, clean_text(getattr(job, name)))
    for name in ("job_url", "apply_url"):  # a feed's "javascript:" link would run on the page when clicked
        if not re.match(r"https?://", (getattr(job, name) or "").strip(), re.I):
            setattr(job, name, "")
    existing = find_duplicate(job, db.query(Job).all())
    if existing:
        log.info("Duplicate of job #%s: %s @ %s", existing.id, job.title, job.company)
        if note_repost(existing, job):
            db.commit()
        return existing, False
    apply_extraction(job)
    from .translate import detect
    job.lang = detect(f"{job.title}\n{job.description}")  # translated later by the morning run or the job page
    job.dedup_key = dedup_key(job.company, job.title, job.location)
    rescore(job)
    db.add(job)
    db.flush()
    db.add(StatusChange(job=job, from_status="", to_status=job.status or "Discovered", note=f"Added from {job.source}"))
    db.commit()
    log.info("Added job #%s: %s @ %s (%s/100)", job.id, job.title, job.company, job.score)
    return job, True


def note_repost(existing: Job, again) -> bool:
    """The same job showed up again with a posting date more than a week newer: count it as a repost."""
    latest = existing.reposted_on or existing.posted_date
    if not (again.posted_date and latest and again.posted_date > latest + timedelta(days=7)):
        return False
    existing.repost_count = (existing.repost_count or 0) + 1
    existing.reposted_on = again.posted_date
    log.info("Job #%s reposted (%s times)", existing.id, existing.repost_count)
    return True


def change_status(db: Session, job: Job, new_status: str, note: str = "") -> None:
    if new_status not in STATUSES:
        raise ValueError(f"Unknown status: {new_status}")
    if new_status == job.status:
        return
    db.add(StatusChange(job=job, from_status=job.status, to_status=new_status, note=note))
    job.status = new_status
    if new_status == "Applied" and not job.applied_date:
        job.applied_date = datetime.now().date()
    db.commit()


def verify_link(db: Session, job: Job) -> None:
    """One polite GET of the original posting. Sites that block automated reading
    are marked 'unverifiable', never 'active'."""
    url = job.job_url or job.apply_url
    job.last_verified = datetime.now()
    if not url:
        job.verify_state, job.verify_note = "unverifiable", "No job URL saved."
    elif any(h in url for h in BLOCKED_HOSTS):
        job.verify_state, job.verify_note = "unverifiable", "This site blocks automated checks; open the link yourself."
    elif not robots_allowed(url):
        job.verify_state, job.verify_note = "unverifiable", "The site's robots.txt asks automated tools not to read this page."
    else:
        try:
            r = http_request(url)
            if r.status_code in (404, 410):
                job.verify_state, job.verify_note = "expired", f"HTTP {r.status_code}"
            elif r.status_code in (401, 403, 429) or r.status_code >= 500:
                job.verify_state, job.verify_note = "unverifiable", f"HTTP {r.status_code}: site refused or failed."
            elif CLOSED_PATTERNS.search(r.text):
                job.verify_state, job.verify_note = "expired", "Page says the job is closed."
            elif len(re.sub(r"<[^>]+>", " ", r.text).split()) < 80:
                job.verify_state, job.verify_note = "unverifiable", "Page has almost no text (JavaScript-only or login wall)."
            else:
                job.verify_state, job.verify_note = "active", f"HTTP {r.status_code}, job text present."
        except (OSError, ValueError) as e:
            job.verify_state, job.verify_note = "unverifiable", f"Could not load: {type(e).__name__}"
    if job.verify_state == "active" and job.status == "Discovered":
        change_status(db, job, "Verified", "Link check passed")
    log.info("Verified job #%s: %s (%s)", job.id, job.verify_state, job.verify_note)
    db.commit()
