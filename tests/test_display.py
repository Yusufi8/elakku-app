"""What people see: plain status words, the five-stage board, short salaries, the next step, and the phone pages."""
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import display, main
from app.db import Base, Job


def job(**kw):
    base = dict(id=1, title="Odoo Developer", company="Acme", status="Discovered", location="Pune", work_arrangement="unknown",
                salary_text="", salary_currency="", salary_min_annual=None, salary_max_annual=None, applied_date=None,
                follow_up_date=None, cv_versions=[], interview_dates="")
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.mark.parametrize("text, cur, lo, hi, expected", [
    ("30,000.00 - 70,000.00 per month", "", 360000, 840000, "₹30k–70k / month"),
    ("3,60,000 - 4,80,000 per year", "", 360000, 480000, "₹3.6L–4.8L / yr"),
    ("€27,000 – €37,000", "EUR", 27000, 37000, "€27k–37k / yr"),
    ("₹4L - ₹7L / yr", "", None, None, "₹4L - ₹7L / yr"),
    ("", "", None, None, ""),
])
def test_salary_reads_short(text, cur, lo, hi, expected):
    assert display.salary(job(salary_text=text, salary_currency=cur, salary_min_annual=lo, salary_max_annual=hi)) == expected


def test_place_leaves_out_what_is_unknown():
    assert display.place(job()) == "Pune"
    assert display.place(job(location="", work_arrangement="remote")) == "Remote"


def test_board_has_five_stages_and_skips_new_and_unseen_passes():
    jobs = [job(id=1, status="Discovered"), job(id=2, status="Shortlisted"), job(id=3, status="Applied"),
            job(id=4, status="Interview Scheduled"), job(id=5, status="Offer Received"), job(id=6, status="Rejected"),
            job(id=7, status="Not Interested"), job(id=8, status="Not Interested", applied_date=date.today())]
    cols = display.board(jobs)
    assert list(cols) == ["saved", "applied", "interview", "offer", "closed"]
    assert {k: [j.id for j in c["jobs"]] for k, c in cols.items()} == {
        "saved": [2], "applied": [3], "interview": [4], "offer": [5], "closed": [6, 8]}


def test_every_status_has_a_plain_word():
    from app.db import STATUSES
    assert all(display.label(s) and display.label(s) != "Awaiting Review" for s in STATUSES)


def test_next_step_follows_the_journey():
    today = date(2026, 11, 19)
    v = SimpleNamespace(id=9)
    assert display.next_action(job(), today=today)["tab"] == "cv"
    assert display.next_action(job(status="Awaiting Review"), v, today=today)["href"] == "/jobs/1/approve"  # the CV and what Elakku sends, on one screen
    assert display.next_action(job(status="Approved"), v, v, today=today)["tab"] == "apply"
    due = job(status="Applied", applied_date=today - timedelta(days=8), follow_up_date=today)
    assert display.next_action(due, v, v, today=today)["text"] == "Follow up today"
    waiting = display.next_action(job(status="Applied", applied_date=None), v, v, today=today)
    assert waiting["text"] == "Wait for a reply" and waiting["why"] == "You've applied."
    assert display.next_action(job(status="Interview Scheduled"), today=today)["href"] == "/jobs/1/prep"
    assert display.next_action(job(status="Rejected"), today=today)["do"] == ""


# --- pages --------------------------------------------------------------------------------------------------

@pytest.fixture
def client():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    db.add_all([Job(id=1, title="Odoo Developer", company="Acme", status="Discovered", score=80, description=""),
                Job(id=2, title="ERP Analyst", company="Beta", status="Applied", score=60, description="",
                    applied_date=date.today())])
    db.commit()

    def get_db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    main.app.dependency_overrides[main.get_db] = get_db
    yield TestClient(main.app, client=("127.0.0.1", 50000)), Session
    main.app.dependency_overrides.clear()


def test_save_from_the_list_goes_back_to_the_list(client):
    c, Session = client
    r = c.post("/jobs/1/status", data={"status": "Shortlisted", "back": "/jobs?status=new"}, follow_redirects=False)
    assert r.headers["location"] == "/jobs?status=new"
    assert Session().get(Job, 1).status == "Shortlisted"
    # Never back to another site.
    r = c.post("/jobs/1/status", data={"status": "Shortlisted", "back": "//evil.example"}, follow_redirects=False)
    assert r.headers["location"] == "/"


def test_not_for_me_hides_the_job_from_the_list(client):
    c, Session = client
    c.post("/jobs/1/status", data={"status": "Not Interested", "reason": "location", "back": "/jobs"})
    page = c.get("/jobs").text
    assert "Odoo Developer" not in page and "Not for me (1)" in page
    assert "Odoo Developer" in c.get("/jobs?status=Not+Interested").text


def test_board_opens_on_a_stage_with_jobs(client):
    c, _ = client
    page = c.get("/tracker").text
    assert 'class="column current ' in page and 'id="applied"' in page
    assert 'id="saved"' not in page  # jobs not sent yet wait under Approve, not on the board


def test_phone_pages(client):
    c, _ = client
    assert "Your devices" in c.get("/more").text
    page = c.get("/jobs/1").text
    assert 'class="tabbar"' in page and 'data-default="cv"' in page and "Create CV" in page
    sw = c.get("/sw.js")
    assert sw.status_code == 200 and "offline.html" in sw.text
    assert c.get("/static/manifest.webmanifest").status_code == 200
