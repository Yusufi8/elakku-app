"""Phone alerts (ntfy) and calendar files (.ics): both free, no account needed.

ntfy: install the ntfy app (Android/iOS), subscribe to your private topic name, and Elakku pushes
"3 new jobs, best: …" after the daily search. Only job titles, companies and scores are sent, through
the ntfy server you choose (ntfy.sh by default, or your own). The topic name acts as the password, so
Elakku generates a long random one.

Calendar: /calendar.ics holds your follow-up dates and interviews; import it into Google Calendar,
Outlook or your phone's calendar.
"""
import json
import re
import secrets
import urllib.request
from datetime import date, datetime, timedelta, timezone

from .config import DATA_DIR, log

SETTINGS = DATA_DIR / "connections.json"


def load_phone() -> dict:
    data = json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}
    return data.get("phone", {})


def save_phone(phone: dict) -> None:
    data = json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}
    data["phone"] = phone
    SETTINGS.write_text(json.dumps(data, indent=2, default=str))


def new_topic() -> str:
    return "elakku-" + secrets.token_urlsafe(18).replace("_", "").replace("-", "").lower()[:22]


def push(title: str, body: str, click: str = "", settings: dict | None = None) -> bool:
    """Send a phone alert (ntfy) and a Telegram message if they're turned on, and the same to WhatsApp when it's
    linked (app/whatsapp.py: now, or when you next write). Never raises; returns whether either was delivered."""
    sent_tg = False
    if settings is None:
        from . import whatsapp
        from .telegram import notify as telegram_notify
        sent_tg = telegram_notify(title, body + (f"\n{click}" if click else ""))
        try:
            whatsapp.send([{"text": f"{title}\n{body}".strip() + (f"\n{click}" if click and not whatsapp.LOCAL.match(click) else "")}])
        except Exception as e:  # extra: Telegram and the phone alert go either way
            log.warning("WhatsApp alert failed: %s", e)
    s = settings if settings is not None else load_phone()
    if not s.get("enabled") or not s.get("topic"):
        return sent_tg
    server = (s.get("server") or "https://ntfy.sh").rstrip("/")
    headers = {"Title": title.encode("utf-8").decode("latin-1", "ignore"), "Tags": "briefcase"}
    if click:
        headers["Click"] = click
    try:
        req = urllib.request.Request(f"{server}/{s['topic']}", data=body.encode("utf-8"), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=15) as r:
            return 200 <= r.status < 300
    except OSError as e:
        log.warning("Phone alert failed: %s", type(e).__name__)
        return False


# --- calendar -------------------------------------------------------------------------------------------

DATETIME = re.compile(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2}):(\d{2}))?")


def _esc(text: str) -> str:
    return re.sub(r"([,;\\])", r"\\\1", (text or "").replace("\n", " "))


def interview_times(text: str) -> list[datetime | date]:
    """'2026-11-20 14:30, 2026-11-25' -> datetimes (or dates when no time is given)."""
    out = []
    for d, hh, mm in DATETIME.findall(text or ""):
        try:
            day = date.fromisoformat(d)
        except ValueError:
            continue
        out.append(datetime(day.year, day.month, day.day, int(hh), int(mm)) if hh else day)
    return out


MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"
DATES = [  # (pattern, the groups' order: year, month, day)
    (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"), "ymd"),
    (re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?(?:\s+of)?[\s-]+" + MONTH + r"(?:,?[\s-]+(\d{4}))?\b", re.I), "dmy"),
    (re.compile(r"\b" + MONTH + r"\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(\d{4}))?", re.I), "mdy"),
    (re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b"), "dmy"),  # 16/12/2026: day first, as in India and the UK
]
CLOCK = re.compile(r"(?<![\d:/.-])(\d{1,2})(?:[:.](\d{2}))?\s*([ap])\.?\s?m\b\.?|(?<![\d:/.-])(\d{1,2}):(\d{2})(?![\d:])", re.I)
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


def _month(word: str) -> int:
    return int(word) if word.isdigit() else ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov",
                                             "dec"].index(word[:3].lower()) + 1


def _clock(m) -> tuple[int, int] | None:
    if m.group(4):
        h, mins = int(m.group(4)), int(m.group(5))
    else:
        h, mins = int(m.group(1)), int(m.group(2) or 0)
        if h > 12:
            return None
        h = h % 12 + (12 if m.group(3).lower() == "p" else 0)
    return (h, mins) if h < 24 and mins < 60 else None


def read_when(text: str, today: date | None = None, exact: bool = False) -> str:
    """An interview's date and time as people write them ('16 Dec 2026 at 3:00 PM', 'Monday, 16 December, 15:00',
    '2026-12-16 15:00', 'tomorrow 11am'), as 'YYYY-MM-DD HH:MM' (or 'YYYY-MM-DD' without a time) for interview_times.
    '' when there's no date, or it has passed. A date without a year is the next one to come. exact: only a written
    date with a time (an email's "applied today" is no interview)."""
    today = today or date.today()
    text = text or ""
    day, end = None, 0
    for pattern, order in DATES:
        for m in pattern.finditer(text):
            parts = dict(zip(order, m.groups()))
            if order == "mdy" and parts["m"] == "may":  # "you may 2…": the month is written May
                continue
            try:
                year = int(parts["y"]) if parts.get("y") else today.year
                d = date(year, _month(parts["m"]), int(parts["d"]))
            except ValueError:
                continue
            if not parts.get("y") and d < today - timedelta(days=60):
                d = d.replace(year=year + 1)  # in December, "5 Jan" is next year's
            if d >= today:
                day, end = d, m.end()
                break
        if day:
            break
    if not day and not exact:
        low = text.lower()
        if re.search(r"\btomorrow\b", low):
            day = today + timedelta(days=1)
        elif re.search(r"\btoday\b", low):
            day = today
        else:
            named = next((i for i, w in enumerate(WEEKDAYS) if re.search(rf"\b{w[:3]}(?:{w[3:]})?\b", low)), None)
            if named is not None:
                day = today + timedelta(days=(named - today.weekday() - 1) % 7 + 1)
    if not day:
        return ""
    clock = next((c for m in CLOCK.finditer(text[end:end + 40]) if (c := _clock(m))), None)
    clock = clock or next((c for m in CLOCK.finditer(text) if (c := _clock(m))), None)
    if not clock:
        return "" if exact else day.isoformat()
    return f"{day.isoformat()} {clock[0]:02d}:{clock[1]:02d}"


def add_time(dates: str, stamp: str) -> str:
    """The job's interview_dates with one more time, once."""
    if stamp in (dates or ""):
        return dates
    return ", ".join(x for x in ((dates or "").strip(" ,"), stamp) if x)


def google_link(title: str, start, details: str = "", minutes: int = 60) -> str:
    """An 'Add to Google Calendar' link: opens Google Calendar with the event filled in; you press Save.
    Times have no time zone, so Google shows them at that hour in your calendar's own time zone."""
    from urllib.parse import urlencode
    if isinstance(start, datetime):
        dates = f"{start:%Y%m%dT%H%M%S}/{start + timedelta(minutes=minutes):%Y%m%dT%H%M%S}"
    else:
        dates = f"{start:%Y%m%d}/{start + timedelta(days=1):%Y%m%d}"
    return "https://calendar.google.com/calendar/render?" + urlencode({"action": "TEMPLATE", "text": title, "dates": dates,
                                                                      "details": details})


def events(job, base_url: str = "") -> list[dict]:
    """A job's interview times and follow-up date, each with its Google Calendar link."""
    out = []
    link = f"{base_url}/jobs/{job.id}" if base_url else ""
    for t in interview_times(job.interview_dates):
        title = f"Interview: {job.title} at {job.company}"
        out.append({"kind": "Interview", "when": t, "google": google_link(title, t, f"{job.recruiter_contact or ''} {link}".strip())})
    if job.follow_up_date and job.status not in ("Rejected", "Not Interested", "Offer Received"):
        title = f"Follow up: {job.title} at {job.company}"
        out.append({"kind": "Follow up", "when": job.follow_up_date, "google": google_link(title, job.follow_up_date, link)})
    return out


def calendar(jobs, base_url: str = "http://127.0.0.1:8000") -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Elakku//EN", "CALSCALE:GREGORIAN", "X-WR-CALNAME:Elakku"]

    def event(uid, start, summary, description, minutes=60):
        lines.extend(["BEGIN:VEVENT", f"UID:{uid}@elakku", f"DTSTAMP:{stamp}"])
        if isinstance(start, datetime):  # local time, no time zone: shows at that hour wherever you are
            lines.extend([f"DTSTART:{start:%Y%m%dT%H%M%S}", f"DTEND:{start + timedelta(minutes=minutes):%Y%m%dT%H%M%S}"])
        else:
            lines.extend([f"DTSTART;VALUE=DATE:{start:%Y%m%d}", f"DTEND;VALUE=DATE:{start + timedelta(days=1):%Y%m%d}"])
        lines.extend([f"SUMMARY:{_esc(summary)}", f"DESCRIPTION:{_esc(description)}", "END:VEVENT"])

    for j in jobs:
        link = f"{base_url}/jobs/{j.id}"
        if j.follow_up_date and j.status not in ("Rejected", "Not Interested", "Offer Received"):
            event(f"followup-{j.id}-{j.follow_up_date:%Y%m%d}", j.follow_up_date, f"Follow up: {j.title} at {j.company}",
                  f"Applied {j.applied_date or ''} via {j.apply_channel or 'unknown'}. {link}")
        for n, t in enumerate(interview_times(j.interview_dates)):
            event(f"interview-{j.id}-{n}", t, f"Interview: {j.title} at {j.company}", f"{j.recruiter_contact or ''} {link}")
    lines.append("END:VCALENDAR")
    return "\r\n".join(lines) + "\r\n"
