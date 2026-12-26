"""The lazy way to apply from Telegram: the CV as pictures to read in the chat (no download), one button that approves
and sends, files named for you and the job, and company forms filled by the online version run on your own computer."""
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import cvpics, tgui
from app.db import Base, CVVersion, Job
from tests.test_letters import PROFILE


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def _pdf(path, pages=2):
    from weasyprint import HTML
    path.parent.mkdir(parents=True, exist_ok=True)
    HTML(string="".join(f"<h1 style='page-break-after:always'>Page {i}</h1>" for i in range(pages))).write_pdf(path)
    return path


def _job(db, status="Awaiting Review", **kw):
    from app.packages import output_path
    j = Job(title=kw.pop("title", "Senior Odoo Developer"), company="Acme", status="Discovered", score=82,
            description="Python and Odoo ORM. Send your CV to hr@acme.in", **kw)
    db.add(j)
    db.commit()
    files = {"cv_1page_pdf": f"jobs/{j.id}/v1/a-cv-1page.pdf", "cv_2page_pdf": f"jobs/{j.id}/v1/a-cv-2page.pdf"}
    _pdf(output_path(files["cv_1page_pdf"]), 1)
    _pdf(output_path(files["cv_2page_pdf"]), 2)
    db.add(CVVersion(job=j, version=1, base_key="developer", folder=f"jobs/{j.id}/v1", status=status,
                     files_json=json.dumps(files)))
    db.commit()
    db.refresh(j)
    return j


@pytest.fixture
def bot(monkeypatch, tmp_path):
    monkeypatch.setattr(tgui, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(tgui, "_profile", lambda: PROFILE)
    monkeypatch.setattr("app.cvmatch.match", lambda v, job, profile: None)
    monkeypatch.setattr("app.cvcheck.recruiter", lambda v, profile: None)
    monkeypatch.setattr("app.mailer.ready", lambda: True)


def test_pdf_pages_become_pictures_once(tmp_path):
    pdf = _pdf(tmp_path / "x-cv-2page.pdf", 2)
    pics = cvpics.pages(pdf)
    assert [p.name for p in pics] == ["x-cv-2page.p1.jpg", "x-cv-2page.p2.jpg"]
    assert pics[0].read_bytes()[:3] == b"\xff\xd8\xff"  # JPEG
    made = pics[0].stat().st_mtime_ns
    assert cvpics.pages(pdf) == pics and pics[0].stat().st_mtime_ns == made  # kept, not made again
    assert cvpics.pages(tmp_path / "missing.pdf") == []
    (tmp_path / "bad.pdf").write_bytes(b"not a pdf")
    assert cvpics.pages(tmp_path / "bad.pdf") == []  # the chat sends the file instead


def test_the_file_name_is_yours_and_the_jobs():
    assert cvpics.send_name("Asha Rao", "Senior Odoo Developer (M/F) - Chennai") == "Asha Rao - Senior Odoo Developer.pdf"
    assert cvpics.send_name("Asha K.", "ERP / Odoo Consultant <Remote>", what="Cover letter").endswith("Cover letter.pdf")
    assert "/" not in cvpics.send_name("A", "Odoo/Python Developer") and "<" not in cvpics.send_name("A", "<b>x</b>")


def test_the_cv_comes_as_pictures_with_one_button_that_approves_and_emails(db, bot):
    j = _job(db)
    out = tgui.on_tap(db, f"sv:{j.id}")
    assert [bool(m.get("photo")) for m in out] == [True, True]  # 2 pages, read in the chat
    assert out[0]["text"] == "Page 1 of 2" and "Step 2 of 3" in out[-1]["text"] and "Read it above" in out[-1]["text"]
    first = out[-1]["buttons"][0][0]
    assert first == ("✅ Approve and email hr@acme.in", f"oa:{j.id}")
    assert ("📎 The PDF file", f"pf:{j.id}") in [b for row in out[-1]["buttons"] for b in row]
    pdf = tgui.on_tap(db, f"pf:{j.id}")[0]["document"]
    assert pdf["name"] == f"{PROFILE['name']} - Senior Odoo Developer.pdf" and pdf["data"].startswith(b"%PDF")


def test_without_pictures_the_pdf_comes_instead(db, bot, monkeypatch):
    monkeypatch.setattr(cvpics, "pages", lambda pdf: [])
    j = _job(db)
    (m,) = tgui.cv_messages(j)
    assert m["document"]["name"].endswith(" - Senior Odoo Developer.pdf") and "Open the PDF" in m["text"]


def test_the_button_says_what_happens_for_each_way_of_applying(db, bot, monkeypatch):
    j = _job(db)
    # No hiring address found for it (on its own this test used to find hr@acme.in in the description and turn the job
    # site's job into an email one; it passed only when an earlier test had already noted job 1 as having none).
    monkeypatch.setattr(tgui, "_route", lambda job, look=True: None)
    monkeypatch.setattr("app.approve.method_for", lambda job, chosen="": "form")
    assert tgui.approve_button(j) == ("✅ Approve and fill their form", f"ok:{j.id}")
    monkeypatch.setattr("app.approve.method_for", lambda job, chosen="": "site")
    assert tgui.approve_button(j) == ("✅ Approve", f"ok:{j.id}")
    monkeypatch.setattr("app.approve.method_for", lambda job, chosen="": "email")
    monkeypatch.setattr("app.mailer.ready", lambda: False)  # email not set up: approve, then the next step says so
    assert tgui.approve_button(j) == ("✅ Approve", f"ok:{j.id}")


def test_one_tap_approves_and_sends(db, bot, monkeypatch):
    from app import mailer, morning
    j = _job(db)
    sent = []

    def approve(db_, job):
        job.cv_versions[0].status = "Approved"
        return f"Approved: {job.title}"

    def send(db_, job, profile, to=""):
        sent.append(to)
        job.status = "Applied"
        return f"Sent to {to}"
    monkeypatch.setattr(morning, "approve", approve)
    monkeypatch.setattr(mailer, "send_application", send)
    out = tgui.on_tap(db, f"oa:{j.id}")
    assert sent == ["hr@acme.in"] and "Applied" in out[0]["text"]


def test_one_tap_that_cant_send_still_approves_and_shows_why(db, bot, monkeypatch):
    from app import mailer, morning
    j = _job(db)
    monkeypatch.setattr(morning, "approve", lambda db_, job: "Approved: x")

    def refuse(*a, **k):
        raise ValueError("Today's limit of 20 emails is reached.")
    monkeypatch.setattr(mailer, "send_application", refuse)
    monkeypatch.setattr(tgui, "apply_step", lambda db_, job: [{"text": "step 3"}])
    out = tgui.on_tap(db, f"oa:{j.id}")
    assert out[0]["text"].startswith("Approved, but not sent yet: Today's limit") and out[1]["text"] == "step 3"
    monkeypatch.setattr(morning, "approve", lambda db_, job: "Acme: not approved. A line has no source.")
    assert tgui.on_tap(db, f"oa:{j.id}") == [{"text": "Acme: not approved. A line has no source."}]


def test_the_morning_push_brings_the_cvs_ready_to_read(db, bot, monkeypatch):
    j = _job(db)
    monkeypatch.setattr("app.chat.paused", lambda: False)
    monkeypatch.setattr("app.chat.hidden", lambda job: False)
    monkeypatch.setattr("app.morning.waiting", lambda db_: [j])
    out = tgui.review_cards(db)
    assert "Good morning" in out[0]["text"] and sum(1 for m in out if m.get("photo")) == 2
    assert out[-1]["buttons"][0][0][1] == f"oa:{j.id}"


def test_the_online_version_on_your_computer_fills_forms(monkeypatch):
    from app import autoapply
    from app.hosted import workspaces
    monkeypatch.setattr("app.config.HOSTED", True)
    monkeypatch.delenv("ELAKKU_LOCAL_BROWSER", raising=False)
    assert autoapply.available() is False  # Render: no browser
    monkeypatch.setenv("ELAKKU_LOCAL_BROWSER", "1")
    pytest.importorskip("playwright")
    assert autoapply.available() is True
    monkeypatch.delenv("ELAKKU_LOCAL_BROWSER")
    monkeypatch.setenv("ELAKKU_SYNC_HOLDER", "laptop")
    assert workspaces.env_for(987655)["ELAKKU_LOCAL_BROWSER"] == "1"
    monkeypatch.setenv("ELAKKU_SYNC_HOLDER", "server")
    assert "ELAKKU_LOCAL_BROWSER" not in workspaces.env_for(987655)


def test_forms_word_adds_the_browser(monkeypatch):
    import start
    calls = []
    monkeypatch.setattr(start, "_install", lambda: None)
    monkeypatch.setattr(start.subprocess, "check_call", lambda cmd: calls.append(cmd[2:]))
    monkeypatch.setattr(start.subprocess, "call", lambda cmd: calls.append(cmd[2:]) or 0)
    assert start.main(["forms"]) == 0
    assert calls == [["pip", "install", "--quiet", "playwright"], ["playwright", "install", "chromium"]]
