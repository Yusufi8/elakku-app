"""Employers' replies within the hour (app/discover.py --replies), the interview's time read from the email or asked in
Telegram, and the reminders the day before and that morning (app/automations.py)."""
import copy
from datetime import date, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import automations, chat, discover, stories, tgui
from app.connectors import gmail
from app.db import Base, EmailEvent, Job
from app.notify import read_when
from tests.test_resume import PROFILE

TODAY = date(2026, 12, 14)


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(stories, "STORE", tmp_path / "stories.json")
    monkeypatch.setattr(tgui, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(chat, "MEMORY", tmp_path / "memory.json")
    monkeypatch.setattr(automations, "SENT", tmp_path / "sent.json")
    monkeypatch.setattr("app.profile.load_profile", lambda: copy.deepcopy(PROFILE))
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e, expire_on_commit=False)()
    monkeypatch.setattr("app.db.SessionLocal", lambda: s)  # Telegram's handler opens its own session
    return s


def _reply(db, subject: str, snippet: str = "") -> EmailEvent:
    job = Job(title="Odoo Developer", company="Acme", location="Chennai, India", status="Applied")
    ev = EmailEvent(message_id=f"gm:{subject}", subject=subject, snippet=snippet, sender="hr@acme.example", kind="interview",
                    job=job, suggested_status="Interview Scheduled", state="pending")
    db.add_all([job, ev])
    db.commit()
    return ev


@pytest.mark.parametrize("text, when", [
    ("Interview on 16 Dec 2026 at 3:00 PM IST", "2026-12-16 15:00"),
    ("Monday, 16 December, 15:00", "2026-12-16 15:00"),
    ("Slot: 2026-12-16 15:00", "2026-12-16 15:00"),
    ("Dec 16, 2026 at 3 PM", "2026-12-16 15:00"),
    ("16/12/2026 at 3.30 pm", "2026-12-16 15:30"),
    ("on 5 Jan at 10:30", "2027-01-05 10:30"),  # no year in December: next January
    ("Applied 12 Dec 2026", ""),  # passed
    ("We may 2 times reschedule", ""),
])
def test_interview_times_as_people_write_them(text, when):
    assert read_when(text, TODAY, exact=True) == when


def test_typed_answers_can_say_tomorrow_or_a_weekday():
    assert read_when("tomorrow 11am", TODAY) == "2026-12-15 11:00"
    assert read_when("Wednesday 2pm", TODAY) == "2026-12-16 14:00"
    assert read_when("16 dec", TODAY) == "2026-12-16"
    assert read_when("we got your application today at 10:30", TODAY, exact=True) == ""  # an email needs a written date


def test_the_time_in_the_email_is_kept_when_the_interview_is_accepted(db):
    ev = _reply(db, "Interview invitation: Odoo Developer", "Can you join us on 20 Dec 2027 at 11:00 AM?")
    out = automations.on_tap(db, "ra", str(ev.id))
    job = db.get(Job, ev.job_id)
    assert job.status == "Interview Scheduled" and job.interview_dates == "2027-12-20 11:00"
    assert "Mon 20 Dec, 11:00" in out[-1]["text"] and tgui._awaiting() is None


def test_without_a_time_telegram_asks_and_your_answer_is_kept(db, monkeypatch):
    sent = []
    monkeypatch.setattr(tgui, "send", lambda msgs, chat="": sent.extend(msgs))
    ev = _reply(db, "Next steps for your application", "We'd like to invite you for an interview.")
    out = tgui.on_tap(db, f"ra:{ev.id}")
    assert "When is the interview at Acme?" in out[-1]["text"] and out[-1]["ask"]
    assert tgui._awaiting() == {"job": ev.job_id, "what": "interview"}
    tgui.handle({"message": {"text": "sometime soon"}})
    assert sent[-1]["text"].startswith("I didn't catch a date") and tgui._awaiting()
    tgui.handle({"message": {"text": "20 Dec 2027 15:00"}})
    assert "Noted" in sent[-1]["text"] and ("🎤 Practise now", "pr:start") in sent[-1]["buttons"][0]
    assert db.get(Job, ev.job_id).interview_dates == "2027-12-20 15:00" and tgui._awaiting() is None


def test_reminders_the_day_before_and_that_morning_once_each(db):
    job = Job(title="Odoo Developer", company="Acme & Co", status="Interview Scheduled", interview_dates="2026-12-16 15:00")
    db.add(job)
    db.commit()
    assert automations.interviews(db, datetime(2026, 12, 15, 3, 0)) == []  # not at night
    out = automations.interviews(db, datetime(2026, 12, 15, 9, 0))
    assert len(out) == 1 and "Interview tomorrow at Acme &amp; Co, 15:00" in out[0]["text"]
    practise, prep = out[0]["buttons"][0]
    assert practise == ("🎤 Practise now", "pr:start") and prep[1].endswith(f"/jobs/{job.id}/prep")
    assert automations.interviews(db, datetime(2026, 12, 15, 10, 0)) == []  # once
    assert "Interview today" in automations.interviews(db, datetime(2026, 12, 16, 8, 0))[0]["text"]
    assert automations.interviews(db, datetime(2026, 12, 16, 9, 0)) == []
    job.interview_dates += ", 2026-12-18 10:00"
    db.commit()
    assert automations.interviews(db, datetime(2026, 12, 18, 11, 0)) == []  # already started: no "today"


def test_the_hourly_check_reads_mail_and_sends_only_when_gmail_is_connected(db, monkeypatch):
    synced, ran = [], []
    monkeypatch.setattr(gmail, "sync", lambda: synced.append(1) or {"jobs_added": 0, "suggestions": 1})
    monkeypatch.setattr(automations, "run", lambda db_: ran.append(1) or [{"text": "📬"}])
    monkeypatch.setattr(discover, "run_discovery", lambda *a, **k: pytest.fail("no job search"))
    monkeypatch.setattr(gmail, "is_connected", lambda: False)
    assert discover.replies(db) == 0 and synced == [] and ran == []
    monkeypatch.setattr(gmail, "is_connected", lambda: True)
    assert discover.replies(db) == 1 and synced == [1] and ran == [1]
