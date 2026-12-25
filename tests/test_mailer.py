"""Applying by email from your own Gmail through your Google Apps Script: setup, the rules, and one real send path.
No real request leaves the test: the script is faked."""
import base64
import json

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import cvdoc, mailer, packages
from app.connectors import secrets
from app.db import Base, CVVersion, Job
from app.resume import build_cv
from tests.test_resume import PROFILE

URL = "https://script.google.com/macros/s/AKfy-test_123/exec"


@pytest.fixture(autouse=True)
def private(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets, "_keyring", lambda: None)
    monkeypatch.setattr(secrets, "FALLBACK", tmp_path / "secrets.json")
    monkeypatch.setattr(mailer, "LOG", tmp_path / "sent_emails.json")
    monkeypatch.setattr(packages, "OUTPUT", tmp_path)
    from app import approve
    monkeypatch.setattr(approve, "SEEN", tmp_path / "worker_seen.txt")  # no laptop seen, unless a test says so
    monkeypatch.setattr(approve, "TASKS", tmp_path / "worker_tasks.json")


class FakeScript:
    def __init__(self, answer=None):
        self.answer, self.calls = answer or {"ok": True, "from": "me@gmail.com"}, []

    def __call__(self, url, json=None, timeout=None, follow_redirects=None):
        self.calls.append({"url": url, **json})
        if json.get("secret") != mailer.secret():
            return httpx.Response(200, json={"ok": False, "error": "wrong secret"})
        return httpx.Response(200, json=self.answer)


def test_the_script_carries_your_secret_and_the_daily_limit():
    text = mailer.script_text()
    assert f"const SECRET = '{mailer.secret()}';" in text and "MAX_PER_DAY = 10" in text
    assert mailer.secret() == mailer.secret()  # made once


def test_connecting_checks_the_address_and_the_script_answers(monkeypatch):
    with pytest.raises(ValueError, match="/exec"):
        mailer.connect("https://evil.example/exec")
    monkeypatch.setattr(mailer.httpx, "post", FakeScript({"ok": False, "error": "wrong secret"}))
    with pytest.raises(ValueError, match="different secret"):
        mailer.connect(URL)
    assert not mailer.ready()  # a failed test doesn't keep the address
    monkeypatch.setattr(mailer.httpx, "post", FakeScript())
    assert mailer.connect(URL) == "me@gmail.com" and mailer.ready()
    mailer.disconnect()
    assert not mailer.ready()


@pytest.fixture
def job(tmp_path):
    db = sessionmaker(bind=create_engine("sqlite://"))()
    Base.metadata.create_all(db.get_bind())
    j = Job(title="Odoo Developer", company="Acme", location="Chennai", status="Approved", score=80,
            description="Send your CV to hr@acme.in. Python, Odoo, PostgreSQL.")
    db.add(j)
    db.commit()
    doc = cvdoc.from_content(build_cv(PROFILE, "developer", 2)[0], build_cv(PROFILE, "developer", 1)[0])
    (tmp_path / "jobs").mkdir()
    (tmp_path / "jobs" / "cv-2page.pdf").write_bytes(b"%PDF-1.4 cv")
    (tmp_path / "jobs" / "letter.pdf").write_bytes(b"%PDF-1.4 letter")
    pkg = {"formats": {"2": {"tailored": {}}}, "cover_letter": "Dear team"}
    db.add(CVVersion(job=j, version=1, base_key="developer", folder="jobs", status="Approved", doc_json=json.dumps(doc),
                     package_json=json.dumps(pkg),
                     files_json=json.dumps({"cv_2page_pdf": "jobs/cv-2page.pdf", "cover_pdf": "jobs/letter.pdf"})))
    db.commit()
    return db, j


def test_an_approved_application_is_sent_once_and_the_job_marked_applied(job, monkeypatch):
    db, j = job
    script = FakeScript()
    monkeypatch.setattr(mailer.httpx, "post", script)
    with pytest.raises(ValueError, match="Set up email sending"):
        mailer.send_application(db, j, PROFILE)
    mailer.connect(URL)
    with pytest.raises(ValueError, match=r"\[ADD"):  # a line still left for you to write is never sent
        mailer.send_application(db, j, PROFILE, body="Dear team,\n[ADD: why Acme]\nAsha")
    body = "Dear Hiring Team,\nI'd like to apply for the Odoo Developer role. My CV is attached.\nAsha"
    msg = mailer.send_application(db, j, PROFILE, with_letter=True, body=body)
    sent = script.calls[-1]
    assert msg.startswith("Sent to hr@acme.in") and sent["to"] == "hr@acme.in" and "Odoo Developer" in sent["subject"]
    assert sent["body"] == body
    who = f"{PROFILE['name']} - {j.title}"  # the employer sees your name and the job, not Elakku's file names
    assert [a["name"] for a in sent["attachments"]] == [f"{who}.pdf", f"{who} - Cover letter.pdf"]
    assert base64.b64decode(sent["attachments"][0]["data"]) == b"%PDF-1.4 cv"
    assert j.status == "Applied" and j.apply_channel == "email" and j.follow_up_date
    with pytest.raises(ValueError, match="Already sent"):
        mailer.send_application(db, j, PROFILE, body=body)


def test_nothing_is_sent_without_an_approved_cv_or_with_a_gap_in_the_letter(job, monkeypatch):
    db, j = job
    monkeypatch.setattr(mailer.httpx, "post", FakeScript())
    mailer.connect(URL)
    j.cv_versions[0].status = "Awaiting Review"
    with pytest.raises(ValueError, match="Approve the CV first"):
        mailer.send_application(db, j, PROFILE)
    j.cv_versions[0].status = "Approved"
    with pytest.raises(ValueError, match=r"\[CHECK"):
        mailer.send_application(db, j, PROFILE, body="Hello [CHECK: notice period] regards")


def test_no_address_or_the_daily_limit_stops_the_send(job, monkeypatch):
    db, j = job
    monkeypatch.setattr(mailer.httpx, "post", FakeScript())
    mailer.connect(URL)
    j.description = "Apply on our website."
    with pytest.raises(ValueError, match="no email address"):
        mailer.send_application(db, j, PROFILE, body="Hello")
    monkeypatch.setattr(mailer, "sent_today", lambda: mailer.DAILY_LIMIT)
    with pytest.raises(ValueError, match="limit"):
        mailer.send_application(db, j, PROFILE, to="hr@acme.in", body="Hello")


# --- sending through the Gmail connection, the send ledger, and sending on approval --------------------------------

class FakeSMTP:
    """smtplib.SMTP_SSL stand-in: `fail` is "login", "refused" or "drop" (the connection dies while sending)."""
    sent, fail = [], ""

    def __init__(self, host, port, timeout=None):
        assert (host, port) == ("smtp.gmail.com", 465)

    def login(self, user, password):
        if FakeSMTP.fail == "login":
            raise mailer.smtplib.SMTPAuthenticationError(535, b"bad")
        self.user = user

    def send_message(self, msg):
        if FakeSMTP.fail == "refused":
            raise mailer.smtplib.SMTPRecipientsRefused({msg["To"]: (550, b"no")})
        if FakeSMTP.fail == "drop":
            raise ConnectionResetError("dropped")
        FakeSMTP.sent.append(msg)

    def quit(self):
        pass


@pytest.fixture
def gmail(monkeypatch):
    FakeSMTP.sent, FakeSMTP.fail = [], ""
    monkeypatch.setattr(mailer, "_gmail_login", lambda: ("me@gmail.com", "app-pass"))
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", FakeSMTP)
    return FakeSMTP


def ledger():
    return json.loads(mailer.LOG.read_text())


def test_the_gmail_connection_sends_and_the_ledger_records_it(job, gmail):
    db, j = job
    assert mailer.how() == "gmail" and mailer.ready()
    msg = mailer.send_application(db, j, PROFILE)
    assert msg.startswith("Sent to hr@acme.in") and j.status == "Applied"
    m = gmail.sent[0]
    assert m["To"] == "hr@acme.in" and "me@gmail.com" in m["From"] and PROFILE["name"] in m["From"]
    assert [p.get_filename() for p in m.iter_attachments()] == [f"{PROFILE['name']} - {j.title}.pdf"]
    (entry,) = ledger()
    assert entry["status"] == "sent" and entry["via"] == "gmail" and entry["message_id"] == m["Message-ID"]


def test_a_send_that_failed_can_be_sent_again_but_an_uncertain_one_never_by_itself(job, gmail):
    db, j = job
    gmail.fail = "login"
    with pytest.raises(ValueError, match="Nothing was sent"):
        mailer.send_application(db, j, PROFILE)
    gmail.fail = "refused"
    with pytest.raises(ValueError, match="refused"):
        mailer.send_application(db, j, PROFILE)
    assert [e["status"] for e in ledger()] == ["failed", "failed"] and mailer.sent_today() == 0 and j.status == "Approved"
    gmail.fail = "drop"
    with pytest.raises(ValueError, match="Sent folder"):
        mailer.send_application(db, j, PROFILE)
    assert ledger()[-1]["status"] == "uncertain" and j.status == "Approved"
    gmail.fail = ""
    with pytest.raises(ValueError, match="may not have gone out"):  # never twice by accident
        mailer.send_application(db, j, PROFILE)
    assert not gmail.sent


def test_online_the_gmail_connection_doesnt_send(monkeypatch):
    monkeypatch.setattr(mailer, "HOSTED", True)
    assert mailer._gmail_login() is None and mailer.how() == ""


def test_approving_sends_only_when_you_turned_it_on_and_nothing_stops_it(job, gmail, tmp_path, monkeypatch):
    from app import settings
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")
    db, j = job
    assert mailer.on_approval(db, j, PROFILE) == "" and not gmail.sent  # off until you turn it on
    settings.save(auto_email=1)
    j.score_json = json.dumps({"hard_blockers": ["Needs German, which isn't among the languages in your profile."], "concerns": []})
    assert mailer.on_approval(db, j, PROFILE).startswith("Not sent by itself: Needs German") and not gmail.sent
    j.score_json = json.dumps({"hard_blockers": [], "concerns": ["Pay is below your minimum."]})  # a check doesn't hold it up
    j.description = "Apply on our website."
    assert mailer.on_approval(db, j, PROFILE) == ""  # not an email job: the apply queue handles it
    j.description = "Send your CV to hr@acme.in."
    assert mailer.on_approval(db, j, PROFILE).startswith("Sent to hr@acme.in") and len(gmail.sent) == 1
    assert mailer.on_approval(db, j, PROFILE).startswith("Not sent: Already sent")


def test_a_reply_to_an_emailed_application_is_linked_to_its_job(job, gmail):
    from datetime import datetime
    from app.connectors import gmail as gm
    from app.db import EmailEvent
    db, j = job
    mailer.send_application(db, j, PROFILE)
    sent_id = ledger()[0]["message_id"]
    assert gm.reply_queries(30) == ["from:(hr@acme.in) newer_than:30d"]
    reply = {"message_id": "gm:1", "sender": "Priya <hr@acme.in>", "subject": "Re: your mail", "received_at": datetime.now(),
             "text": "Thanks Asha, are you free for a call on Friday?", "replies_to": [sent_id]}
    other = {"message_id": "gm:2", "sender": "news@shop.example", "subject": "Sale", "received_at": datetime.now(),
             "text": "50% off", "replies_to": []}
    gm.process_messages(db, [reply, other], ingest=lambda raws: 0)
    ev = db.query(EmailEvent).filter_by(message_id="gm:1").one()
    assert ev.job_id == j.id and ev.suggested_status == "Recruiter Contacted" and ev.state == "pending"
    assert db.query(EmailEvent).filter_by(message_id="gm:2").one().job_id is None
    gm.accept(db, ev)
    assert j.status == "Recruiter Contacted"


def test_a_follow_up_goes_in_the_same_thread_at_most_twice(job, gmail):
    db, j = job
    assert mailer.follow_up_draft(j, PROFILE) is None  # not applied to by email from here yet
    mailer.send_application(db, j, PROFILE)
    first_id = ledger()[0]["message_id"]
    d = mailer.follow_up_draft(j, PROFILE)
    assert d["to"] == "hr@acme.in" and d["subject"].startswith("Re: Application for Odoo Developer") and not d["blockers"]
    assert "Hello Hiring Team," in d["body"] and "[ADD" not in d["body"]
    with pytest.raises(ValueError, match=r"\[ADD"):
        mailer.send_follow_up(db, j, PROFILE, body="Hello [ADD: name]")
    assert mailer.send_follow_up(db, j, PROFILE).startswith("Follow-up sent to hr@acme.in")
    reply = gmail.sent[-1]
    assert reply["In-Reply-To"] == first_id and reply["References"] == first_id and reply["Subject"] == d["subject"]
    assert not list(reply.iter_attachments()) and j.follow_ups == 1 and j.follow_up_date
    mailer.send_follow_up(db, j, PROFILE)
    assert j.follow_ups == 2 and j.follow_up_date is None
    assert mailer.follow_up_draft(j, PROFILE)["blockers"] == ["You've followed up 2 times: more rarely helps."]
    with pytest.raises(ValueError, match="2 times"):
        mailer.send_follow_up(db, j, PROFILE)
    assert [e.get("kind") for e in ledger()] == ["application", "follow_up_1", "follow_up_2"]
    assert mailer.sent_for(j.id)["kind"] == "application"  # follow-ups never count as the application


def test_proof_after_submit():
    from app import proof
    assert proof.confirmed("Thank you for applying! We'll be in touch.")
    assert proof.confirmed("Application submitted. Your application has been received by Acme.")
    assert proof.confirmed("Vielen Dank für Ihre Bewerbung")
    assert not proof.confirmed("Please fill in all required fields. Email is required.")
    assert not proof.confirmed("Odoo Developer at Acme. Apply now")


# --- when Google answers with a web page instead of the script's reply: which setting to change -------------------

import httpx as _httpx  # noqa: E402


def _page(status: int, text: str, url: str = "https://script.google.com/macros/s/abc/exec") -> _httpx.Response:
    return _httpx.Response(status, text=text, request=_httpx.Request("POST", url))


def test_google_pages_say_which_setting_to_change():
    from app import mailer
    sign_in = _page(200, "<title>Sign in</title>", "https://accounts.google.com/v3/signin/identifier?continue=x")
    assert "Who has access: Anyone" in mailer._why_not_json(sign_in)
    assert "has no doPost" in mailer._why_not_json(_page(200, "<div>Script function not found: doPost</div>"))
    assert "no web app at that address" in mailer._why_not_json(_page(404, "<title>Page not found</title>"))
    broken = mailer._why_not_json(_page(200, "<div>TypeError: Cannot read properties of undefined (reading &#39;postData&#39;)</div>"))
    assert "TypeError: Cannot read properties of undefined (reading 'postData')" in broken and "New version" in broken
    assert "code 500" in mailer._why_not_json(_page(500, "<html>oops</html>"))


def test_connect_shows_the_reason_and_keeps_nothing(monkeypatch):
    from app import mailer
    saved = {}
    monkeypatch.setattr(mailer, "get_secret", lambda k: saved.get(k, "s3cret" if k == mailer.SECRET_KEY else None))
    monkeypatch.setattr(mailer, "set_secret", lambda k, v: saved.__setitem__(k, v))
    monkeypatch.setattr(mailer, "delete_secret", lambda k: saved.pop(k, None))
    monkeypatch.setattr(mailer.httpx, "post", lambda *a, **k: _page(404, "<title>Page not found</title>"))
    try:
        mailer.connect("https://script.google.com/macros/s/AKfycbx123/exec")
        raise AssertionError("should have failed")
    except ValueError as e:
        assert "no web app at that address" in str(e)
    assert mailer.URL_KEY not in saved


def test_test_mode_sends_to_you_and_leaves_the_job_unapplied(job, gmail, monkeypatch):
    from app import settings
    db, j = job
    monkeypatch.setenv("ELAKKU_TEST_MODE", "1")
    msg = mailer.send_application(db, j, PROFILE)
    assert msg.startswith("🧪 Test mode: sent to you (me@gmail.com), not to hr@acme.in")
    m = gmail.sent[0]
    assert m["To"] == "me@gmail.com" and m["Subject"].startswith("[Test: would go to hr@acme.in] ")
    assert j.status != "Applied" and mailer.sent_for(j.id) is None  # sending it for real later still works
    monkeypatch.delenv("ELAKKU_TEST_MODE")
    assert settings.test_mode() is False
    assert mailer.send_application(db, j, PROFILE).startswith("Sent to hr@acme.in") and j.status == "Applied"


def test_the_online_version_on_a_computer_sends_with_the_connected_gmail(monkeypatch):
    from app import config
    from app.connectors import gmail
    monkeypatch.setattr(gmail, "is_connected", lambda: True)
    monkeypatch.setattr(gmail, "load_settings", lambda: {"email": "me@gmail.com"})
    monkeypatch.setattr(mailer, "get_secret", lambda name: "app-pass")
    monkeypatch.setattr(config, "HOSTED", True)
    monkeypatch.delenv("ELAKKU_LOCAL_BROWSER", raising=False)
    assert mailer._gmail_login() is None  # Render: its free plan blocks Gmail's mail port
    monkeypatch.setenv("ELAKKU_LOCAL_BROWSER", "1")
    assert mailer._gmail_login() == ("me@gmail.com", "app-pass")
