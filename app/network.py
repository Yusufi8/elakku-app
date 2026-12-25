"""People you know at each company, and companies you know: a referral is the surest way to an interview (Ashby:
40% of referred applications reach an interview, against 3% of the rest), and so is a company you worked at before
(Huntr: 17.6% against 8.6%).

Elakku never reads LinkedIn. LinkedIn lets you download your own data (Settings → Data privacy → Get a copy of your
data → Connections): you upload that Connections.csv here once, and every job shows who you know there. Only each
person's name, profile link, company and position are kept, in your own data folder; email addresses in the file
are dropped.
"""
import csv
import io
import json
import re

from .config import DATA_DIR

FILE = DATA_DIR / "linkedin_connections.json"  # not connections.json: that one is Gmail and alert settings
EXPORT_HELP = "https://www.linkedin.com/mypreferences/d/download-my-data"

# Words that say what kind of company it is, not which one: "Captivea Software Private Limited" is "captivea".
_SUFFIXES = {"pvt", "private", "ltd", "limited", "llp", "llc", "inc", "incorporated", "gmbh", "ag", "sa", "sas", "sarl",
             "bv", "nv", "co", "company", "corp", "corporation", "plc", "fze", "fzco", "fz", "wll", "the", "group",
             "software", "softwares", "technologies", "technology", "tech", "solutions", "solution", "services",
             "systems", "infotech", "consulting", "consultants", "global", "india", "international"}


def norm(company: str) -> str:
    words = re.sub(r"[^a-z0-9 ]+", " ", (company or "").lower().replace("&", " and ")).split()
    core = [w for w in words if w not in _SUFFIXES]
    return " ".join(core or words)


def same_company(a: str, b: str) -> bool:
    """The same employer, allowing for "Pvt Ltd", "Software" and the like. Short or one-letter names must match
    exactly; a name that starts the other ("Browseinfo" and "Browseinfo Odoo Team") counts."""
    a, b = norm(a), norm(b)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = sorted((a, b), key=len)
    return len(short) >= 4 and (long_ + " ").startswith(short + " ")


def parse_csv(text: str) -> list[dict]:
    """LinkedIn's Connections.csv: a few lines of notes, then First Name, Last Name, URL, Email Address, Company,
    Position, Connected On. Raises ValueError when it isn't that file."""
    lines = text.lstrip("﻿").splitlines()
    start = next((i for i, line in enumerate(lines) if line.startswith("First Name") and "Company" in line), None)
    if start is None:
        raise ValueError("That isn't LinkedIn's Connections.csv: it has no First Name and Company columns.")
    people = []
    for row in csv.DictReader(io.StringIO("\n".join(lines[start:]))):
        name = f"{(row.get('First Name') or '').strip()} {(row.get('Last Name') or '').strip()}".strip()
        company = (row.get("Company") or "").strip()
        if name and company:
            people.append({"name": name[:120], "url": (row.get("URL") or "").strip()[:300], "company": company[:150],
                           "position": (row.get("Position") or "").strip()[:150]})
    if not people:
        raise ValueError("No connections with a company were found in that file.")
    return people


def save(people: list[dict]) -> None:
    FILE.parent.mkdir(parents=True, exist_ok=True)
    FILE.write_text(json.dumps(people, ensure_ascii=False))


def load() -> list[dict]:
    try:
        people = json.loads(FILE.read_text())
    except (OSError, ValueError):
        return []
    return [p for p in people if isinstance(p, dict) and p.get("company")] if isinstance(people, list) else []


def forget() -> None:
    FILE.unlink(missing_ok=True)


def people_at(company: str, people: list[dict] | None = None) -> list[dict]:
    """Your connections who work at this company, recruiters and hiring roles first."""
    people = load() if people is None else people
    found = [p for p in people if same_company(p["company"], company)]
    hiring = re.compile(r"recruit|talent|\bhr\b|human resources|hiring|people", re.I)
    return sorted(found, key=lambda p: not hiring.search(p.get("position", "")))


def worked_there(profile: dict, company: str) -> str:
    """The company name as in your profile when you worked there before, else ""."""
    return next((e["company"] for e in profile.get("employment") or [] if e.get("company") and same_company(e["company"], company)), "")


def applied_there(job, jobs) -> list:
    """Your other applications to the same company (a second role there raises your odds of an interview)."""
    from .tracking import AFTER_APPLY
    return [j for j in jobs if j.id != job.id and (j.applied_date or j.status in AFTER_APPLY) and same_company(j.company, job.company)]


def hint(job, profile: dict, people: list[dict] | None = None) -> str:
    """One line for a job card: who you know there, or that you worked there. "" when neither."""
    lines = []
    if worked_there(profile, job.company or ""):
        lines.append(f"You worked at {job.company} before: ask a former colleague to pass your CV on.")
    found = people_at(job.company or "", people)
    if found:
        names = ", ".join(f"{p['name']}" + (f" ({p['position']})" if p.get("position") else "") for p in found[:2])
        more = f" and {len(found) - 2} more" if len(found) > 2 else ""
        lines.append(f"You know {len(found)} {'person' if len(found) == 1 else 'people'} there: {names}{more}. Ask for a referral first.")
    return " ".join(lines)


def matches(jobs, people: list[dict] | None = None) -> list[dict]:
    """The open jobs where you know someone: [{"job", "people"}], most people first."""
    from .tracking import NOT_YET_APPLIED
    people = load() if people is None else people
    if not people:
        return []
    out = [{"job": j, "people": people_at(j.company or "", people)} for j in jobs if j.status in NOT_YET_APPLIED]
    return sorted([m for m in out if m["people"]], key=lambda m: (-len(m["people"]), -(m["job"].score or 0)))
