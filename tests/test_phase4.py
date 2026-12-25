"""Browser extension API, referrals, calendar links and the Telegram bot."""
import json
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from app import extension_api, main, notify, referrals, telegram
from app.db import Contact, Job
from tests.fixtures.profiles import NURSE
from tests.test_display import client  # noqa: F401  (shared app + in-memory database)
from tests.test_letters import PROFILE

EXT = {"x-elakku-extension": "1"}


@pytest.fixture
def api(client):  # noqa: F811
    c, Session = client

    def get_db():
        s = Session()
        try:
            yield s
        finally:
            s.close()

    main.app.dependency_overrides[extension_api.get_db] = get_db
    yield c, Session


# --- browser extension ----------------------------------------------------------------------------------

def test_extension_api_needs_its_header(api):
    c, _ = api
    assert c.get("/api/ping").status_code == 403
    assert c.post("/api/jobs", json={"url": "https://x", "text": "y"}).status_code == 403
    assert c.get("/api/ping", headers=EXT).json()["ok"]


def test_save_job_from_the_extension(api):
    c, Session = api
    page = {"url": "https://careers.example.com/jobs/42", "page_title": "Odoo Developer - Example Co - Chennai",
            "h1": "Odoo Developer", "text": "We need Python and Odoo. Registration fee of Rs 500 applies.", "selected": ""}
    r = c.post("/api/jobs", json=page, headers=EXT).json()
    assert r["created"] and r["title"] == "Odoo Developer" and r["company"] == "Example Co"
    assert any("scam" in w.lower() for w in r["warnings"])
    assert not c.post("/api/jobs", json=page, headers=EXT).json()["created"]  # same page again
    assert c.post("/api/jobs", json={"url": "", "text": ""}, headers=EXT).status_code == 400


def test_fill_data_and_job_match(api, monkeypatch):
    c, Session = api
    monkeypatch.setattr(extension_api, "load_profile", lambda: PROFILE)
    s = Session()
    s.add(Job(id=7, title="ERP Developer", company="Gamma", description="Python", job_url="https://jobs.gamma.in/erp-dev?utm_source=x"))
    s.commit()
    r = c.get("/api/fill", params={"url": "https://example.org/apply"}, headers=EXT).json()
    assert r["fields"]["email"] == PROFILE["contact"]["email"] and r["job"] is None
    assert r["fields"]["first_name"] + " " + r["fields"]["last_name"] == PROFILE["name"]
    r = c.get("/api/fill", params={"url": "https://jobs.gamma.in/erp-dev/apply"}, headers=EXT).json()
    assert r["job"]["id"] == 7 and "Why are you interested in this role?" in r["answers"]
    assert r["cv"] is None and "Approve a CV" in r["cv_note"]
    assert c.get("/api/cv/999", headers=EXT).status_code == 404


def test_extension_download(api):
    c, _ = api
    r = c.get("/extension.zip")
    import io
    import zipfile
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert "elakku-extension/manifest.json" in names and "elakku-extension/popup.js" in names
    manifest = json.loads(zipfile.ZipFile(io.BytesIO(r.content)).read("elakku-extension/manifest.json"))
    assert manifest["manifest_version"] == 3 and "tabs" not in manifest["permissions"]


# --- referrals ------------------------------------------------------------------------------------------

def test_referral_links_and_message():
    j = SimpleNamespace(title="Senior Staff Nurse", company="Apollo Hospitals", job_url="https://apollo.example/jobs/1",
                        apply_url="", description="ICU patient care", location="Chennai")
    links = referrals.search_links(NURSE, j)
    assert all(l["url"].startswith("https://") for l in links)
    assert any("Madurai Medical College" in l["label"] for l in links)  # alumni search from the profile
    assert "Staff+Nurse" in links[0]["url"] and "Senior" not in links[0]["url"]
    msg = referrals.message(NURSE, j)
    assert "[ADD: how you know them" in msg and "odoo" not in msg.lower() and "Apollo Hospitals" in msg
    assert len(referrals.message(NURSE, j, short=True)) <= 300


def test_contacts_and_follow_ups(api):
    c, Session = api
    c.post("/jobs/1/contacts", data={"name": "Ravi K", "link": "linkedin.com/in/ravi", "relation": "same college"})
    s = Session()
    contact = s.query(Contact).one()
    c.post(f"/contacts/{contact.id}", data={"status": "Asked"})
    s.expire_all()
    contact = s.get(Contact, contact.id)
    assert contact.status == "Asked" and contact.asked_on == date.today()
    assert referrals.due([contact]) == []
    assert referrals.due([contact], today=date.today() + timedelta(days=6)) == [contact]
    assert "Ravi K" in c.get("/jobs/1").text
    c.post(f"/contacts/{contact.id}", data={"delete": "1"})
    assert Session().query(Contact).count() == 0


# --- calendar -------------------------------------------------------------------------------------------

def test_google_calendar_links():
    url = notify.google_link("Interview: Odoo Developer at Acme", datetime(2026, 11, 20, 14, 30), "Room 3")
    q = parse_qs(urlsplit(url).query)
    assert urlsplit(url).netloc == "calendar.google.com" and q["dates"] == ["20261120T143000/20261120T153000"]
    assert parse_qs(urlsplit(notify.google_link("Follow up", date(2026, 11, 21))).query)["dates"] == ["20261121/20261122"]
    j = SimpleNamespace(id=3, title="ERP Analyst", company="Beta", interview_dates="2026-11-20 14:30, 2026-11-25",
                        recruiter_contact="", follow_up_date=date(2026, 11, 22), status="Interview Scheduled")
    assert [e["kind"] for e in notify.events(j)] == ["Interview", "Interview", "Follow up"]


def test_add_interview_moves_the_job(api):
    c, Session = api
    r = c.post("/jobs/2/interview", data={"when": "2026-12-01T11:00"}, follow_redirects=False)
    assert r.headers["location"].endswith("#track")
    j = Session().get(Job, 2)
    assert j.status == "Interview Scheduled" and "2026-12-01 11:00" in j.interview_dates
    c.post("/jobs/2/interview", data={"when": "2026-12-01T11:00"})
    assert Session().get(Job, 2).interview_dates.count("2026-12-01 11:00") == 1
    assert "Add to Google Calendar" in c.get("/jobs/2").text


# --- Telegram -------------------------------------------------------------------------------------------

def test_telegram_links_only_with_the_code_and_ignores_strangers(monkeypatch):
    sent, saved = [], []
    monkeypatch.setattr(telegram, "send", lambda chat, text, tok=None: sent.append((chat, text)) or True)
    monkeypatch.setattr(telegram, "save", lambda tg: saved.append(tg))
    tg = {"bot": "my_bot", "code": "secret-code", "chat_id": ""}
    msg = lambda chat, text: {"update_id": 1, "message": {"chat": {"id": chat}, "text": text}}
    tg = telegram.handle_update(msg(111, "/start wrong"), tg)
    assert tg["chat_id"] == "" and "private" in sent[-1][1] and "Connections" in sent[-1][1]
    tg = telegram.handle_update(msg(111, "/start"), tg)  # opened the bot directly, without the link
    assert tg["chat_id"] == "" and "/start followed by the code" in sent[-1][1] and "secret-code" not in sent[-1][1]
    tg = telegram.handle_update(msg(111, "/start secret-code"), tg)
    assert tg["chat_id"] == "111" and tg["code"] == "" and sent[-1][0] == "111"
    from app import tgui
    handled = []
    monkeypatch.setattr(tgui, "handle", lambda update: handled.append(update))
    telegram.handle_update(msg(111, "/today"), tg)  # the linked chat: buttons and steps (app/tgui.py)
    assert handled[-1]["message"]["text"] == "/today"
    telegram.handle_update(msg(999, "/today"), tg)
    assert sent[-1] == ("999", "This is a private Elakku bot.")


def test_telegram_answers(api, monkeypatch):
    c, Session = api
    monkeypatch.setattr(telegram, "SessionLocal", Session, raising=False)
    import app.db
    monkeypatch.setattr(app.db, "SessionLocal", Session)
    assert "/today" in telegram.answer("/help")
    jobs = telegram.answer("/jobs")
    assert "Odoo Developer" in jobs and "80" in jobs  # the new job scoring above the bar
    assert "This week" in telegram.answer("/today")
    monkeypatch.setattr("app.capture.from_link", lambda url: {"description": "", "note": "blocked"})
    assert "couldn't read" in telegram.answer("look https://www.linkedin.com/jobs/view/1")


def test_telegram_links_use_the_address_setting(monkeypatch):
    from app import config
    assert config.LINK_URL == "http://127.0.0.1:8000" and telegram._url("/jobs/3") == "http://127.0.0.1:8000/jobs/3"
    monkeypatch.setattr(telegram, "LINK_URL", "https://laptop.tail1234.ts.net")
    assert telegram._url("/jobs/3") == "https://laptop.tail1234.ts.net/jobs/3"


def test_daily_search_alert_links(monkeypatch):
    from app import discover, notify as notify_mod
    sent = []
    monkeypatch.setattr(notify_mod, "push", lambda title, body, click="": sent.append((body, click)))
    monkeypatch.setattr(discover.shutil, "which", lambda name: None)
    discover.notify("Elakku: 2 new job(s)", f"Best: X\nOpen {discover.LINK_URL}")
    assert sent[-1] == ("Best: X", "")  # nothing set: no link that wouldn't open on the phone
    monkeypatch.setattr(discover, "LINK_URL", "https://laptop.tail1234.ts.net")
    monkeypatch.setattr(discover, "PUBLIC_URL", "https://laptop.tail1234.ts.net")
    discover.notify("Elakku: 2 new job(s)", "Best: X\nOpen https://laptop.tail1234.ts.net")
    assert sent[-1] == ("Best: X", "https://laptop.tail1234.ts.net")


def test_fill_matches_the_right_job_and_sends_no_placeholders(api, monkeypatch):
    c, Session = api
    monkeypatch.setattr(extension_api, "load_profile", lambda: PROFILE)
    s = Session()
    s.add_all([Job(id=21, title="Accountant", company="Acme", description="Tally", job_url="https://acme.example/careers"),
               Job(id=22, title="Odoo Developer", company="Acme", description="Python, Odoo ORM",
                   job_url="https://acme.example/careers/odoo-developer", location="Dubai, UAE"),
               Job(id=23, title="Analyst", company="Acme", description="Excel", job_url="https://jobs.lever.co/acme")])
    s.commit()
    r = c.get("/api/fill", params={"url": "https://acme.example/careers/odoo-developer/apply"}, headers=EXT).json()
    assert r["job"]["id"] == 22
    assert not any("[ADD" in a or "[CHECK" in a for a in r["answers"].values())
    assert "expected_ctc" not in r["fields"]  # an Indian CTC is never sent for a job in Dubai
    r = c.get("/api/fill", params={"url": "https://jobs.lever.co/acmecorp/1234/apply"}, headers=EXT).json()
    assert r["job"] is None  # "acmecorp" is not under "acme"


# --- the laptop filling forms for the online Elakku -----------------------------------------------------------

def test_the_laptop_takes_form_work_from_the_queue(api, monkeypatch, tmp_path):
    import base64
    from app import approve, autoapply, tgui
    c, Session = api
    monkeypatch.setattr(approve, "TASKS", tmp_path / "tasks.json")
    monkeypatch.setattr(approve, "SEEN", tmp_path / "seen.txt")
    monkeypatch.setattr(approve, "PREVIEWS", tmp_path / "previews")
    monkeypatch.setattr(autoapply, "LEDGER", tmp_path / "ledger.json")
    monkeypatch.setattr(autoapply, "SHOTS", tmp_path / "form-previews")
    monkeypatch.setattr(autoapply, "OUTPUT_DIR", tmp_path)
    monkeypatch.setattr(tgui, "send", lambda *a, **k: None)
    s = Session()
    job = Job(title="Odoo Executive", company="Acme", status="Approved", apply_url="https://acme.com/careers#apply")
    s.add(job)
    s.commit()
    assert c.get("/api/worker/next", headers=EXT).json() == {"task": None}
    assert approve.laptop_on()  # it just asked
    approve.queue(job.id, "preview")
    approve.queue(job.id, "preview")  # not doubled
    assert len(approve.tasks()) == 1
    d = c.get("/api/worker/next", headers=EXT).json()
    assert d["task"]["kind"] == "preview" and d["task"]["url"] == job.apply_url and "fields" in d["fill"]
    assert c.get("/api/worker/next", headers=EXT).json() == {"task": None}  # taken: not given out twice
    shot = base64.b64encode(b"\xff\xd8\xff fake jpeg").decode()
    r = c.post("/api/worker/done", headers=EXT, json={"task_id": d["task"]["id"], "filled": [{"q": "Your name", "a": "Asha"}],
                                                       "ask": [{"q": "Pay now?", "options": []}], "blockers": [], "picture": shot})
    assert r.json()["ok"]
    p = approve.preview_for(job)
    assert p["filled"][0]["a"] == "Asha" and p["ask"][0]["q"] == "Pay now?" and p["shot"].startswith("form-previews/")
    # Submit: written to the ledger when handed out, so it's never given out again
    approve.queue(job.id, "submit", {"Pay now?": "Ask me"})
    d = c.get("/api/worker/next", headers=EXT).json()
    assert d["task"]["kind"] == "submit" and autoapply.submitted_for(job.id)["status"] == "submitting"
    approve.queue(job.id, "submit")
    assert c.get("/api/worker/next", headers=EXT).json() == {"task": None}  # already pressed once: never twice
    r = c.post("/api/worker/done", headers=EXT, json={"task_id": d["task"]["id"], "submitted": True,
                                                       "text": "Thank you — we have your enquiry.", "picture": shot})
    assert r.json()["message"].startswith("Applied")
    s.refresh(job)
    assert job.status == "Applied" and autoapply.submitted_for(job.id)["status"] == "submitted"


def test_approval_email_lists_each_job_with_its_review_link(api, monkeypatch):
    from app import mailer, morning
    c, Session = api
    s = Session()
    job = Job(title="Odoo Executive", company="Acme", status="Awaiting Review", score=80, job_url="https://www.linkedin.com/jobs/view/1")
    s.add(job)
    s.commit()
    monkeypatch.setattr(morning, "waiting", lambda db: [job])
    subject, body = mailer.approval_digest(s)
    assert subject == "Elakku: 1 application to approve"
    assert f"/jobs/{job.id}/approve" in body and "You apply on LinkedIn" in body


def test_telegram_steps_and_typed_answers(monkeypatch, tmp_path):
    from app import approve, tgui
    monkeypatch.setattr(tgui, "STATE", tmp_path / "state.json")
    job = SimpleNamespace(id=5, title="Odoo Executive", company="Acme", location="Chennai, India", score=81,
                          cv_versions=[], apply_url="https://acme.com/apply", job_url="", score_json="{}")
    c = tgui.card(job)
    assert "Step 1 of 3" in c["text"] and c["buttons"][0] == [("✅ Yes, make my CV", "cv:5")]
    preview = {"url": job.apply_url, "filled": [{"q": "Your name", "a": "Asha"}], "blockers": [], "shot": "",
               "ask": [{"q": "Current pay?", "options": []}, {"q": "Notice?", "options": ["Now", "30 days"]}]}
    out = tgui.form_messages(job, preview)
    assert "Answer 2 questions" in out[0]["text"] and not any(b[0][1].startswith("sb:") for b in out[0]["buttons"])
    assert "Question 1 of 2" in out[1]["text"] and tgui._awaiting() == {"job": 5, "what": 1}
    # typing the answer (no need to reply to the message) moves to the next question, then Submit appears
    monkeypatch.setattr(approve, "preview_for", lambda j: preview)
    db = SimpleNamespace(get=lambda model, i: job)
    out = tgui.on_answer(db, 5, 1, "Ask me on the call")
    assert out[0]["text"] == "👍 Got it." and "Question 2 of 2" in out[-1]["text"] and "30 days" in out[-1]["text"]
    out = tgui.on_answer(db, 5, 2, "Now")
    assert out[1]["buttons"][0] == [("✅ Submit", "sb:5")] and tgui._awaiting() is None
    assert tgui._kept(5, "answers") == {"Current pay?": "Ask me on the call", "Notice?": "Now"}


def test_the_cloud_browser_fills_when_the_laptop_is_off(monkeypatch, tmp_path):
    import threading
    from app import approve, autoapply, cloudbrowser, tgui
    from app.db import SessionLocal
    monkeypatch.setattr(approve, "TASKS", tmp_path / "tasks.json")
    monkeypatch.setattr(approve, "SEEN", tmp_path / "seen.txt")
    monkeypatch.setattr(approve, "PREVIEWS", tmp_path / "previews")
    monkeypatch.setattr(autoapply, "LEDGER", tmp_path / "ledger.json")
    monkeypatch.setattr(tgui, "send", lambda *a, **k: None)
    monkeypatch.setattr(autoapply, "available", lambda: False)  # like the online server: no browser of its own
    monkeypatch.setenv("ELAKKU_BROWSER_URL", "https://forms.example.workers.dev")
    monkeypatch.setenv("ELAKKU_BROWSER_SECRET", "s3cret")
    monkeypatch.setattr(threading, "Thread", lambda target, args=(), **k: SimpleNamespace(start=lambda: target(*args)))
    sent = []

    def post(url, json=None, headers=None, timeout=None):
        sent.append((url, json, headers))
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            "url": json["url"], "filled": [{"q": "Your name", "a": "Asha"}], "blockers": [], "picture": "",
            "ask": [{"q": "Current pay?", "options": []}]})
    monkeypatch.setattr("app.cloudbrowser.httpx.post", post)
    s = SessionLocal()
    job = Job(title="Odoo Executive", company="CloudCo", status="Approved", apply_url="https://cloudco.example/apply")
    s.add(job)
    s.commit()
    assert approve.can_fill() == "cloud"
    approve.queue(job.id, "preview")
    url, body, headers = sent[0]
    assert url == "https://forms.example.workers.dev" and headers["X-Elakku-Secret"] == "s3cret"
    assert body["send"] is False and "function fillPage" in body["page_js"] and body["url"] == job.apply_url
    p = approve.preview_for(s.get(Job, job.id))
    assert p["filled"][0]["a"] == "Asha" and p["ask"][0]["q"] == "Current pay?" and approve.tasks()[0]["status"] == "done"
    # with the laptop on, the laptop does it instead
    approve.SEEN.write_text(datetime.now().isoformat())
    approve.queue(job.id, "preview")
    assert len(sent) == 1 and approve.queued(job.id, "preview")
