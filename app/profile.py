"""Master candidate profile: the only source of facts about the candidate.

Stored as JSON in data/master_profile.json (git-ignored). Created from
profile_template.json on first run; edited on the Profile page.
"""
import json
import os
import re
from datetime import date

from .config import PROFILE_PATH, ROOT

TEMPLATE_PATH = ROOT / "app" / "profile_template.json"
BACKUP_PATH = PROFILE_PATH.with_suffix(".json.bak")
# Control characters (Word's Shift+Enter pastes as \x0b) make every DOCX fail; tabs and newlines stay.
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def clean_text(value):
    """Strings with control characters turned into spaces, inside dicts and lists too."""
    if isinstance(value, str):
        return CONTROL.sub(" ", value)
    if isinstance(value, list):
        return [clean_text(v) for v in value]
    if isinstance(value, dict):
        return {k: clean_text(v) for k, v in value.items()}
    return value


def load_profile() -> dict:
    if not PROFILE_PATH.exists():
        PROFILE_PATH.write_text(TEMPLATE_PATH.read_text(encoding="utf-8"), encoding="utf-8")
    try:
        return json.loads(PROFILE_PATH.read_text(encoding="utf-8"))
    except ValueError:
        if BACKUP_PATH.exists():  # a damaged file (e.g. the disk filled up mid-save): the last good copy
            return json.loads(BACKUP_PATH.read_text(encoding="utf-8"))
        raise


def save_profile(profile: dict) -> None:
    """Written to a temporary file first and then swapped in, so a failed save never leaves a half-written profile;
    the previous version is kept as master_profile.json.bak."""
    profile = clean_text(profile)
    validate_profile(profile)
    tmp = PROFILE_PATH.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(profile, indent=2, ensure_ascii=False))
        f.flush()
        os.fsync(f.fileno())
    if PROFILE_PATH.exists():
        os.replace(PROFILE_PATH, BACKUP_PATH)
    os.replace(tmp, PROFILE_PATH)


REQUIRED_KEYS = ["name", "current_designation", "employment", "skills", "preferences"]


def validate_profile(profile: dict) -> None:
    missing = [k for k in REQUIRED_KEYS if k not in profile]
    if missing:
        raise ValueError(f"Profile is missing: {', '.join(missing)}")
    for job in profile["employment"]:
        for key in ("company", "title", "start"):
            if not job.get(key):
                raise ValueError(f"Each employment entry needs '{key}'")
        _parse_month(job["start"])
        if job.get("end"):
            _parse_month(job["end"])


def _parse_month(value: str) -> date:
    year, month = value.split("-")[:2]
    return date(int(year), int(month), 1)


def experience_months(profile: dict, on: date | None = None) -> int:
    """Months of professional experience (internships included). Overlapping or
    back-to-back jobs are merged, so a hand-over month is never counted twice."""
    on = on or date.today()
    spans = []
    for job in profile["employment"]:
        start = _parse_month(job["start"])
        end = _parse_month(job["end"]) if job.get("end") else date(on.year, on.month, 1)
        s, e = start.year * 12 + start.month, end.year * 12 + end.month
        if e > s:
            spans.append((s, e))
    total, cur_s, cur_e = 0, None, None
    for s, e in sorted(spans):
        if cur_e is None or s > cur_e:
            if cur_e is not None:
                total += cur_e - cur_s
            cur_s, cur_e = s, e
        else:
            cur_e = max(cur_e, e)
    if cur_e is not None:
        total += cur_e - cur_s
    return total


def experience_years(profile: dict, on: date | None = None) -> float:
    """Experience in years, rounded down to one decimal (never rounded up)."""
    return int(experience_months(profile, on) / 12 * 10) / 10


def experience_phrase(profile: dict, on: date | None = None) -> str:
    """Exact duration, e.g. '1 year and 4 months'."""
    m = experience_months(profile, on)
    y, r = divmod(m, 12)
    parts = []
    if y:
        parts.append(f"{y} year" + ("s" if y > 1 else ""))
    if r:
        parts.append(f"{r} month" + ("s" if r > 1 else ""))
    return " and ".join(parts) or "less than a month"


def experience_claim(profile: dict, on: date | None = None) -> str:
    """Truthful CV wording: 'more than N year(s)' only when N full years are reached."""
    m = experience_months(profile, on)
    y = m // 12
    if y == 0:
        return "under a year"
    unit = f"{y} year" + ("s" if y > 1 else "")
    return unit if m % 12 == 0 else f"more than {unit}"


def current_location(profile: dict) -> str:
    return (profile.get("locations", {}).get("current_working")
            or profile.get("contact", {}).get("location", ""))


def current_city(profile: dict) -> str:
    return current_location(profile).split(",")[0].strip()


def all_skills(profile: dict) -> set[str]:
    """Lower-cased skill names the candidate actually has."""
    skills = set()
    for group in profile["skills"].values():
        skills.update(s.lower() for s in group)
    return skills


def highlights(job: dict) -> list[dict]:
    """Employment highlights as {"text", "tags"} (plain strings are accepted too)."""
    return [h if isinstance(h, dict) else {"text": h, "tags": []} for h in job.get("highlights", [])]
