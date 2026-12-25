"""Sprint 8: online, the email you approve is sent by your laptop (Render's free plan can't send email), and the
address finder picks the job's own country and asks Wikidata for a company's website."""
import base64
import json
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from app import approve, mailer, routes
from tests.test_mailer import PROFILE, FakeSMTP, job, private  # noqa: F401  (fixtures)


@pytest.fixture
def online(monkeypatch, tmp_path):
    """The online Elakku, whose laptop asked for work a minute ago; Telegram notes are collected."""
    monkeypatch.setattr(mailer, "HOSTED", True)
    approve.SEEN.write_text((datetime.now() - timedelta(minutes=1)).isoformat())
    told = []
    from app import telegram
    monkeypatch.setattr(telegram, "notify", lambda title, body: told.append((title, body)) or True)
    return told


def ledger():
    return json.loads(mailer.LOG.read_text())


def laptop(monkeypatch, fail=""):
    """The laptop's side: its own Gmail connection, faked."""
    FakeSMTP.sent, FakeSMTP.fail = [], fail
    monkeypatch.setattr(mailer, "_gmail_login", lambda: ("me@gmail.com", "app-pass"))
    monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", FakeSMTP)


def hand_over(db, monkeypatch, fail=""):
    """What the worker does: take the task, send it with the laptop's Gmail, post the result back."""
    task = approve.take()
    payload = approve.task_payload(db, task)
    laptop(monkeypatch, fail)
    result = mailer.laptop_send(payload["email"])
    monkeypatch.setattr(mailer, "_gmail_login", lambda: None)  # back on the server
    return approve.task_result(db, task["id"], {**result, "task_id": task["id"]}), payload


def test_online_the_laptop_is_the_way_to_send_while_it_is_around(online, tmp_path):
    assert mailer.how() == "laptop" and mailer.ready()
    assert "minute" in mailer.waiting_note()
    approve.SEEN.write_text((datetime.now() - timedelta(hours=5)).isoformat())
    assert "5 hours ago" in mailer.waiting_note()
    approve.SEEN.write_text((datetime.now() - timedelta(days=4)).isoformat())
    assert mailer.how() == ""  # not seen for days: not counted on


def test_approved_online_the_laptop_sends_it_and_only_then_is_it_applied(job, online, monkeypatch):
    db, j = job
    msg = mailer.send_application(db, j, PROFILE)
    assert msg.startswith("📮") and "hr@acme.in" in msg and j.status == "Approved"
    (entry,) = ledger()
    assert entry["status"] == "queued" and entry["via"] == "laptop"
    with pytest.raises(ValueError, match="Already approved"):  # never twice, even before it went
        mailer.send_application(db, j, PROFILE)
    _, payload = hand_over(db, monkeypatch)
    m = FakeSMTP.sent[0]
    assert m["To"] == "hr@acme.in" and [p.get_filename() for p in m.iter_attachments()] == [f"{PROFILE['name']} - {j.title}.pdf"]
    assert base64.b64decode(payload["email"]["files"][0]["data"]) == b"%PDF-1.4 cv"
    assert ledger()[0]["status"] == "sent" and ledger()[0]["message_id"] == m["Message-ID"]
    db.refresh(j)
    assert j.status == "Applied" and j.apply_channel == "email"
    assert online and online[-1][0] == "✅ Applied"
    assert approve.take() is None  # done: never handed out again


def test_the_same_answer_twice_is_recorded_once(job, online, monkeypatch):
    db, j = job
    mailer.send_application(db, j, PROFILE)
    task = approve.take()
    approve.task_payload(db, task)
    approve.task_result(db, task["id"], {"sent": True, "message_id": "<1@x>"})
    approve.task_result(db, task["id"], {"sent": True, "message_id": "<1@x>"})
    assert len(online) == 1


def test_a_failed_laptop_send_can_be_sent_again_and_an_uncertain_one_cannot(job, online, monkeypatch):
    db, j = job
    mailer.send_application(db, j, PROFILE)
    hand_over(db, monkeypatch, fail="refused")
    assert ledger()[-1]["status"] == "failed" and online[-1][0] == "⚠️ Not sent" and j.status == "Approved"
    assert mailer.send_application(db, j, PROFILE).startswith("📮")  # a failed one can go again
    hand_over(db, monkeypatch, fail="drop")
    assert ledger()[-1]["status"] == "uncertain" and online[-1][0] == "❓ Maybe sent"
    with pytest.raises(ValueError, match="may not have gone out"):
        mailer.send_application(db, j, PROFILE)


def test_a_laptop_without_gmail_says_so_and_nothing_is_sent(monkeypatch):
    monkeypatch.setattr(mailer, "_gmail_login", lambda: None)
    out = mailer.laptop_send({"to": "hr@acme.in", "subject": "s", "body": "b", "files": []})
    assert "Gmail isn't connected" in out["error"] and not out.get("sent")


def test_test_mode_online_goes_to_you_through_the_laptop(job, online, monkeypatch, tmp_path):
    from app import settings
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")
    monkeypatch.setenv("ELAKKU_TEST_MODE", "1")
    db, j = job
    profile = {**PROFILE, "contact": {**PROFILE.get("contact", {}), "email": "me@example.com"}}
    msg = mailer.send_application(db, j, profile)
    assert msg.startswith("🧪") and "me@example.com" in msg
    hand_over(db, monkeypatch)
    assert FakeSMTP.sent[0]["To"] == "me@example.com" and "[Test: would go to hr@acme.in]" in FakeSMTP.sent[0]["Subject"]
    db.refresh(j)
    assert j.status == "Approved" and online[-1][0].startswith("✅ 🧪")


def test_emails_go_before_forms_and_a_taken_email_is_never_given_out_again(job, online):
    db, j = job
    approve.queue(99, "preview")
    mailer.send_application(db, j, PROFILE)
    first = approve.take()
    assert first["kind"] == "email"
    items = approve.tasks()
    for t in items:
        if t["id"] == first["id"]:
            t["at"] = (datetime.now() - timedelta(hours=1)).isoformat()
    approve._save_tasks(items)
    assert approve.take()["kind"] == "preview"  # the stale email isn't handed out again
    assert approve.take() is None


def test_the_approval_note_to_yourself_doesnt_travel_through_the_laptop(online, monkeypatch):
    from app.connectors import gmail
    monkeypatch.setattr(gmail, "load_settings", lambda: {"email": "me@gmail.com"})
    assert mailer.to_yourself("x", "y") is False and approve.tasks() == []


# --- the address finder -------------------------------------------------------------------------------------------

@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(routes, "STORE", tmp_path / "routes.json")


def test_an_address_marked_for_another_country_loses_to_the_careers_page(store, monkeypatch):
    pages = {"https://www.captivea.com": '<a href="/about-us/join-us">Join</a> <a href="/contact-us">Contact</a>',
             "https://www.captivea.com/about-us/join-us": "subsidiary-recruitment@captivea.com",
             "https://www.captivea.com/contact-us": "contactfr@captivea.com contactlu@captivea.com"}
    monkeypatch.setattr(routes, "company_site", lambda j: "https://www.captivea.com")
    monkeypatch.setattr(routes, "_fetch", lambda url: pages.get(url, ""))
    j = SimpleNamespace(id=17, title="Odoo Developer", company="Captivea India", job_url="", apply_url="",
                        description="", location="Chennai, India", work_arrangement="")
    r = routes.find(j)
    assert r["email"] == "subsidiary-recruitment@captivea.com" and "careers page" in r["source"]
    data = json.loads(routes.STORE.read_text())  # a page kept with an older score is scored again
    for f in data["sites"]["captivea.com"]["found"]:
        f["confidence"] = 60 if "recruitment" in f["email"] else 70
    routes.STORE.write_text(json.dumps(data))
    assert routes.find(j, refresh=True)["email"] == "subsidiary-recruitment@captivea.com"


def test_country_marks_on_addresses_and_pages():
    assert routes.marked_for("contactfr@captivea.com", "https://x.com/contact") == "fr"
    assert routes.marked_for("hr.uk@x.com", "") == "uk"
    assert routes.marked_for("info@x.com", "https://x.com/de/kontakt") == "de"
    assert routes.marked_for("info@x.com", "https://x.com/contact") == ""
    assert routes.marked_for("hrd@x.com", "") == ""  # "hrd" is a hiring word, not HR + a country
    assert routes.marked_for("contactus@x.com", "") == ""  # "contact us", not the United States
    f = {"email": "contactfr@x.com", "confidence": 70, "url": "https://x.com/contact"}
    assert routes.fit(f, "in") == 40 and routes.fit(f, "fr") == 73 and routes.fit(f, "") == 70


class FakeWikidata:
    def __init__(self, label="Grüne Erde", country="AT", site="https://www.grueneerde.com/de"):
        self.label, self.country, self.site, self.calls = label, country, site, []

    def __call__(self, url, params=None, headers=None, timeout=None):
        import httpx
        self.calls.append(params)
        if params["action"] == "wbsearchentities":
            return httpx.Response(200, json={"search": [{"id": "Q1", "label": self.label}]})
        if params["ids"] == "Q1":
            claims = {"P856": [{"mainsnak": {"datavalue": {"value": self.site}}}]}
            if self.country:
                claims["P17"] = [{"mainsnak": {"datavalue": {"value": {"id": "Q40"}}}}]
            return httpx.Response(200, json={"entities": {"Q1": {"claims": claims}}})
        return httpx.Response(200, json={"entities": {"Q40": {"claims": {
            "P297": [{"mainsnak": {"datavalue": {"value": self.country}}}]}}}})


def test_wikidata_gives_a_known_companys_site_when_name_and_country_match(monkeypatch):
    import httpx
    fake = FakeWikidata()
    monkeypatch.setattr(httpx, "get", fake)
    assert routes._site_by_wikidata("Grüne Erde GmbH", "at") == "https://www.grueneerde.com"
    assert fake.calls[0]["search"] == "Grüne Erde"  # searched without "GmbH"
    assert routes._site_by_wikidata("Grüne Erde GmbH", "in") == ""  # a firm of that name in another country
    monkeypatch.setattr(httpx, "get", FakeWikidata(country=""))
    assert routes._site_by_wikidata("Grüne Erde GmbH", "at") == ""  # can't tell it's this firm
    assert routes._site_by_wikidata("Grüne Erde GmbH", "") == "https://www.grueneerde.com"
    monkeypatch.setattr(httpx, "get", FakeWikidata(label="Grüne Erde Foundation"))
    assert routes._site_by_wikidata("Grüne Erde GmbH", "at") == ""  # another name
    monkeypatch.setattr(httpx, "get", FakeWikidata(site="https://www.linkedin.com/company/x"))
    assert routes._site_by_wikidata("Grüne Erde GmbH", "at") == ""  # a job site isn't the company's site
