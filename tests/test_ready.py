"""Ready to send: approved jobs only, the right last step for email and form jobs, and back to the list after."""
import json
from pathlib import Path

from app import main, mailer, ready
from app.db import CVVersion, Job
from tests.test_display import client  # noqa: F401  (shared app + in-memory database)
from tests.test_letters import PROFILE

FILES = json.dumps({"cv_1page_pdf": "jobs/1/v1/yk-cv-1page.pdf", "cv_2page_pdf": "jobs/1/v1/yk-cv-2page.pdf"})


def add_jobs(Session):
    s = Session()
    s.add_all([
        Job(id=61, title="Odoo Developer", company="Mail Co", status="Approved", score=80,
            description="Send your CV to jobs@mailco.example", job_url=""),
        Job(id=62, title="Odoo Consultant", company="Form Co", status="Approved", score=90,
            description="Apply on our site.", job_url="https://www.linkedin.com/jobs/view/62"),
        Job(id=63, title="Odoo Analyst", company="Draft Co", status="Awaiting Review", score=95, description="x"),
    ])
    for vid, jid, st in ((601, 61, "Approved"), (602, 62, "Approved"), (603, 63, "Awaiting Review")):
        s.add(CVVersion(id=vid, job_id=jid, version=1, base_key="developer", status=st, folder="x", files_json=FILES))
    s.commit()
    return s


def fake_draft(job, profile):
    return {"to": "jobs@mailco.example", "subject": "Application: Odoo Developer", "files": [Path("yk-cv-2page.pdf")],
            "body": "Dear team,\n[ADD: one line on why Mail Co.]\nKind regards", "blockers": []}


def test_only_approved_jobs_best_first(client, monkeypatch):  # noqa: F811
    _, Session = client
    monkeypatch.setattr(mailer, "draft", fake_draft)
    s = add_jobs(Session)
    rows = ready.ready_jobs(s.query(Job).all(), PROFILE)
    assert [r["job"].id for r in rows] == [62, 61]  # the one still awaiting review isn't ready
    form, email = rows
    assert form["kind"] == "form" and form["key"] == "linkedin" and form["link"].endswith("/62")
    assert email["kind"] == "email" and email["email"]["to"] == "jobs@mailco.example" and email["email"]["needs_line"]
    assert email["files"]["cv2"].endswith("2page.pdf")


def test_page_without_email_sending_set_up(client, monkeypatch):  # noqa: F811
    c, Session = client
    monkeypatch.setattr(main, "load_profile", lambda: PROFILE)
    monkeypatch.setattr(mailer, "draft", fake_draft)
    monkeypatch.setattr(mailer, "ready", lambda: False)
    add_jobs(Session)
    html = c.get("/ready").text
    assert "Open email draft" in html and "I sent it" in html and "mailto:jobs%40mailco.example" in html
    assert "Open the application form" in html and 'href="https://www.linkedin.com/jobs/view/62"' in html
    to_approve, ready = html.split('id="send"')
    assert "Odoo Analyst" in to_approve and "Odoo Analyst" not in ready  # its CV still waits for your OK


def test_page_with_email_sending_shows_send(client, monkeypatch):  # noqa: F811
    c, Session = client
    monkeypatch.setattr(main, "load_profile", lambda: PROFILE)
    monkeypatch.setattr(mailer, "draft", fake_draft)
    monkeypatch.setattr(mailer, "ready", lambda: True)
    add_jobs(Session)
    html = c.get("/ready").text
    assert "Send from my Gmail" in html and 'action="/jobs/61/send"' in html and "Replace the <code>[ADD: …]</code> line" in html


def test_applied_and_send_come_back_to_the_list(client, monkeypatch):  # noqa: F811
    c, Session = client
    add_jobs(Session)
    r = c.post("/jobs/62/applied", data={"channel": "linkedin", "back": "/ready", "cv_version": "v1"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/ready?msg=Marked")
    j = Session().get(Job, 62)
    assert j.status == "Applied" and j.apply_channel == "linkedin" and j.follow_up_date

    monkeypatch.setattr(mailer, "ready", lambda: False)
    r = c.post("/jobs/61/send", data={"to": "jobs@mailco.example", "body": "Hello", "back": "/ready"}, follow_redirects=False)
    assert r.headers["location"].startswith("/ready?msg=Not%20sent") and Session().get(Job, 61).status == "Approved"
    r = c.post("/jobs/61/applied", data={"channel": "email", "back": "https://evil.example/"}, follow_redirects=False)
    assert not r.headers["location"].startswith("https://evil.example")  # only pages of Elakku itself


def test_what_may_stop_an_application_is_shown_before_sending(client, monkeypatch):  # noqa: F811
    c, Session = client
    monkeypatch.setattr(main, "load_profile", lambda: PROFILE)
    monkeypatch.setattr(mailer, "draft", fake_draft)
    monkeypatch.setattr(mailer, "ready", lambda: False)
    s = add_jobs(Session)
    s.get(Job, 62).score_json = json.dumps({"hard_blockers": ["Needs German, which isn't among the languages in your profile."],
                                            "concerns": ["Pay is below your minimum."]})
    s.commit()
    html = c.get("/ready").text
    assert "Likely to stop it:</b> Needs German" in html and "Check first:</b> Pay is below your minimum." in html
