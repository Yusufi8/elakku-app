"""Elakku's automations: things it does by itself on a schedule and tells you in Telegram, only when there's something
new (OpenClaw's quiet runs). Each is sent once: what was sent is written down, so a second run the same day says
nothing.

    replies     an employer answered (Gmail): who, what it looks like, and a button to update the job
    follow-ups  applications whose follow-up day has come, with Send (email) or Done
    weekly      Monday morning: last week's numbers
    interviews  the day before an interview and that morning: where, when, and a tap to practise
    offers      two days before an offer's reply-by date, and on the day
    debriefs    after an interview: two minutes on what they asked, which becomes your practice (app/stories.py)

Run after the daily search (app/discover.py), on the laptop once an hour by the Telegram loop, and online once an hour
for accounts with Gmail connected (app/hosted/jobs.py). "pause for a week" in Telegram stops the follow-ups and the
weekly message; employers' replies and interview reminders still come.
"""
import json
from datetime import date, datetime, timedelta

from .config import DATA_DIR, log

SENT = DATA_DIR / "automations.json"


def _sent() -> dict:
    try:
        return json.loads(SENT.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def _mark(key: str, value) -> None:
    s = _sent()
    s[key] = value
    SENT.write_text(json.dumps(s))


def replies(db) -> list[dict]:
    """Employers' emails Gmail sync matched to a job and hasn't been told about yet."""
    from .connectors.gmail import EmailEvent
    from .tgui import _esc
    told = set(_sent().get("replies", []))
    events = [e for e in db.query(EmailEvent).filter(EmailEvent.state == "pending") if e.job and e.id not in told]
    out = []
    for e in events[:5]:
        out.append({"html": True,
                    "text": (f"📬 <b>{_esc(e.job.company)} wrote back</b> about {_esc(e.job.title)}\n\n"
                             f"<i>{_esc(e.subject[:120])}</i>\n{_esc((e.snippet or '')[:200])}\n\n"
                             f"👉 It looks like: <b>{_esc(e.suggested_status)}</b>. Update the job?"),
                    "buttons": [[("✅ Yes, update it", f"ra:{e.id}"), ("✖️ No", f"rd:{e.id}")]]})
    if events:
        _mark("replies", sorted(told | {e.id for e in events[:5]}))
    return out


def follow_ups(db, today: date) -> list[dict]:
    from .db import Job
    from .tgui import _esc
    from .tracking import AFTER_APPLY
    if _sent().get("follow_ups") == today.isoformat():
        return []
    due = [j for j in db.query(Job).filter(Job.follow_up_date <= today) if j.status in AFTER_APPLY][:5]
    if not due:
        return []
    _mark("follow_ups", today.isoformat())
    out = [{"text": f"⏰ {len(due)} follow-up{'s' if len(due) > 1 else ''} due today. A short nudge often gets a reply."}]
    for j in due:
        email = j.apply_channel == "email"
        out.append({"html": True,
                    "text": (f"<b>{_esc(j.title)}</b> · {_esc(j.company)}\nApplied {j.applied_date.strftime('%d %b') if j.applied_date else ''}"
                             + ("\n\n👉 Tap <b>Send follow-up</b>: a short reply in the same email thread." if email else
                                "\n\n👉 Message them (LinkedIn or their HR), then tap <b>Done</b>.")),
                    "buttons": [[("📧 Send follow-up", f"fs:{j.id}")] if email else [],
                                [("✔️ Done", f"fd:{j.id}"), ("🔕 Stop reminding", f"fx:{j.id}")]]})
    return out


def weekly(db, today: date) -> list[dict]:
    from .chat import status
    week = f"{today.isocalendar()[0]}-{today.isocalendar()[1]}"
    if today.weekday() != 0 or _sent().get("weekly") == week:
        return []
    _mark("weekly", week)
    msgs = status(db)
    msgs[0]["text"] = "☀️ <b>Monday summary</b>\n\n" + msgs[0]["text"]
    return msgs


REMIND_FROM_HOUR = 7  # an interview reminder never wakes you at night


def interviews(db, now: datetime) -> list[dict]:
    """The day before each interview and that morning, once each: where, when, and buttons to practise and prepare."""
    from .db import Job
    from .notify import interview_times
    from .tgui import _esc, _link
    if now.hour < REMIND_FROM_HOUR:
        return []
    told, out = set(_sent().get("interviews", [])), []
    for j in db.query(Job).filter(Job.status == "Interview Scheduled"):
        for t in interview_times(j.interview_dates):
            day = t.date() if isinstance(t, datetime) else t
            when = "tomorrow" if day == now.date() + timedelta(days=1) else "today" if day == now.date() else ""
            key = f"{j.id}:{day.isoformat()}:{when}"
            if not when or key in told or (when == "today" and isinstance(t, datetime) and t <= now):
                continue
            told.add(key)
            at = f", {t:%H:%M}" if isinstance(t, datetime) else ""
            out.append({"html": True,
                        "text": (f"🗓 <b>Interview {when} at {_esc(j.company)}{at}</b>\n{_esc(j.title)}\n\n"
                                 "👉 Ten minutes of practice now makes the first answers easy."),
                        "buttons": [[("🎤 Practise now", "pr:start"), ("📋 Prep page", _link(f"/jobs/{j.id}/prep"))]]})
    if out:
        _mark("interviews", sorted(told))
    return out


def offer_deadlines(db, today: date) -> list[dict]:
    """Two days before an offer's reply-by date, and on the day: once each, with a link to the offer and its reply."""
    from . import offers
    from .db import Job
    from .tgui import _esc, _link
    told, out = set(_sent().get("offers", [])), []
    for j in db.query(Job).filter(Job.status == "Offer Received"):
        o = offers.load(j)
        day = offers.deadline_day(o, today) if o else None
        left = (day - today).days if day else None
        if left not in (0, 1, 2) or f"{j.id}:{left == 0}" in told:
            continue
        told.add(f"{j.id}:{left == 0}")
        when = "today" if left == 0 else "tomorrow" if left == 1 else f"by {day:%d %b}"
        out.append({"html": True, "text": f"⏳ <b>Reply to {_esc(j.company)}'s offer {when}</b>\n{_esc(j.title)}\n\n"
                                          "Your reply, and the offers side by side, are ready.",
                    "buttons": [[("💬 The offer and a reply", _link(f"/jobs/{j.id}#track")), ("⚖️ Compare", _link("/offers"))]]})
    if out:
        _mark("offers", sorted(told))
    return out


def interview_time(job) -> list[dict]:
    """After a reply is accepted as an interview: its time, read from the email, or the question when it wasn't there."""
    from .notify import interview_times
    from .tgui import _await, _esc
    later = [t for t in interview_times(job.interview_dates)
             if (t if isinstance(t, datetime) else datetime.combine(t, datetime.max.time())) > datetime.now()]
    if later:
        return [{"text": f"🗓 Interview: {when_text(later[0])}. I'll remind you the day before and that morning."}]
    _await(job.id, "interview")
    return [{"html": True, "text": (f"🗓 <b>When is the interview at {_esc(job.company)}?</b> e.g. 16 Dec 15:00\n\n"
                                    "👉 Type the date and time and send it."), "ask": "16 Dec 15:00"}]


def when_text(t) -> str:
    return f"{t:%a %d %b}" + (f", {t:%H:%M}" if isinstance(t, datetime) else "")


def debriefs(db) -> list[dict]:
    """Interviews that have happened and aren't debriefed: asked once each."""
    from . import stories
    told = set(_sent().get("debriefs", []))
    due = [j for j in stories.debrief_due(db) if j.id not in told][:3]
    if due:
        _mark("debriefs", sorted(told | {j.id for j in due}))
    return [stories.debrief_prompt(j) for j in due]


def run(db, today: date | None = None, send: bool = True, now: datetime | None = None) -> list[dict]:
    """Everything due now, in one go. Returns the messages (sent to your chat unless send=False)."""
    from . import chat, tgui
    now = now or datetime.now()
    today = today or now.date()
    out = replies(db) + interviews(db, now) + offer_deadlines(db, today)
    if not chat.paused(today):
        out += follow_ups(db, today) + weekly(db, today) + debriefs(db)
    if out and send:
        tgui.send(out)
        log.info("Automations: sent %s message(s)", len(out))
    return out


def on_tap(db, action: str, rest: str) -> list[dict] | None:
    """The buttons on these messages."""
    from . import mailer
    from .connectors import gmail
    from .db import Job
    from .profile import load_profile
    from .tracking import follow_up_done
    if action in ("ra", "rd"):
        event = db.get(gmail.EmailEvent, int(rest))
        if not event:
            return [{"text": "That email isn't in Elakku any more."}]
        if action == "rd":
            gmail.dismiss(db, event)
            return [{"text": "OK, left as it was."}]
        try:
            gmail.accept(db, event)
        except ValueError as e:
            return [{"text": str(e)}]
        done = [{"text": f"✅ Updated: {event.job.company} is now “{event.suggested_status}”."}]
        return done + (interview_time(event.job) if event.suggested_status == "Interview Scheduled" else [])
    job = db.get(Job, int(rest)) if rest.isdigit() else None
    if not job:
        return None
    if action == "fs":
        try:
            return [{"text": "📧 " + mailer.send_follow_up(db, job, load_profile())}]
        except ValueError as e:
            return [{"text": f"Not sent: {e}"}]
    if action == "fd":
        follow_up_done(db, job, 7, "followed up (told Elakku in Telegram)")
        return [{"text": "✔️ Noted. " + (f"Next reminder {job.follow_up_date.strftime('%d %b')}." if job.follow_up_date else "No more reminders for this one.")}]
    if action == "fx":
        follow_up_done(db, job, 0, "no more reminders (Telegram)")
        return [{"text": "🔕 No more reminders for this one."}]
    return None
