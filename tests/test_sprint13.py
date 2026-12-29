"""Sprint 13 (docs/plan-2027-01-sprint13.md): the lazy loop, for real. Search problems are seen (a source failed on
every GitHub run for 4 days, unseen), and while test mode is on, Today and Telegram say so and offer the owner's own
switch out of it."""
import html
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import ai, discovery, golive, main, morning, settings, tgui
from app.db import Base, DiscoveryRun
from app.hosted import jobs as hosted_jobs

ROOT = Path(__file__).resolve().parents[1]
GITHUB_ERROR = "FileNotFoundError: [Errno 2] No such file or directory: '/home/runner/work/_temp/elakku/shared/odoo_partners.json.3980.tmp'"


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


@pytest.fixture
def prefs(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")
    monkeypatch.delenv("ELAKKU_TEST_MODE", raising=False)
    return settings


def _run(db, hours_ago: float, log: str, trigger="schedule"):
    db.add(DiscoveryRun(trigger=trigger, status="done", started_at=datetime.now() - timedelta(hours=hours_ago), log=log))
    db.commit()


# --- the searcher's problems are seen -------------------------------------------------------------------------------

def test_a_source_failing_in_its_last_two_searches_is_named(db):
    _run(db, 72, "odoo_partners: 140 listings in 300s\nshine: 78 listings in 20s")
    _run(db, 48, f"odoo_partners: FAILED ({GITHUB_ERROR})\nshine: 75 listings in 20s")
    assert discovery.source_trouble(db) == []  # once can be a site's bad hour
    _run(db, 30, "shine: 85 listings in 21s", trigger="quick")  # a quick look skips the partner sites: no reset
    _run(db, 24, f"odoo_partners: FAILED ({GITHUB_ERROR})\nshine: 83 listings in 19s")
    (t,) = discovery.source_trouble(db)
    assert t["name"] == "Odoo partner sites" and t["why"] == "a folder or file was missing"
    assert discovery.trouble_note(db).startswith("⚠️ Odoo partner sites failed in its last 2 searches (a folder or file was missing)")
    _run(db, 1, "odoo_partners: 141 listings in 268s\nshine: 80 listings in 20s")
    assert discovery.source_trouble(db) == [] and discovery.trouble_note(db) == ""  # working again


def test_failures_in_plain_words():
    assert discovery.plain_failure("ReadTimeout: timed out") == "the site didn't answer in time"
    assert discovery.plain_failure("Blocked: 403 from odoo.com") == "the site refused automatic visits"
    assert discovery.plain_failure("HTTPStatusError: Client error '429 Too Many Requests'") == "the site answered 429"
    assert discovery.plain_failure("ValueError: bad page") == "ValueError"


def test_githubs_daily_log_shows_the_search_and_its_failed_sources(capsys, monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    out = ("2026-12-26 12:00 Search #40 done: 3 new job(s).\n"
           f"odoo_partners: FAILED ({GITHUB_ERROR})\nshine: 78 listings in 20s\n  Shine: {{'added': 3}}\n"
           "Morning queue: made the CV for 3 job(s).")
    hosted_jobs.report(1, out)
    printed = capsys.readouterr().out
    assert "Daily search for #1: 2026-12-26 12:00 Search #40 done: 3 new job(s)." in printed
    assert "Daily search for #1: Morning queue: made the CV for 3 job(s)." in printed
    out = "Gmail: {'emails': 0}\n2026-12-26 15:12 Search #40 done: 20 new job(s).\nshine: 88 listings in 8s\nAddresses: looked up 24 job(s), found 17."
    hosted_jobs.report(1, out)  # 26 Dec, live: the summary sat in the middle and only the first and last lines showed
    assert "Daily search for #1: 2026-12-26 15:12 Search #40 done: 20 new job(s)." in capsys.readouterr().out
    assert "::warning::Daily search for #1: odoo_partners failed: FileNotFoundError" in printed
    out = ("Gmail: {'emails': 2, 'jobs_added': 2}\n2026-12-29 15:23 Quick look #45 done: 0 new job(s).\nshine: 9 listings in 3s\n"
           "Quick look: CV made at once for 1 strong new job(s): #401\nAddresses: looked up 1 job(s), found 1.")
    hosted_jobs.report(1, out)  # the afternoon quick look's summary and its CVs show too (decision 121)
    quick = capsys.readouterr().out
    assert "Quick look #45 done: 0 new job(s)." in quick and "CV made at once for 1 strong new job(s): #401" in quick
    hosted_jobs.report(1, "")  # --if-due had nothing to do: said, instead of a silent "Nothing new to save."
    assert "nothing to do now (today's search already ran" in capsys.readouterr().out


def test_github_keeps_the_public_lists_between_daily_runs():
    daily = (ROOT / ".github/workflows/daily.yml").read_text()
    restore, search = daily.index("actions/cache/restore"), daily.index("python -m app.hosted fallback")
    save, remove = daily.index("actions/cache/save"), daily.index("Remove the data from this machine")
    assert restore < search < save < remove  # saved before the folder is deleted (a post step would be too late)
    assert daily.count("${{ runner.temp }}/elakku/shared") == 2


# --- going live: where each waiting CV would go ---------------------------------------------------------------------

def test_readiness_counts_where_each_waiting_cv_would_go(db, monkeypatch):
    jobs = [SimpleNamespace(id=i, status="Awaiting Review") for i in range(1, 6)]
    routes = {1: ("email", {"email": "hr@a.in", "guess": False}), 2: ("email", {"email": "jobs@b.in", "guess": True}),
              3: ("form", None), 4: ("site", None), 5: ("email", None)}
    monkeypatch.setattr(morning, "waiting", lambda db: jobs)
    monkeypatch.setattr(tgui, "how_it_goes", lambda job, look=True: (routes[job.id] if not look else pytest.fail("no network")))
    monkeypatch.setattr(tgui, "_email_to", lambda job: {1: "hr@a.in", 2: "jobs@b.in", 5: ""}[job.id])
    r = golive.readiness(db)
    assert r["total"] == 5 and r["counts"] == {"email": 1, "guess": 1, "form": 1, "yourself": 2}
    assert golive.summary(r) == ("5 CVs are ready: 1 to the company's own address, 1 to a guessed address, 1 through the "
                                 "company's form, 2 on a job site, where you apply yourself.")
    assert golive.summary({"total": 0, "parts": []}) == "No CVs are waiting right now."


@pytest.fixture
def web(prefs, monkeypatch):
    monkeypatch.setattr(ai, "_ollama_status", lambda: {"available": False, "model": ai.OLLAMA_MODEL, "message": "No AI yet."})
    monkeypatch.setattr(golive, "readiness", lambda db: {"total": 3, "counts": {}, "parts": ["2 to the company's own address", "1 through the company's form"]})
    monkeypatch.setattr(main, "is_new_profile", lambda p: False)
    from app import cvimport
    monkeypatch.setattr(cvimport, "load_draft", lambda: None)
    return TestClient(main.app, client=("127.0.0.1", 50000))


def _today(web):
    from app.db import Job, SessionLocal
    db = SessionLocal()
    if not db.query(Job).count():  # Today sends a brand-new install to the welcome wizard
        db.add(Job(title="Odoo Developer", company="Acme", status="Verified", score=80))
        db.commit()
    db.close()
    r = web.get("/")
    r.page = html.unescape(r.text)
    return r


def test_today_says_test_mode_is_on_and_offers_the_owners_switch(web, prefs):
    prefs.save(test_mode=1)
    r = _today(web)
    assert r.status_code == 200
    assert "Test mode is on." in r.page and "3 CVs are ready: 2 to the company's own address, 1 through the company's form." in r.page
    assert "Yes, send to employers from now on" in r.text and 'name="test_mode" value="0"' in r.text
    # The switch is the owner's tap, on the usual settings form; afterwards Today says it's off.
    back = r.text.split('name="back" value="', 2)[1].split('"', 1)[0]
    done = web.post("/settings", data={"test_mode": "0", "back": back.replace("&amp;", "&")}, follow_redirects=False)
    assert done.status_code == 303 and done.headers["location"].startswith("/?msg=Test%20mode%20is%20off")
    assert not prefs.test_mode()
    r = _today(web)
    assert "Test mode is on." not in r.text


def test_today_names_a_source_that_keeps_failing(web, monkeypatch):
    monkeypatch.setattr(main, "source_trouble", lambda db: [{"name": "Odoo partner sites", "why": "a folder or file was missing"}])
    r = _today(web)
    assert "Odoo partner sites failed in its last 2 searches (a folder or file was missing)." in r.page


# --- going live in Telegram ------------------------------------------------------------------------------------------

def test_in_test_mode_the_approve_button_says_what_really_happens(prefs, monkeypatch):
    monkeypatch.setattr("app.mailer.ready", lambda: True)
    monkeypatch.setattr(tgui, "_email_to", lambda job: "hr@acme.in")
    job = SimpleNamespace(id=7)
    monkeypatch.setattr(tgui, "how_it_goes", lambda job, look=True: ("email", {"email": "hr@acme.in", "guess": False}))
    assert tgui.approve_button(job)[0].startswith("✅ Approve and email hr@acme.in")
    prefs.save(test_mode=1)
    assert tgui.approve_button(job) == ("🧪 Approve: test email to you", "oa:7")
    monkeypatch.setattr(tgui, "how_it_goes", lambda job, look=True: ("form", None))
    assert tgui.approve_button(job) == ("🧪 Approve: fill their form (not sent)", "ok:7")


def test_live_shows_where_the_cvs_would_go_and_only_the_owners_tap_turns_test_mode_off(db, prefs, monkeypatch):
    monkeypatch.setattr(golive, "readiness", lambda db: {"total": 2, "counts": {}, "parts": ["2 to the company's own address"]})
    assert tgui.test_line() == ""
    assert "You're applying for real" in tgui.live(db)[0]["text"]
    tgui.test_on()
    assert prefs.test_mode() and tgui.test_line().startswith("🧪 Test mode")
    (msg,) = tgui.live(db)
    assert "2 CVs are ready: 2 to the company's own address." in msg["text"]
    assert msg["buttons"] == [[("✅ Yes, send to employers from now on", "gl:yes")], [("🧪 Keep testing", "gl:no")]]
    assert "still testing" in tgui.on_tap(db, "gl:no")[0]["text"] and prefs.test_mode()
    assert tgui.on_tap(db, "gl:yes")[0]["text"].startswith("✅ Test mode is off.") and not prefs.test_mode()


def test_live_says_so_when_this_computer_forces_test_mode(prefs, monkeypatch):
    monkeypatch.setenv("ELAKKU_TEST_MODE", "1")
    assert "forced on" in tgui.go_live("yes")[0]["text"]


def test_the_morning_message_says_test_mode_is_on(prefs, monkeypatch):
    job = SimpleNamespace(id=3, score=85, title="Odoo Developer", company="Acme", location="Chennai",
                          cv_versions=[SimpleNamespace(id=9)])
    prefs.save(test_mode=1)
    assert "🧪 Test mode is on: approving sends the CV to you, not the employer." in morning.message([job], 1)[1]
    prefs.save(test_mode=0)
    assert "Test mode" not in morning.message([job], 1)[1]


# --- GitHub's minutes: the private repository's free minutes ran out on 26 Dec ----------------------------------------

def test_a_search_is_due_only_once_a_day_and_then_the_quick_look(db, monkeypatch):
    from app import discover
    monkeypatch.setattr(discover, "load_config", lambda: {"schedule_from_hour": 8})

    class At(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 26, 12, 0)
    monkeypatch.setattr(discover, "datetime", At)
    assert discover.due_now(db) == "due"
    db.add(DiscoveryRun(trigger="schedule", status="done", started_at=datetime(2026, 12, 26, 9, 0))); db.commit()
    assert discover.due_now(db) == "not due: today's search already ran"
    At.now = classmethod(lambda cls, tz=None: datetime(2026, 12, 26, 16, 0))
    assert discover.due_now(db) == "quick"


def test_githubs_run_asks_whether_a_search_is_due_before_anything_heavy(monkeypatch, capsys, tmp_path):
    answers = iter(["not due: today's search already ran", "due"])
    monkeypatch.setattr(hosted_jobs.store, "users", lambda: [{"id": 1, "admin": True}])
    monkeypatch.setattr(hosted_jobs, "home", lambda uid: tmp_path)
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "master_profile.json").write_text("{}")
    monkeypatch.setattr(hosted_jobs, "env_for", lambda uid: {})
    monkeypatch.setattr(hosted_jobs.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=next(answers) + "\n", stderr="", returncode=0))
    assert hosted_jobs.any_due() is False
    assert "Daily search for #1: not due: today's search already ran" in capsys.readouterr().out
    assert hosted_jobs.any_due() is True

    daily = (ROOT / ".github/workflows/daily.yml").read_text()
    due = daily.index("python -m app.hosted due")
    assert due < daily.index("python -m app.hosted handover") and due < daily.index("libreoffice-writer-nogui")
    search = daily[daily.index("- name: Search here and save to the storage"):]
    assert search.split("\n")[1].strip() == "if: steps.due.outputs.due == 'true'"  # the laptop copy pauses only for a real search


def test_the_heavy_checks_run_by_themselves_only_on_the_public_repository():
    hand = "!github.event.repository.private || github.event_name == 'workflow_dispatch'"
    anywhere = (ROOT / ".github/workflows/anywhere.yml").read_text()
    assert anywhere.count(hand) == 3  # smoke, launcher, one-line install
    android = (ROOT / ".github/workflows/android.yml").read_text()
    assert hand in android.split("\n  build:\n", 1)[1].split("\n", 1)[0]


# --- the laptop copy searches by itself until 1 January (the owner's yes, 26 Dec) ------------------------------------

@pytest.fixture
def gw(tmp_path, monkeypatch):
    from app.hosted import gateway, sync
    monkeypatch.setattr(gateway, "SEARCH_HERE_FILE", tmp_path / "search-here-until.txt")
    monkeypatch.delenv("ELAKKU_SEARCH_HERE_UNTIL", raising=False)
    monkeypatch.setattr(sync, "_state", {"signature": None, "squashed": "", "saved": ""})
    return gateway


def test_the_search_here_date_comes_from_a_file_or_the_environment(gw, monkeypatch):
    from datetime import date
    from app.hosted import sync
    monkeypatch.setattr(sync, "HOLDER", "laptop")  # the website searches whenever it's awake (decision 122)
    assert gw.search_here_until() is None and not gw.searches_here()  # a laptop copy: only with a date
    gw.SEARCH_HERE_FILE.write_text("2027-01-01\n")
    assert gw.search_here_until() == date(2027, 1, 1)
    assert gw.searches_here(today=date(2026, 12, 26)) and gw.searches_here(today=date(2027, 1, 1))
    assert not gw.searches_here(today=date(2027, 1, 2))  # stops by itself
    monkeypatch.setenv("ELAKKU_SEARCH_HERE_UNTIL", "2026-12-30")
    assert gw.search_here_until() == date(2026, 12, 30)
    monkeypatch.setenv("ELAKKU_SEARCH_HERE_UNTIL", "soon")
    assert gw.search_here_until() is None


def test_it_never_searches_while_paused_for_github_or_after_someone_took_over(gw, monkeypatch):
    from datetime import date
    from app.hosted import sync
    monkeypatch.setattr(sync, "HOLDER", "laptop")
    gw.SEARCH_HERE_FILE.write_text("2027-01-01")
    day = date(2026, 12, 27)
    assert gw.searches_here(today=day)
    sync._state.update(handed_over=1.0, blocked="github")
    assert not gw.searches_here(today=day)
    sync._state.pop("handed_over")
    sync._state["blocked"] = sync.MAIN  # the website is back: it searches there
    assert not gw.searches_here(today=day)


def test_one_search_at_a_time(gw, monkeypatch):
    started = []
    monkeypatch.setattr(gw.threading, "Thread", lambda target, name, daemon: SimpleNamespace(start=lambda: started.append(name)))
    monkeypatch.setitem(gw.SEARCH, "running", False)
    assert gw.start_search() is True and gw.SEARCH["running"]
    assert gw.start_search() is False and started == ["daily-search"]
