"""Keeping the queue worth your time: closed postings checked again before you're asked, blocked jobs out of the
morning queue, fresh jobs first with an afternoon quick look, honest words about what approving sends, and the people
you know at each company (LinkedIn's Connections.csv, never LinkedIn itself)."""
import copy
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import discover, main, morning, network, services, settings, tgui
from app.db import CVVersion, DiscoveryRun, Job
from app.quality import job_quality
from tests.test_morning import DESCRIPTION, add, db  # noqa: F401  (the morning tests' database)
from tests.test_resume import PROFILE


def with_cv(db, job, status="Awaiting Review"):
    v = CVVersion(job=job, version=1, base_key="developer", folder="x", files_json="{}", package_json="{}", status=status)
    db.add(v)
    job.status = status
    db.commit()
    return v


def test_closed_and_blocked_jobs_leave_the_morning_queue(db):
    ok, closed, blocked = add(db, "Odoo Developer", 80), add(db, "Odoo Consultant", 85), add(db, "ERP Consultant", 90, "Skip (blocked)")
    for j in (ok, closed, blocked):
        with_cv(db, j)
    closed.verify_state = "expired"
    db.commit()
    assert morning.waiting(db) == [ok]


def test_the_morning_message_says_what_approving_sends(db):
    job = add(db, "Odoo Developer", 80)
    with_cv(db, job)
    settings.save(auto_email=0)
    assert "Nothing is sent to employers" in morning.message([job])[1]
    settings.save(auto_email=1)
    text = morning.message([job])[1]
    assert "Nothing is sent" not in text and "sent as soon as you approve" in text


def test_waiting_postings_are_read_again_before_you_are_asked(db, monkeypatch):
    now = datetime(2026, 12, 12, 8)
    stale, fresh_, gone, flaky = (add(db, t, s, status="Verified", verify_state="active") for t, s in
                                  (("Odoo Developer", 80), ("Odoo Consultant", 82), ("Python Developer", 84), ("ERP Developer", 86)))
    for j in (stale, fresh_, gone, flaky):
        with_cv(db, j)
        j.last_verified = now - timedelta(days=5)
    fresh_.last_verified = now - timedelta(days=1)
    db.commit()
    read = []

    def fake_verify(db, job):
        read.append(job.title)
        job.verify_state, job.verify_note = {"Python Developer": ("expired", "Page says the job is closed."),
                                             "ERP Developer": ("unverifiable", "HTTP 503")}.get(job.title, ("active", "HTTP 200"))
        job.last_verified = now
        db.commit()
    monkeypatch.setattr(services, "verify_link", fake_verify)
    closed = morning.recheck(db, now=now)
    assert closed == [gone] and "Odoo Consultant" not in read  # checked yesterday: left alone
    assert flaky.verify_state == "active" and "HTTP 503" in flaky.verify_note  # one bad day doesn't close it
    assert gone not in morning.waiting(db)
    assert "Closed since: Python Developer at Python Developer Co" in morning.closed_note(closed)


def test_fresh_jobs_count_for_more():
    today = date(2026, 12, 12)
    job = SimpleNamespace(verify_state="active", posted_date=today - timedelta(days=1), repost_count=0, source="Greenhouse",
                          notes="", description=DESCRIPTION, company="Acme", created_at=None)
    q = job_quality(job, today)
    assert any("apply early" in g for g in q.good)
    older = job_quality(SimpleNamespace(**{**vars(job), "posted_date": today - timedelta(days=10)}), today)
    assert q.points > older.points
    found = job_quality(SimpleNamespace(**{**vars(job), "posted_date": None, "created_at": datetime(2026, 12, 11, 9)}), today)
    assert any("found in the last two days" in g for g in found.good)


def test_the_afternoon_quick_look_is_once_a_day_after_the_full_search():
    at = datetime(2026, 12, 12, 16)
    full = SimpleNamespace(started_at=datetime(2026, 12, 12, 8), status="done", trigger="schedule")
    assert discover.is_quick_due(at, [full])
    assert not discover.is_quick_due(at.replace(hour=11), [full])  # too early
    assert not discover.is_quick_due(at, [])  # the full search comes first
    assert not discover.is_quick_due(at, [full, SimpleNamespace(started_at=at.replace(hour=15), status="done", trigger="quick")])


def test_the_quick_look_makes_cvs_only_for_strong_new_jobs(db):
    since = datetime.now() - timedelta(minutes=5)
    old_strong = add(db, "Odoo Lead Developer", 90, "Strong apply", status="Verified")
    old_strong.created_at = since - timedelta(days=2)
    strong = add(db, "Odoo Developer", 88, "Strong apply", status="Verified")
    plain = add(db, "Odoo Consultant", 64, status="Verified")
    db.commit()
    made = morning.fresh(db, since)
    assert made == [strong] and not plain.cv_versions and not old_strong.cv_versions


def test_the_quick_look_reads_only_the_fast_sources(monkeypatch):
    from app.db import SessionLocal
    s = SessionLocal()
    run = DiscoveryRun(trigger="quick", status="done", added=0, log="", stats_json="{}")
    s.add(run)
    s.commit()
    asked = {}
    monkeypatch.setattr(discover, "sync_email", lambda: "")
    monkeypatch.setattr(discover, "run_discovery", lambda trigger, only=None: asked.update(trigger=trigger, only=only) or run.id)
    monkeypatch.setattr(morning, "fresh", lambda db, since: [])
    assert discover.quick(s) == 0
    assert asked["trigger"] == "quick" and "odoo_partners" not in asked["only"] and "jooble" in asked["only"]


def test_the_quick_look_weighs_every_job_since_the_morning_search(monkeypatch):
    """Email alerts read after the morning's CVs were made (by the hourly checks, or by the quick look itself) are
    weighed too, even when the quick look's own search finds nothing new (decision 121)."""
    from app.db import SessionLocal
    s = SessionLocal()
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    if datetime.now() - today < timedelta(minutes=10):
        pytest.skip("just after midnight: no room for a morning before now")
    end = datetime.now()  # the latest search in the shared test database, whatever other tests added today
    morning_run = DiscoveryRun(trigger="schedule", status="done", started_at=end - timedelta(minutes=4),
                               finished_at=end, added=3, log="", stats_json="{}")
    older = DiscoveryRun(trigger="manual", status="done", started_at=end - timedelta(minutes=8),
                         finished_at=end - timedelta(minutes=6), added=1, log="", stats_json="{}")
    look = DiscoveryRun(trigger="quick", status="done", added=0, log="", stats_json="{}")
    s.add_all([morning_run, older, look])
    s.commit()
    assert discover.morning_done_at(s) == end  # the latest full search, not the quick look
    order, seen = [], {}
    monkeypatch.setattr(discover, "sync_email", lambda: order.append("email") or "")
    monkeypatch.setattr(discover, "run_discovery", lambda trigger, only=None: order.append("search") or look.id)
    monkeypatch.setattr(morning, "fresh", lambda db, since: seen.update(since=since) or [])
    discover.quick(s)
    assert order == ["email", "search"] and seen["since"] == end  # asked although the search added nothing


def test_the_quick_look_says_which_source_failed(monkeypatch, capsys):
    """Decision 136: on 30 Dec quick look #47 recorded "shine: FAILED (SourceDown …)" but printed only its summary, so
    the online log showed no warning (the morning search prints its whole record)."""
    from app.db import SessionLocal
    from app.hosted import jobs as hosted_jobs
    s = SessionLocal()
    look = DiscoveryRun(trigger="quick", status="done", added=0, stats_json="{}",
                        log="shine: FAILED (SourceDown: all 6 page(s) failed, the last with HTTP 403 for "
                            "https://www.shine.com/job-search/odoo-jobs)\ncutshort: 30 listings in 0s")
    s.add(look)
    s.commit()
    monkeypatch.setattr(discover, "sync_email", lambda: "")
    monkeypatch.setattr(discover, "run_discovery", lambda trigger, only=None: look.id)
    monkeypatch.setattr(morning, "fresh", lambda db, since: [])
    discover.quick(s)
    out = capsys.readouterr().out
    assert "shine: FAILED (SourceDown" in out and "cutshort: 30 listings" not in out  # only the failures
    hosted_jobs.report(1, out)
    assert "Daily search for #1: shine failed: SourceDown: all 6 page(s) failed" in capsys.readouterr().out


def test_with_no_full_search_today_the_quick_look_counts_from_now():
    at = datetime(2026, 12, 30, 16)
    s = SimpleNamespace(query=lambda m: SimpleNamespace(filter=lambda *a: SimpleNamespace(all=lambda: [
        SimpleNamespace(trigger="schedule", status="failed", finished_at=at.replace(hour=9)),
        SimpleNamespace(trigger="quick", status="done", finished_at=at.replace(hour=15))])))
    assert discover.morning_done_at(s, at) == at


CSV = """Notes:
"When exporting your connection data, you may notice that some of the email addresses are missing."

First Name,Last Name,URL,Email Address,Company,Position,Connected On
Priya,Raman,https://www.linkedin.com/in/priya,priya@example.com,Browseinfo Pvt Ltd,Talent Acquisition,01 Mar 2025
Arun,K,https://www.linkedin.com/in/arun,,Browseinfo,Odoo Developer,02 Mar 2025
Meena,S,https://www.linkedin.com/in/meena,,Tata Consultancy Services,Engineer,03 Mar 2025
Ravi,M,,,,,04 Mar 2025
"""


def test_connections_file_is_read_without_email_addresses():
    people = network.parse_csv(CSV)
    assert [p["name"] for p in people] == ["Priya Raman", "Arun K", "Meena S"]  # no company: of no use here
    assert all("email" not in p and "priya@" not in str(p) for p in people)
    with pytest.raises(ValueError, match="Connections.csv"):
        network.parse_csv("name,company\nA,B\n")


def test_same_company_allows_for_pvt_ltd_but_not_lookalikes():
    assert network.same_company("Browseinfo Pvt Ltd", "BrowseInfo")
    assert network.same_company("Captivea Software Private Limited", "Captivea")
    assert not network.same_company("Tata Consultancy Services", "Tata Motors")
    assert not network.same_company("Ace", "Acer Technologies")
    assert not network.same_company("", "Acme")


def test_who_you_know_and_where_you_worked():
    people = network.parse_csv(CSV)
    job = SimpleNamespace(id=1, company="BrowseInfo Software", status="Verified", score=80)
    found = network.people_at(job.company, people)
    assert [p["name"] for p in found] == ["Priya Raman", "Arun K"]  # the recruiter first
    assert "You know 2 people there: Priya Raman (Talent Acquisition), Arun K (Odoo Developer)" in network.hint(job, {}, people)
    profile = {"employment": [{"company": "Browseinfo Pvt. Ltd."}]}
    assert "You worked at BrowseInfo Software before" in network.hint(job, profile, [])
    assert network.hint(SimpleNamespace(company="Nobody Inc"), {}, people) == ""
    other = SimpleNamespace(id=2, company="Browseinfo", status="Applied", applied_date=date(2026, 12, 1))
    assert network.applied_there(job, [job, other]) == [other]


def test_people_you_know_page_and_job_page(monkeypatch, tmp_path):
    monkeypatch.setattr(network, "FILE", tmp_path / "connections.json")
    monkeypatch.setattr(main, "load_profile", lambda: copy.deepcopy(PROFILE))
    c = TestClient(main.app, client=("127.0.0.1", 50000))
    r = c.get("/network")
    assert r.status_code == 200 and "Get a copy of your data" in r.text
    r = c.post("/network", files={"file": ("Connections.csv", CSV.encode(), "text/csv")}, follow_redirects=False)
    assert r.status_code == 303 and "Saved%203%20connections" in r.headers["location"]
    assert len(network.load()) == 3
    r = c.post("/network", files={"file": ("x.csv", b"a,b\n1,2\n", "text/csv")}, follow_redirects=False)
    assert "error=" in r.headers["location"] and len(network.load()) == 3  # a wrong file keeps the old list
    from app.db import SessionLocal
    s = SessionLocal()
    job = Job(title="Odoo Developer", company="Browseinfo", description=DESCRIPTION, status="Verified", score=80)
    s.add(job)
    s.commit()
    r = c.get(f"/jobs/{job.id}")
    assert r.status_code == 200 and "You know 2 people at Browseinfo" in r.text and "Add to ask" in r.text
    assert "Browseinfo" in c.get("/network").text
    r = c.post("/network", data={"forget": "1"}, follow_redirects=False)
    assert r.status_code == 303 and network.load() == []


def test_telegram_card_says_who_you_know(monkeypatch, tmp_path):
    monkeypatch.setattr(network, "FILE", tmp_path / "connections.json")
    network.save(network.parse_csv(CSV))
    monkeypatch.setattr(tgui, "_profile", lambda: PROFILE)
    job = SimpleNamespace(id=3, title="Odoo Developer", company="Browseinfo", location="Chennai", score=80, cv_versions=[],
                          apply_url="", job_url="", description=DESCRIPTION, score_json="{}", recommendation="Apply")
    monkeypatch.setattr("app.swipe._why", lambda job: {"have": [], "missing": [], "blockers": []})
    assert "🤝 You know 2 people there" in tgui.card(job)["text"]


def test_the_connections_list_never_touches_the_settings_file(monkeypatch, tmp_path):
    from app.connectors import gmail
    assert network.FILE != gmail.SETTINGS  # forgetting your connections must not delete your Gmail settings
    monkeypatch.setattr(network, "FILE", tmp_path / "x.json")
    network.FILE.write_text('{"email": "a@b.c"}')
    assert network.load() == []  # anything that isn't a list of people is ignored
