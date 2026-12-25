"""More job sources: Recruitee and Personio company feeds in the watchlist, and Jooble's search (free key)."""
import json
import logging
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import channels, main
from app.sources import ats, fetch, jooble
from app.sources.fetch import Response


def fake(payload, as_json=True):
    body = json.dumps(payload).encode() if as_json else payload.encode()
    return Response("https://x", 200, body)


def test_recruitee_and_personio_links_are_recognised():
    assert ats.detect("https://acme.recruitee.com/o/odoo-developer") == ("recruitee", "acme")
    assert ats.detect("https://acme-gmbh.jobs.personio.de/job/123?language=en") == ("personio", "acme-gmbh.jobs.personio.de")
    assert ats.detect("https://acme.jobs.personio.com") == ("personio", "acme.jobs.personio.com")
    assert ats.detect("https://jobs.recruitee.com/") is None  # Recruitee's own site, not a company


def test_recruitee_feed(monkeypatch):
    offer = {"title": "Odoo Developer", "careers_url": "https://acme.recruitee.com/o/odoo-developer",
             "careers_apply_url": "https://acme.recruitee.com/o/odoo-developer/c/new", "company_name": "Acme BV",
             "location": "Ghent, Belgium", "remote": False, "hybrid": True, "status": "published",
             "description": "<p>Build Odoo modules.</p>", "requirements": "<ul><li>Python</li></ul>",
             "published_at": "2026-12-09 10:27:30 UTC", "salary": {"min": 3500, "max": 4500, "currency": "EUR", "period": "month"},
             "experience_code": "entry_level"}
    monkeypatch.setattr(ats, "get", lambda url, accept_json=False: fake({"offers": [offer, {**offer, "status": "closed"}]}))
    [j] = ats.recruitee("acme")
    assert (j.title, j.company, j.location, j.work_arrangement) == ("Odoo Developer", "Acme BV", "Ghent, Belgium", "hybrid")
    assert j.posted_date.isoformat() == "2026-12-09" and "Python" in j.description and j.salary_text == "EUR 3500-4500 month"
    assert j.apply_url.endswith("/c/new") and j.extra["ats"] == "Recruitee"


PERSONIO = """<?xml version="1.0" encoding="UTF-8"?><workzag-jobs><position><id>42</id><subcompany>Acme GmbH</subcompany>
<office>Berlin</office><additionalOffices><office>Remote</office></additionalOffices><name>Odoo Entwickler (m/w/d)</name>
<jobDescriptions><jobDescription><name>Your tasks</name><value><![CDATA[<p>Odoo modules in Python</p>]]></value></jobDescription>
</jobDescriptions><employmentType>permanent</employmentType><schedule>full-time</schedule><seniority>entry-level</seniority>
<yearsOfExperience>1-2</yearsOfExperience><createdAt>2026-12-03T10:48:56+00:00</createdAt></position></workzag-jobs>"""


def test_personio_feed(monkeypatch):
    seen = []
    monkeypatch.setattr(ats, "get", lambda url, accept_json=False: seen.append(url) or fake(PERSONIO, as_json=False))
    [j] = ats.personio("acme.jobs.personio.de")
    assert seen == ["https://acme.jobs.personio.de/xml?language=en"]
    assert (j.title, j.company, j.location, j.work_arrangement) == ("Odoo Entwickler (m/w/d)", "Acme GmbH", "Berlin / Remote", "remote")
    assert j.url == "https://acme.jobs.personio.de/job/42" and j.posted_date.isoformat() == "2026-12-03"
    assert "Odoo modules in Python" in j.description and "1-2 years" in j.description
    monkeypatch.setattr(ats, "get", lambda url, accept_json=False: fake("<not xml", as_json=False))
    assert ats.personio("acme.jobs.personio.de") == []


def test_jooble_needs_a_key_and_never_logs_it(monkeypatch, caplog):
    monkeypatch.setattr(jooble, "key", lambda: "")
    monkeypatch.setattr(jooble, "post_json", lambda *a, **k: pytest.fail("no key: nothing is asked"))
    assert jooble.fetch({"search": ["odoo"]}) == []
    calls = []
    page = {"jobs": [{"title": "<b>Odoo</b> Developer", "company": "Acme", "location": "Chennai, Tamil Nadu", "snippet": "Odoo &amp; Python",
                      "link": "https://jooble.org/desc/1", "updated": "2026-12-10T00:00:00.0000000", "salary": "₹4 LPA",
                      "type": "Full-time", "source": "naukri.com"}]}
    monkeypatch.setattr(jooble, "key", lambda: "SECRET-KEY-123456789")
    monkeypatch.setattr(jooble, "post_json", lambda url, body, shown="": calls.append((url, body, shown)) or fake(page))
    with caplog.at_level(logging.INFO):
        jobs = jooble.fetch({"search": ["odoo"], "locations": ["India"], "pages": 3})
    [j] = jobs
    assert (j.title, j.company, j.location, j.salary_text) == ("Odoo Developer", "Acme", "Chennai, Tamil Nadu", "₹4 LPA")
    assert j.posted_date.isoformat() == "2026-12-10" and j.extra["aggregator"] and j.description == "Odoo & Python"
    assert len(calls) == 1  # fewer than 20 results: the last page
    assert calls[0][0].endswith("SECRET-KEY-123456789") and calls[0][1] == {"keywords": "odoo", "location": "India", "page": "1"}
    assert "SECRET-KEY" not in calls[0][2] and "SECRET-KEY" not in caplog.text


def test_post_json_obeys_robots(monkeypatch):
    monkeypatch.setattr(fetch, "allowed", lambda url: False)
    with pytest.raises(fetch.Blocked) as e:
        fetch.post_json("https://example.org/api/KEY", {}, shown="https://example.org/api/<key>")
    assert "KEY" not in str(e.value).replace("<key>", "")


def test_jooble_jobs_are_applied_to_on_the_job_site_not_filled():
    job = SimpleNamespace(apply_url="", job_url="https://jooble.org/desc/1", description="")
    assert channels.detect(job)["key"] == "jooble"
    job = SimpleNamespace(apply_url="https://acme.jobs.personio.de/job/42", job_url="", description="")
    assert channels.detect(job)["key"] == "ats"


def test_the_jooble_key_is_kept_with_your_passwords(monkeypatch):
    kept = {}
    monkeypatch.setattr("app.connectors.secrets.set_secret", lambda name, value: kept.update({name: value}))
    monkeypatch.setattr("app.connectors.secrets.delete_secret", lambda name: kept.pop(name, None))
    c = TestClient(main.app, client=("127.0.0.1", 50000))
    r = c.post("/discovery/jooble", data={"key": "not a key!"}, follow_redirects=False)
    assert "error=" in r.headers["location"] and not kept
    r = c.post("/discovery/jooble", data={"key": " abcd1234-ef56-7890-abcd-1234567890ab "}, follow_redirects=False)
    assert "saved" in r.headers["location"] and kept == {"jooble_key": "abcd1234-ef56-7890-abcd-1234567890ab"}
    c.post("/discovery/jooble", data={"action": "remove"}, follow_redirects=False)
    assert kept == {}
