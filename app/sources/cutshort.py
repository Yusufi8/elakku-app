"""Cutshort public job pages: structured data embedded in the page (robots.txt allows /jobs/...)."""
import html
import json
import re
from datetime import datetime

from . import RawJob, html_to_text
from .fetch import get

NAME = "Cutshort"
BASE = "https://cutshort.io/jobs/"


def _posted_dates(body: str, jobs: list[dict]) -> list:
    """Cards show 'Posted 30 Oct 2026' in the same order as the embedded data.
    A date is used only when its card text really contains that job's title and company."""
    marks = list(re.finditer(r"Posted (\d{1,2} [A-Z][a-z]{2} \d{4})", body))
    dates, prev = [], 0
    for j, m in zip(jobs, marks):
        seg = html.unescape(body[prev:m.start()])
        company = (j.get("companyDetails") or {}).get("name", "")
        good = j.get("headline", "") in seg and company[:15] in seg
        dates.append(datetime.strptime(m.group(1), "%d %b %Y").date() if good else None)
        prev = m.end()
    return dates + [None] * (len(jobs) - len(dates))


def parse_page(page: str) -> list[RawJob]:
    nd = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not nd:
        return []
    try:
        data = json.loads(nd.group(1))
        jobs = data["props"]["pageProps"]["dehydratedState"]["queries"][0]["state"]["data"]["data"]["pageData"]["jobs"]
    except (KeyError, IndexError, json.JSONDecodeError):
        return []
    out = []
    for j, posted in zip(jobs, _posted_dates(page[:nd.start()], jobs)):
        remote = j.get("remoteType") or ""
        locs = j.get("locationsText") or ", ".join(j.get("locations") or [])
        exp = j.get("expRange") or {}
        out.append(RawJob(
            title=j.get("headline", "").strip(), company=(j.get("companyDetails") or {}).get("name", "").strip(),
            url=j.get("publicUrl", ""), source=NAME,
            location=locs if locs and locs != "Remote only" else ("Remote" if remote == "remote_only" else ""),
            description=html_to_text(j.get("sanitizedComment", "")), posted_date=posted,
            work_arrangement="remote" if remote == "remote_only" else ("onsite" if remote == "remote_not_okay" else "unknown"),
            salary_text=j.get("salaryRangeText") or "",
            extra={"experience": f"{exp.get('min')}-{exp.get('max')} years" if exp else "", "aggregator": True,
                   "hiring_for_client": bool(j.get("hiringForClient"))},
        ))
    return out


def fetch(cfg: dict) -> list[RawJob]:
    found, seen = [], set()
    for q in cfg.get("queries", []):
        r = get(BASE + q)
        if r:
            for job in parse_page(r.text):
                if job.url and job.url not in seen:
                    seen.add(job.url)
                    found.append(job)
    return found
