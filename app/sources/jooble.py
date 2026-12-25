"""Jooble: a job search across India's job boards and company sites, through Jooble's free API.

The API needs a free key (https://jooble.org/api/about): paste it on Find jobs, and Jooble joins the search. Its
robots.txt allows /api/. Each listing is a short snippet with a link to Jooble's copy of the job, so the jobs found
here are marked as from a job board: Elakku asks you to confirm them on the employer's own site.
"""
import re
from datetime import date

from . import RawJob, html_to_text
from ..config import log
from .fetch import Blocked, post_json

NAME = "Jooble"
HOST = "https://jooble.org/api/"
SECRET = "jooble_key"


def key() -> str:
    import os
    from ..connectors.secrets import get_secret
    return (os.environ.get("ELAKKU_JOOBLE_KEY") or get_secret(SECRET) or "").strip()


def _date(value: str) -> date | None:
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", value or "")
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None
    except ValueError:
        return None


def parse(data: dict) -> list[RawJob]:
    out = []
    for j in data.get("jobs") or []:
        if not (j.get("title") and j.get("link")):
            continue
        place = j.get("location") or ""
        kind = (j.get("type") or "").lower()
        out.append(RawJob(title=html_to_text(j["title"]), company=(j.get("company") or "").strip(), url=j["link"],
                          source=NAME, location=place, description=html_to_text(j.get("snippet") or ""),
                          posted_date=_date(j.get("updated") or ""), salary_text=(j.get("salary") or "").strip(),
                          work_arrangement="remote" if "remote" in f"{kind} {place}".lower() else "unknown",
                          extra={"aggregator": True, "via": j.get("source") or "", "type": j.get("type") or ""}))
    return out


def fetch(cfg: dict) -> list[RawJob]:
    k = key()
    if not k:
        return []  # no key yet: the Find jobs page says how to get one
    found, seen = [], set()
    for words in cfg.get("search") or ["odoo"]:
        for place in cfg.get("locations") or ["India"]:
            for page in range(1, int(cfg.get("pages", 2)) + 1):
                try:
                    r = post_json(HOST + k, {"keywords": words, "location": place, "page": str(page)},
                                  shown=f"{HOST}<key> ({words} in {place})")
                except Blocked:
                    return found
                if not r:
                    break
                jobs = parse(r.json())
                fresh = [j for j in jobs if j.url not in seen]
                seen.update(j.url for j in fresh)
                found += fresh
                if len(jobs) < 20:
                    break  # the last page
    log.info("Jooble: %d listings", len(found))
    return found
