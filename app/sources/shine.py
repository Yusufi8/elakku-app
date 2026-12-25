"""Shine.com public search pages (server-rendered; robots.txt allows /job-search/<query>)."""
import re
from datetime import date, timedelta
from html import unescape

from . import RawJob, html_to_text
from .fetch import Blocked, get

NAME = "Shine"
BASE = "https://www.shine.com/job-search/"
AGO = re.compile(r"^(today|yesterday|few hours ago|\d+ hours? ago|(\d+) (day|week|month)s? ago)$", re.I)


def relative_date(text: str, today: date | None = None) -> date | None:
    today = today or date.today()
    t = text.strip().lower()
    if t in ("today", "few hours ago") or "hour" in t:
        return today
    if t == "yesterday":
        return today - timedelta(days=1)
    m = re.match(r"(\d+) (day|week|month)s? ago", t)
    if not m:
        return None
    n = int(m.group(1))
    return today - timedelta(days=n * {"day": 1, "week": 7, "month": 30}[m.group(2)])


def parse_listing(page: str, today: date | None = None) -> list[RawJob]:
    jobs = []
    for card in re.split(r'<article class="result-card_card', page)[1:]:
        url = re.search(r'itemProp="url" content="([^"]+)"', card)
        title = re.search(r'aria-label="Share ([^"]+)"', card)
        company = re.search(r'class="result-card_company[^"]*"[^>]*>([^<]+)<', card)
        if not (url and title):
            continue
        metas = [unescape(m).strip() for m in re.findall(r'class="result-card_meta-text[^"]*"[^>]*>([^<]+)<', card)]
        posted = re.search(r'class="result-card_posted[^"]*"[^>]*>([^<]+)<', card)
        posted_text = unescape(posted.group(1)).strip() if posted and AGO.match(posted.group(1).strip()) else ""
        exp = next((m for m in metas if re.search(r"yrs?|years?", m, re.I)), "")
        salary = next((m for m in metas if re.search(r"lakh|lpa|not disclosed|₹|/yr", m, re.I)), "")
        loc = next((m for m in metas if m not in (exp, salary)), "")
        jobs.append(RawJob(
            title=unescape(title.group(1)).strip(), company=unescape(company.group(1)).strip() if company else "",
            url=url.group(1).split("?")[0], source=NAME, location=loc,
            posted_date=relative_date(posted_text, today) if posted_text else None,
            salary_text="" if salary.lower() == "not disclosed" else salary,
            extra={"experience": exp, "posted_text": posted_text, "aggregator": True},
        ))
    return jobs


def fetch(cfg: dict) -> list[RawJob]:
    found, seen = [], set()
    for q in cfg.get("queries", []):
        r = get(BASE + q)
        if not r:
            continue
        for j in parse_listing(r.text):
            if j.url not in seen:
                seen.add(j.url)
                found.append(j)
    return found


def fetch_detail(job: RawJob) -> None:
    """Fill the description from the job page."""
    try:
        r = get(job.url)
    except Blocked:
        return
    if not r:
        return
    text = html_to_text(r.text)
    start = text.find("Job Description")
    if start == -1:
        return
    end = min([i for i in (text.find("INDUSTRY", start), text.find("Read full description", start),
                           text.find("Similar Jobs", start)) if i != -1] or [len(text)])
    job.description = text[start:end].strip()
