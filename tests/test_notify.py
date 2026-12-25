"""Phone alerts (ntfy) and the calendar file."""
from datetime import date, datetime
from types import SimpleNamespace

from app import notify


def job(**kw):
    base = dict(id=1, title="Odoo Developer", company="Acme, Inc", status="Applied", follow_up_date=date(2026, 11, 25),
                applied_date=date(2026, 11, 18), apply_channel="email", interview_dates="", recruiter_contact="")
    return SimpleNamespace(**{**base, **kw})


def test_calendar_has_follow_ups_and_interviews():
    ics = notify.calendar([job(interview_dates="2026-11-20 14:30, 2026-11-27"), job(id=2, status="Rejected")])
    assert ics.startswith("BEGIN:VCALENDAR") and ics.rstrip().endswith("END:VCALENDAR") and "\r\n" in ics
    assert "SUMMARY:Follow up: Odoo Developer at Acme\\, Inc" in ics
    assert "DTSTART:20261120T143000" in ics and "DTSTART;VALUE=DATE:20261127" in ics
    assert ics.count("BEGIN:VEVENT") == 3  # the rejected job's follow-up is left out


def test_interview_times():
    assert notify.interview_times("2026-11-20 9:05 and 2026-13-01") == [datetime(2026, 11, 20, 9, 5)]


def test_push_only_when_on(monkeypatch):
    sent = []

    class Reply:
        status = 200
        def __enter__(self): return self
        def __exit__(self, *a): return False

    monkeypatch.setattr(notify.urllib.request, "urlopen", lambda req, timeout: sent.append(req) or Reply())
    assert notify.push("t", "b", settings={"enabled": False, "topic": "x"}) is False
    assert notify.push("3 new jobs", "Best: Odoo Developer", settings={"enabled": True, "topic": "elakku-abc"})
    assert sent[0].full_url == "https://ntfy.sh/elakku-abc" and sent[0].data == b"Best: Odoo Developer"
    assert len(notify.new_topic()) >= 20
