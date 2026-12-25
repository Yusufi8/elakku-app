"""Job sources. Each module exposes `fetch(cfg) -> list[RawJob]` and a NAME.

Only sources that allow automated reading are here. LinkedIn, Naukri, Indeed,
Glassdoor and Foundit come in through pasted job-alert emails (alerts.py).
"""
import html
import re
from dataclasses import dataclass, field
from datetime import date


@dataclass
class RawJob:
    title: str
    company: str
    url: str
    source: str
    location: str = ""
    description: str = ""
    posted_date: date | None = None
    apply_url: str = ""
    work_arrangement: str = "unknown"
    salary_text: str = ""
    extra: dict = field(default_factory=dict)


def html_to_text(fragment: str) -> str:
    """Rough HTML → text keeping line breaks for lists and paragraphs."""
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", fragment or "")
    t = re.sub(r"(?i)<\s*(br|/p|/li|/h[1-6]|/div|/tr)\s*/?>", "\n", t)
    t = re.sub(r"(?i)<li[^>]*>", "\n- ", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    t = re.sub(r"[ \t\xa0]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()
