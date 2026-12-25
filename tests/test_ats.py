"""Company watchlist (public ATS feeds) and the free job APIs, with the network stubbed out."""
import json

import pytest

from app.sources import ats, remote_boards
from app.sources.fetch import Response


@pytest.mark.parametrize("url,expected", [
    ("https://boards.greenhouse.io/gitlab", ("greenhouse", "gitlab")),
    ("https://job-boards.greenhouse.io/acme/jobs/123", ("greenhouse", "acme")),
    ("https://jobs.lever.co/palantir/6ed7", ("lever", "palantir")),
    ("https://jobs.ashbyhq.com/openai", ("ashby", "openai")),
    ("https://apply.workable.com/huggingface/", ("workable", "huggingface")),
    ("https://www.odoo.com/jobs", None),
])
def test_detect(url, expected):
    assert ats.detect(url) == expected


def stub(monkeypatch, module, payload):
    monkeypatch.setattr(module, "get", lambda url, **k: Response(url, 200, json.dumps(payload).encode()))


def test_greenhouse(monkeypatch):
    stub(monkeypatch, ats, {"jobs": [{"title": "Odoo Developer", "company_name": "Acme", "absolute_url": "https://g/1",
                                      "location": {"name": "Remote - India"}, "first_published": "2026-11-10T10:00:00-04:00",
                                      "content": "&lt;p&gt;Python and &lt;b&gt;Odoo&lt;/b&gt;&lt;/p&gt;"}]})
    j = ats.fetch({"companies": ["https://boards.greenhouse.io/acme"]})[0]
    assert (j.title, j.company, j.work_arrangement, str(j.posted_date)) == ("Odoo Developer", "Acme", "remote", "2026-11-10")
    assert j.description == "Python and Odoo"


def test_ashby_dates_pay_and_workplace(monkeypatch):
    stub(monkeypatch, ats, {"jobs": [{"title": "ERP Engineer", "jobUrl": "https://a/1", "location": "Singapore",
                                      "publishedAt": "2026-11-05T02:20:02.702+00:00", "isRemote": True, "workplaceType": "Hybrid",
                                      "descriptionPlain": "Odoo", "compensation": {"compensationTierSummary": "SGD 5K – 7K"}},
                                     {"title": "Hidden", "jobUrl": "https://a/2", "isListed": False}]})
    jobs = ats.fetch({"companies": ["https://jobs.ashbyhq.com/acme"]})
    assert len(jobs) == 1
    j = jobs[0]
    assert (str(j.posted_date), j.work_arrangement, j.salary_text) == ("2026-11-05", "hybrid", "SGD 5K – 7K")


def test_lever(monkeypatch):
    stub(monkeypatch, ats, [{"text": "Odoo Consultant", "hostedUrl": "https://l/1", "applyUrl": "https://l/1/apply",
                             "categories": {"location": "Dubai", "commitment": "Full-time"}, "workplaceType": "onsite",
                             "createdAt": 1793538642000, "descriptionPlain": "ERP", "lists": [{"text": "You have", "content": "<li>Odoo</li>"}]}])
    j = ats.fetch({"companies": ["https://jobs.lever.co/acme"]})[0]
    assert j.location == "Dubai" and j.work_arrangement == "onsite" and "Odoo" in j.description and j.posted_date


def test_himalayas_and_jobicy(monkeypatch):
    stub(monkeypatch, remote_boards, {"jobs": [{"title": "Odoo Developer", "companyName": "Acme", "applicationLink": "https://h/1",
                                                "locationRestrictions": ["India"], "pubDate": "1793538642", "description": "<p>Odoo</p>",
                                                "minSalary": 10000, "maxSalary": 20000, "currency": "USD", "salaryPeriod": "annual"}]})
    jobs = remote_boards.fetch_himalayas({"search": ["odoo", "erp"], "countries": ["IN"]})
    assert len(jobs) == 1 and jobs[0].location == "Remote (India)" and "USD 10000-20000" in jobs[0].salary_text


def test_watchlist_page_saves_links(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from app import discovery, main
    monkeypatch.setattr(discovery, "CONFIG_PATH", tmp_path / "sources.json")
    c = TestClient(main.app, client=("127.0.0.1", 50000))
    r = c.post("/discovery/watchlist", data={"companies": "https://jobs.lever.co/acme\nhttps://example.com/careers\n"},
               follow_redirects=False)
    assert "1%20company" in r.headers["location"] and "supported" in r.headers["location"]
    saved = discovery.load_config()["sources"]["ats_watchlist"]
    assert saved["enabled"] and saved["companies"] == ["https://jobs.lever.co/acme", "https://example.com/careers"]
