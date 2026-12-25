"""International remote boards with public feeds: Remotive (JSON API) and We Work Remotely (RSS).

Remotive asks API users to link back to the original posting and to call the API
at most a few times a day; Elakku keeps the original URL and runs twice a week.
"""
import re
import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import quote_plus

from . import RawJob, html_to_text
from .fetch import get

NAME_REMOTIVE = "Remotive"
NAME_WWR = "We Work Remotely"


def fetch_remotive(cfg: dict) -> list[RawJob]:
    out, seen = [], set()
    for term in cfg.get("search", ["odoo"]):
        r = get(f"https://remotive.com/api/remote-jobs?search={quote_plus(term)}", accept_json=True)
        if not r:
            continue
        for j in r.json().get("jobs", []):
            if j["url"] in seen:
                continue
            seen.add(j["url"])
            region = j.get("candidate_required_location") or ""
            out.append(RawJob(
                title=j.get("title", ""), company=j.get("company_name", ""), url=j["url"], source=NAME_REMOTIVE,
                location=f"Remote ({region})" if region else "Remote", work_arrangement="remote",
                description=f"Candidate location: {region}\n" + html_to_text(j.get("description", "")),
                posted_date=datetime.fromisoformat(j["publication_date"][:19]).date() if j.get("publication_date") else None,
                salary_text=j.get("salary") or "", extra={"region": region},
            ))
    return out


def fetch_wwr(cfg: dict) -> list[RawJob]:
    out = []
    for feed in cfg.get("feeds", ["https://weworkremotely.com/remote-jobs.rss"]):
        r = get(feed)
        if not r:
            continue
        try:
            root = ET.fromstring(r.content)
        except ET.ParseError:
            continue
        for item in root.iter("item"):
            raw_title = item.findtext("title") or ""
            company, _, title = raw_title.partition(":")
            region = item.findtext("region") or ""
            pub = item.findtext("pubDate")
            out.append(RawJob(
                title=(title or raw_title).strip(), company=company.strip() if title else "",
                url=(item.findtext("link") or "").strip(), source=NAME_WWR,
                location=f"Remote ({region})" if region else "Remote", work_arrangement="remote",
                description=f"Region: {region}\n" + html_to_text(item.findtext("description") or ""),
                posted_date=parsedate_to_datetime(pub).date() if pub else None, extra={"region": region},
            ))
    return out


# --- Free public job APIs (each asks for a link back to the posting, which Elakku keeps) ---------------
NAME_HIMALAYAS = "Himalayas"
NAME_JOBICY = "Jobicy"
NAME_ARBEITNOW = "Arbeitnow"


def _epoch(value):
    try:
        return datetime.fromtimestamp(int(value)).date()
    except (TypeError, ValueError):
        return None


def fetch_himalayas(cfg: dict) -> list[RawJob]:
    """Himalayas: remote jobs, filterable by the countries you can work from (free, no key)."""
    out, seen = [], set()
    countries = cfg.get("countries", ["IN"])
    for term in cfg.get("search", ["odoo", "erp"]):
        for country in countries:
            r = get(f"https://himalayas.app/jobs/api/search?q={quote_plus(term)}&country={quote_plus(country)}&limit=50", accept_json=True)
            for j in (r.json().get("jobs", []) if r else []):
                url = j.get("applicationLink") or j.get("guid")
                if not url or url in seen:
                    continue
                seen.add(url)
                where = ", ".join(j.get("locationRestrictions") or []) or "Worldwide"
                pay = (f"{j.get('currency') or ''} {j.get('minSalary') or ''}-{j.get('maxSalary') or ''} {j.get('salaryPeriod') or ''}"
                       if j.get("minSalary") else "")
                out.append(RawJob(
                    title=j.get("title", ""), company=j.get("companyName", ""), url=url, source=NAME_HIMALAYAS,
                    location=f"Remote ({where[:80]})", work_arrangement="remote",
                    description=f"Candidates from: {where}\n" + html_to_text(j.get("description", "")),
                    posted_date=_epoch(j.get("pubDate")), salary_text=pay.strip(), extra={"region": where},
                ))
    return out


def fetch_jobicy(cfg: dict) -> list[RawJob]:
    """Jobicy: remote jobs by region (free, no key; at most one automated pass an hour)."""
    out, seen = [], set()
    for geo in cfg.get("geos", ["apac", "emea"]):
        for tag in cfg.get("tags", ["odoo", "erp"]):
            r = get(f"https://jobicy.com/api/v2/remote-jobs?count=50&geo={quote_plus(geo)}&tag={quote_plus(tag)}", accept_json=True)
            for j in (r.json().get("jobs", []) if r else []):
                if j.get("url") in seen:
                    continue
                seen.add(j.get("url"))
                pay = (f"{j.get('salaryCurrency', '')} {j.get('salaryMin', '')}-{j.get('salaryMax', '')} {j.get('salaryPeriod', '')}"
                       if j.get("salaryMin") else "")
                out.append(RawJob(
                    title=j.get("jobTitle", ""), company=j.get("companyName", ""), url=j["url"], source=NAME_JOBICY,
                    location=f"Remote ({j.get('jobGeo', '')})", work_arrangement="remote",
                    description=f"Region: {j.get('jobGeo', '')}\n" + html_to_text(j.get("jobDescription", "")),
                    posted_date=datetime.fromisoformat(j["pubDate"][:19]).date() if j.get("pubDate") else None,
                    salary_text=pay.strip(), extra={"region": j.get("jobGeo", "")},
                ))
    return out


def fetch_arbeitnow(cfg: dict) -> list[RawJob]:
    """Arbeitnow: Europe (mostly Germany), with a visa-sponsorship flag (free, no key)."""
    out = []
    for page in range(1, cfg.get("pages", 3) + 1):
        r = get(f"https://www.arbeitnow.com/api/job-board-api?page={page}"
                + ("&visa_sponsorship=true" if cfg.get("visa_sponsorship_only", True) else ""), accept_json=True)
        rows = r.json().get("data", []) if r else []
        for j in rows:
            sponsor = "Visa sponsorship available." if cfg.get("visa_sponsorship_only", True) else ""
            out.append(RawJob(
                title=j.get("title", ""), company=j.get("company_name", ""), url=j["url"], source=NAME_ARBEITNOW,
                location=j.get("location") or "",
                work_arrangement="remote" if j.get("remote") else "unknown",
                description=f"{sponsor}\n" + html_to_text(j.get("description", "")),
                posted_date=_epoch(j.get("created_at")), extra={"tags": j.get("tags", [])},
            ))
        if not rows:
            break
    return out
