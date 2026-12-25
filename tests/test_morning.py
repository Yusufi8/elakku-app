"""The morning queue: CVs made by themselves after the daily search, then one tap to approve or skip each."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import morning, settings, telegram
from app.db import Base, CVVersion, Feedback, Job


DESCRIPTION = ("We are hiring an Odoo developer in Chennai to build and customise Odoo modules in Python, write "
               "reports, integrate REST APIs and support clients. 1-3 years of Odoo experience. Full-time, on-site. ") * 3


@pytest.fixture
def db(monkeypatch, tmp_path):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")

    def fake_package(db, job, base_key=None):  # the real one renders PDFs with LibreOffice
        v = CVVersion(job=job, version=len(job.cv_versions) + 1, base_key="developer", folder="x", files_json="{}",
                      package_json="{}", status="Awaiting Review")
        db.add(v)
        job.status = "Awaiting Review"
        db.commit()
        return v
    monkeypatch.setattr(morning, "generate_package", fake_package)
    yield session
    session.close()


def add(db, title, score, recommendation="Apply", **kw):
    job = Job(title=title, company=f"{title} Co", location="Chennai", description=DESCRIPTION, score=score,
              recommendation=recommendation, status=kw.pop("status", "Discovered"), **kw)
    db.add(job)
    db.commit()
    return job


def test_the_best_new_jobs_above_the_bar_get_a_cv_by_themselves(db):
    best, good, low = add(db, "Odoo Developer", 82, "Strong apply"), add(db, "Odoo Consultant", 70), add(db, "ERP Analyst", 40)
    skip_me = add(db, "Odoo Lead", 90, "Skip")
    settings.save(auto_prepare=1)
    assert morning.prepare(db) == [best]
    settings.save(auto_prepare=5)
    assert morning.prepare(db) == [good]  # best already has its CV; low is under the bar; skip_me isn't recommended
    assert [j.title for j in morning.waiting(db)] == ["Odoo Developer", "Odoo Consultant"]
    assert not low.cv_versions and not skip_me.cv_versions
    settings.save(auto_prepare=0)
    add(db, "Odoo Techno-Functional", 75)
    assert morning.prepare(db) == []  # turned off


def test_one_tap_approves_or_skips_and_approve_all_does_the_rest(db):
    jobs = [add(db, f"Odoo Developer {n}", 80 - n) for n in range(3)]
    morning.prepare(db)
    assert morning.approve(db, jobs[0]).startswith("Approved: Odoo Developer 0")
    assert jobs[0].status == "Approved" and jobs[0].cv_versions[0].status == "Approved"
    assert "nothing waiting" in morning.approve(db, jobs[0])
    assert morning.skip(db, jobs[1]) == "Skipped: Odoo Developer 1 at Odoo Developer 1 Co."
    assert jobs[1].status == "Not Interested" and jobs[1].cv_versions[0].status == "Rejected"
    assert db.query(Feedback).filter_by(job_id=jobs[1].id, kind="not_interested").count() == 1
    assert morning.approve_all(db) == [f"Approved: Odoo Developer 2 at Odoo Developer 2 Co. Ready to send: "
                                       f"{morning.LINK_URL}/jobs/{jobs[2].id}#apply"]
    assert morning.waiting(db) == []


def test_the_morning_message_has_a_tap_for_every_job(db):
    jobs = [add(db, "Odoo Developer", 81), add(db, "Odoo Consultant", 66)]
    made = morning.prepare(db)
    title, text = morning.message(morning.waiting(db), len(made))
    assert title == "Elakku: 2 new CV(s) ready to approve"
    assert f"/approve_{jobs[0].id}" in text and f"/skip_{jobs[1].id}" in text and "/approve_all" in text
    assert text.index("Odoo Developer") < text.index("Odoo Consultant") and "Nothing is sent to employers" in text
    assert morning.message([]) == ("", "")


def test_telegram_commands_run_the_queue(db):
    a, b = add(db, "Odoo Developer", 81), add(db, "Odoo Consultant", 66)
    assert telegram.queue_command(db, "/queue") == "No CV is waiting for your OK."
    morning.prepare(db)
    assert f"/approve_{a.id}" in telegram.queue_command(db, "/queue")
    assert telegram.queue_command(db, f"/skip_{b.id}").startswith("Skipped")
    assert telegram.queue_command(db, "/approve_all").startswith("Approved: Odoo Developer")
    assert telegram.queue_command(db, "/approve_99999") == "That job isn't in Elakku any more."


def test_the_daily_search_makes_the_cvs_then_sends_one_message(monkeypatch):
    from types import SimpleNamespace
    from app import discover
    from app.db import DiscoveryRun, SessionLocal
    s = SessionLocal()
    run = DiscoveryRun(trigger="schedule", status="done", added=3, log="", stats_json="{}")
    s.add(run)
    s.commit()
    job = SimpleNamespace(id=7, score=81, title="Odoo Developer", company="Acme", location="Chennai",
                          cv_versions=[SimpleNamespace(id=12)])
    sent = []
    monkeypatch.setattr(discover, "backup", lambda: None)
    monkeypatch.setattr(discover, "sync_email", lambda: "")
    monkeypatch.setattr(discover, "run_discovery", lambda trigger: run.id)
    monkeypatch.setattr(morning, "recheck", lambda db: [])  # its own tests: test_funnel.py
    monkeypatch.setattr(morning, "prepare", lambda db: [job])
    monkeypatch.setattr(morning, "waiting", lambda db: [job])
    monkeypatch.setattr(morning, "tailor", lambda db: [])  # the AI step has its own tests (test_autotailor.py)
    monkeypatch.setattr(discover, "notify", lambda title, body: sent.append((title, body)))
    assert discover.main([]) == 0
    assert sent == [morning.message([job], 1)] and "/approve_7" in sent[0][1]
