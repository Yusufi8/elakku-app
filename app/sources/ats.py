"""Company watchlist: jobs straight from employers' own applicant-tracking systems.

Greenhouse, Lever, Ashby, Workable, Recruitee and Personio publish each company's open jobs as a public,
documented feed meant for career sites, so no scraping is involved. You list the
careers pages you care about; Elakku recognises the system from the link.
(SmartRecruiters' robots.txt disallows its posting API, so it isn't supported.)
"""
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

from . import RawJob, html_to_text
from .fetch import Blocked, get

NAME = "Company watchlist"

PATTERNS = [
    ("greenhouse", r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)"),
    ("greenhouse", r"boards-api\.greenhouse\.io/v1/boards/([\w-]+)"),
    ("lever", r"jobs\.(?:eu\.)?lever\.co/([\w.-]+)"),
    ("ashby", r"jobs\.ashbyhq\.com/([\w.%-]+)"),
    ("workable", r"apply\.workable\.com/([\w-]+)"),
    ("workable", r"([\w-]+)\.workable\.com"),
    ("recruitee", r"([\w-]+)\.recruitee\.com"),
    ("personio", r"([\w-]+\.jobs\.personio\.(?:de|com))"),  # the whole host: the feed lives on .de or .com
]
LABELS = {"greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby", "workable": "Workable", "recruitee": "Recruitee",
          "personio": "Personio"}


def detect(url: str) -> tuple[str, str] | None:
    """Careers-page link -> (system, company slug), or None if it isn't a supported system."""
    for system, rx in PATTERNS:
        m = re.search(rx, url or "", re.I)
        if m and m.group(1).lower().split(".")[0] not in ("j", "api", "www", "apply", "jobs", "careers", "app"):
            return system, m.group(1)
    return None


def _date(value) -> datetime.date:
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)) or str(value).isdigit():
        n = int(value)
        return datetime.fromtimestamp(n / 1000 if n > 10**11 else n, tz=timezone.utc).date()
    text = str(value).replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(text).date()
    except ValueError:
        try:
            return datetime.fromisoformat(text[:10]).date()
        except ValueError:
            return None


def _arrangement(text: str, remote_flag=None) -> str:
    t = (text or "").lower()
    if remote_flag is True or "remote" in t:
        return "remote"
    if "hybrid" in t:
        return "hybrid"
    if "on-site" in t or "onsite" in t or "office" in t:
        return "onsite"
    return "unknown"


def greenhouse(slug: str) -> list[RawJob]:
    r = get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true", accept_json=True)
    out = []
    for j in (r.json().get("jobs", []) if r else []):
        loc = (j.get("location") or {}).get("name", "")
        out.append(RawJob(title=j.get("title", ""), company=j.get("company_name") or slug, url=j["absolute_url"],
                          source=NAME, location=loc, work_arrangement=_arrangement(loc),
                          description=html_to_text(html_to_text(j.get("content", ""))),  # content is HTML-escaped HTML
                          posted_date=_date(j.get("first_published") or j.get("updated_at")),
                          extra={"ats": "Greenhouse"}))
    return out


def lever(slug: str) -> list[RawJob]:
    r = get(f"https://api.lever.co/v0/postings/{slug}?mode=json", accept_json=True)
    out = []
    for j in (r.json() if r else []):
        cat = j.get("categories") or {}
        loc = cat.get("location") or ""
        lists = "\n".join(f"{x.get('text', '')}\n{html_to_text(x.get('content', ''))}" for x in j.get("lists", []))
        pay = j.get("salaryRange") or {}
        salary = f"{pay.get('currency', '')} {pay.get('min', '')}-{pay.get('max', '')} {pay.get('interval', '')}".strip() if pay else ""
        out.append(RawJob(title=j.get("text", ""), company=slug.replace("-", " ").title(), url=j["hostedUrl"],
                          apply_url=j.get("applyUrl", ""), source=NAME, location=loc,
                          work_arrangement=_arrangement(j.get("workplaceType", "") + " " + loc),
                          description=f"{j.get('descriptionPlain', '')}\n{lists}\n{j.get('additionalPlain', '')}".strip(),
                          posted_date=_date(j.get("createdAt")), salary_text=salary,
                          extra={"ats": "Lever", "commitment": cat.get("commitment", "")}))
    return out


def ashby(slug: str) -> list[RawJob]:
    r = get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}?includeCompensation=true", accept_json=True)
    out = []
    for j in (r.json().get("jobs", []) if r else []):
        if j.get("isListed") is False:
            continue
        comp = (j.get("compensation") or {}).get("compensationTierSummary") or ""
        out.append(RawJob(title=j.get("title", ""), company=slug.replace("-", " ").title(), url=j["jobUrl"],
                          apply_url=j.get("applyUrl", ""), source=NAME, location=j.get("location", ""),
                          work_arrangement=(_arrangement(j.get("workplaceType", "")) if j.get("workplaceType")
                                            else _arrangement("", j.get("isRemote") or None)),
                          description=j.get("descriptionPlain", ""), posted_date=_date(j.get("publishedAt")),
                          salary_text=comp, extra={"ats": "Ashby"}))
    return out


def workable(slug: str) -> list[RawJob]:
    r = get(f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true", accept_json=True)
    if not r:
        return []
    data = r.json()
    out = []
    for j in data.get("jobs", []):
        loc = ", ".join(x for x in (j.get("city"), j.get("country")) if x)
        out.append(RawJob(title=j.get("title", ""), company=data.get("name") or slug, url=j["url"],
                          apply_url=j.get("application_url", ""), source=NAME, location=loc,
                          work_arrangement="remote" if j.get("telecommuting") else "unknown",
                          description=html_to_text(j.get("description", "")),
                          posted_date=_date(j.get("published_on") or j.get("created_at")),
                          extra={"ats": "Workable", "experience": j.get("experience", "")}))
    return out


def recruitee(slug: str) -> list[RawJob]:
    r = get(f"https://{slug}.recruitee.com/api/offers/", accept_json=True)
    out = []
    for j in (r.json().get("offers", []) if r else []):
        if j.get("status", "published") != "published":
            continue
        pay = j.get("salary") or {}
        salary = (f"{pay.get('currency') or ''} {pay.get('min') or ''}-{pay.get('max') or ''} {pay.get('period') or ''}".strip()
                  if pay.get("min") or pay.get("max") else "")
        where = "remote" if j.get("remote") else "hybrid" if j.get("hybrid") else "onsite" if j.get("on_site") else "unknown"
        out.append(RawJob(title=j.get("title", ""), company=j.get("company_name") or slug, url=j["careers_url"],
                          apply_url=j.get("careers_apply_url", ""), source=NAME, location=j.get("location") or "",
                          work_arrangement=where, salary_text=salary,
                          description=html_to_text(f"{j.get('description', '')}\n{j.get('requirements', '')}"),
                          posted_date=_date(str(j.get("published_at") or j.get("created_at") or "").replace(" UTC", "")),
                          extra={"ats": "Recruitee", "experience": j.get("experience_code", "")}))
    return out


def personio(host: str) -> list[RawJob]:
    r = get(f"https://{host}/xml?language=en")
    if not r:
        return []
    try:
        root = ET.fromstring(r.content)
    except ET.ParseError:
        return []
    company = host.split(".")[0].replace("-", " ").title()
    out = []
    for p in root.iter("position"):
        text = lambda tag: (p.findtext(tag) or "").strip()
        parts = [f"{d.findtext('name') or ''}\n{html_to_text(d.findtext('value') or '')}" for d in p.iter("jobDescription")]
        offices = [text("office")] + [(o.text or "").strip() for o in p.findall("additionalOffices/office")]
        facts = ", ".join(x for x in (text("employmentType"), text("schedule"), text("seniority"),
                                      text("yearsOfExperience") and f"{text('yearsOfExperience')} years") if x)
        out.append(RawJob(title=text("name"), company=text("subcompany") or company, url=f"https://{host}/job/{text('id')}",
                          apply_url=text("applyUrl"), source=NAME, location=" / ".join(o for o in offices if o),
                          work_arrangement=_arrangement(" ".join(offices)),
                          description="\n".join(x for x in (facts, *parts) if x.strip()),
                          posted_date=_date(text("createdAt")),
                          extra={"ats": "Personio", "experience": text("yearsOfExperience") or text("seniority")}))
    return out


FETCHERS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby, "workable": workable, "recruitee": recruitee,
            "personio": personio}


def fetch(cfg: dict) -> list[RawJob]:
    out = []
    for url in cfg.get("companies", []):
        found = detect(url)
        if not found:
            continue
        system, slug = found
        try:
            out += FETCHERS[system](slug)
        except Blocked:
            continue
    return out
