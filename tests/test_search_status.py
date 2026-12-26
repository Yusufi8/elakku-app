"""The daily search can't stop unnoticed: Today says when it's off or hasn't run, and it can be switched on or off
from the app. schedule.sh is always replaced here, so the tests never change the real crontab."""
from datetime import datetime, timedelta
from types import SimpleNamespace

from app import main
from tests.test_display import client  # noqa: F401  (shared app + in-memory database)

NOW = datetime(2026, 12, 2, 11, 0)


def run(hours_ago, status="done"):
    return SimpleNamespace(started_at=NOW - timedelta(hours=hours_ago), status=status)


def test_search_health(monkeypatch):
    monkeypatch.setattr(main, "schedule_status", lambda: "installed")
    assert main.search_health(run(3), NOW) is None  # on, and ran this morning: nothing to say
    late = main.search_health(run(40), NOW)
    assert late["stale"] and late["schedule"] == "installed"
    assert main.search_health(run(40, "failed"), NOW)["failed"]
    monkeypatch.setattr(main, "schedule_status", lambda: "not installed")
    off = main.search_health(run(3), NOW)
    assert off["schedule"] == "not installed" and not off["stale"]
    assert main.search_health(None, NOW)["since"] is None


def test_today_says_the_search_is_off(client, monkeypatch):  # noqa: F811
    c, _ = client
    monkeypatch.setattr(main, "schedule_status", lambda: "not installed")
    html = c.get("/").text
    assert "The daily search doesn't run on this computer" in html and "Run it here daily" in html
    monkeypatch.setattr(main, "search_health", lambda last_run, now=None: None)
    assert "The daily job search is off" not in c.get("/").text


def test_switching_the_schedule_runs_schedule_sh(client, monkeypatch):  # noqa: F811
    c, _ = client
    calls = []
    monkeypatch.setattr(main, "daily_in_app", lambda: False)  # a computer with a crontab (Sprint 14: else in-app)

    def fake_run(args, **kw):
        calls.append(args)
        return SimpleNamespace(stdout="Installed: Elakku searches for jobs every day from 08:00.\n", stderr="")
    monkeypatch.setattr(main.subprocess, "run", fake_run)
    r = c.post("/discovery/schedule", data={"action": "install", "back": "/"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/?msg=Installed")
    assert calls[0][0].endswith("schedule.sh") and calls[0][1] == "install"
    assert c.post("/discovery/schedule", data={"action": "rm -rf"}).status_code == 404 and len(calls) == 1


def test_online_only_a_missing_run_is_reported(monkeypatch):
    monkeypatch.setattr(main, "HOSTED", True)
    monkeypatch.setattr(main, "schedule_status", lambda: (_ for _ in ()).throw(AssertionError("no crontab online")))
    assert main.search_health(run(3), NOW) is None
    missing = main.search_health(run(50), NOW)
    assert missing["schedule"] == "online" and missing["stale"]
