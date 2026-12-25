"""Job reading and search robustness: the confirmed cases from the Phase 1 audit (docs/audit/)."""
from datetime import date

import pytest

from app.discovery import DEFAULT_CONFIG, _ingest
from app.eligibility import decide
from app.extract import parse_experience, parse_salary, parse_sponsorship, parse_work_arrangement
from app.sources import RawJob
from app.sources import fetch
from tests.test_sources import memory_db, raw


@pytest.mark.parametrize("text", [
    "Visa sponsorship is not available for this role.",
    "We are unable to offer visa sponsorship.",
    "This position does not offer visa sponsorship.",
    "Candidates requiring visa sponsorship will not be considered.",
    "You must hold a valid UAE employment visa.",
    "You must be able to work in the UK without sponsorship.",
])
def test_sponsorship_refusals_are_not_offers(text):
    assert parse_sponsorship(text)[0] == "not_offered"


@pytest.mark.parametrize("text", ["Visa sponsorship available.", "We sponsor work visas for the right candidate.",
                                  "The company will provide an employment visa and flights."])
def test_real_sponsorship_offers(text):
    assert parse_sponsorship(text)[0] == "offered"


def test_refused_relocation_is_never_offered():
    assert parse_sponsorship("No relocation assistance is provided.")[1] != "offered"
    assert parse_sponsorship("Relocation support is not available.")[1] != "offered"
    assert parse_sponsorship("Relocation package provided.")[1] == "offered"


def test_monthly_pay_is_not_read_as_millions():
    assert parse_salary("Salary: ₹12,000 - 15,000 monthly")[1:] == ("INR", 144_000, 180_000)
    assert parse_salary("SGD 5,000 - 7,000 monthly")[3] == 84_000
    assert parse_salary("AED 8,000 - 12,000 Month")[3] == 144_000
    assert parse_salary("Salary: ₹3,00,000 - 4,00,000/yr")[2:] == (300_000, 400_000)


def test_company_history_is_not_the_experience_asked_for():
    jd = ("About us: an Odoo Gold Partner with 12+ years of experience serving clients.\n"
          "Requirements: 1+ year of Odoo development.")
    assert parse_experience(jd)[1] == 1
    assert parse_experience("No freshers please. Strong Odoo development background required.")[1] is None
    assert parse_experience("We need 2–4 years of proven experience")[1] == 2


def test_not_remote_is_onsite():
    assert parse_work_arrangement("This is not a remote role.", "Bengaluru") == "onsite"
    assert parse_work_arrangement("Remote: No", "Dubai, UAE") == "onsite"
    assert parse_work_arrangement("Provide remote support to clients. Work from office.", "Dubai, UAE") == "onsite"


def test_remote_from_home_needs_the_posting_to_say_so():
    worldwide_customers = decide("Remote, United States", "remote",
                                 "Our ERP platform is used by companies worldwide. US-based team.")
    assert worldwide_customers.sponsorship_required != "no"
    assert decide("Remote", "remote", "This role is not open to candidates in India.").sponsorship_required == "yes"
    assert decide("Remote", "remote", "Remote (USA Only).").sponsorship_required == "yes"
    assert decide("Remote", "remote", "You must be located in APAC.").sponsorship_required == "no"
    assert decide("Remote, Netherlands", "remote", "Open to candidates based in India.").sponsorship_required == "no"


def test_one_bad_listing_does_not_lose_the_run():
    db = memory_db()
    broken = RawJob(title=None, company="Bad", url="https://bad.example/jobs/1", source="Greenhouse")
    stats = {"Broken source": {"error": "ConnectionError: down"}}  # a source that failed before ingest
    added = _ingest(db, [broken, raw("Odoo Developer", "https://good.example/jobs/2", date.today())],
                    {**DEFAULT_CONFIG, "max_new_per_run": 20}, stats, {}, verify=False)
    assert added == 1 and stats["Test"]["added"] == 1


def test_search_terms_are_encoded(monkeypatch):
    from app.sources import remote_boards
    urls = []
    monkeypatch.setattr(remote_boards, "get", lambda url, **kw: urls.append(url))
    remote_boards.fetch_himalayas({"search": ["staff nurse"], "countries": ["IN"], "enabled": True})
    assert urls and all(" " not in u for u in urls)


def test_unreadable_robots_txt_is_retried_later(monkeypatch):
    calls = []

    def flaky(url, **kw):
        calls.append(url)
        raise TimeoutError("slow")
    monkeypatch.setattr(fetch, "request", flaky)
    monkeypatch.setattr(fetch, "_robots", {})
    assert not fetch.allowed("https://slow.example/jobs")
    assert not fetch.allowed("https://slow.example/jobs") and len(calls) == 1  # cached for now
    monkeypatch.setitem(fetch._denied_at, "https://slow.example", fetch.time.monotonic() - fetch.DENY_RETRY - 1)
    fetch.allowed("https://slow.example/jobs")
    assert len(calls) == 2


def test_rejection_titled_thank_you_is_a_rejection():
    from app.connectors.mailparse import classify
    assert classify("no-reply@greenhouse.io", "Thank you for your application to Acme",
                    "Unfortunately, we have decided to move forward with other candidates.") == "rejected"
    assert classify("no-reply@greenhouse.io", "Thank you for applying to Acme",
                    "We received your application. Unfortunately we can't reply to everyone.") == "applied"


def test_one_unreadable_email_does_not_stop_the_sync():
    from app.connectors import gmail
    good = (b"From: jobalerts-noreply@linkedin.com\r\nSubject: Odoo Developer: 2 new jobs\r\n"
            b"Date: Tue, 18 Nov 2026 22:00:00 -0800\r\nContent-Type: text/plain; charset=utf-8\r\n\r\nOdoo Developer\r\n")
    bad = (b"From: hr@acme.example\r\nSubject: Update\r\nContent-Type: text/plain; charset=unknown-8bit\r\n"
           b"Content-Transfer-Encoding: 8bit\r\n\r\nCaf\xe9 r\xe9sum\xe9\r\n")
    assert "r" in gmail.parse_raw(bad)["text"]  # read with replacement characters instead of raising

    class Mailbox:
        def uid(self, cmd, *args):
            if cmd == "SEARCH":
                return "OK", [b"1 2"]
            raw = good if args[0] == b"1" else bad
            return "OK", [(b"1 (X-GM-MSGID " + args[0] + b" BODY[]", raw)]
    got = gmail.fetch_messages(Mailbox(), ["label:jobs"], set())
    assert len(got) == 2 and got[0]["received_at"].day in (18, 19)


def test_duplicates_keep_different_vacancies_apart():
    from types import SimpleNamespace as J
    from app.dedup import find_duplicate
    def j(title, company, location, url):
        return J(title=title, company=company, location=location, job_url=url)
    dubai = j("Odoo Developer", "Acme", "Dubai, UAE", "https://acme.example/jobs/1")
    assert find_duplicate(j("Odoo Developer", "Acme", "Chennai, India", "https://acme.example/jobs/2"), [dubai]) is None
    unknown = j("Odoo Developer", "Unknown company", "", "https://www.linkedin.com/jobs/view/111")
    assert find_duplicate(j("Odoo Developer", "Unknown company", "", "https://www.linkedin.com/jobs/view/222"), [unknown]) is None
    bista = j("Odoo Developer", "Bista Solutions", "Pune", "https://a.example/1")
    assert find_duplicate(j("Odoo Developer", "Bista Technologies", "Pune", "https://b.example/2"), [bista]) is None
    one = j("Python Developer I", "Acme", "Pune", "https://c.example/1")
    assert find_duplicate(j("Python Developer II", "Acme", "Pune", "https://d.example/2"), [one]) is None
    spa = j("Odoo Developer", "Acme", "Pune", "https://acme.example/careers#/job/11")
    assert find_duplicate(j("Odoo Consultant", "Acme", "Pune", "https://acme.example/careers#/job/12"), [spa]) is None
    # still caught: the same vacancy found twice
    assert find_duplicate(j("Odoo Developer", "Acme Pvt Ltd", "Dubai", "https://jobs.example/9"), [dubai]) is dubai


def test_location_follows_your_preferred_places():
    from types import SimpleNamespace
    from app.extract import extract
    from app.scoring import classify_region, score_job
    from tests.test_letters import PROFILE as BASE
    profile = {**BASE, "locations": {"current_working": "Chennai, Tamil Nadu, India",
                                     "preferred": ["Chennai", "Remote India", "Dubai / UAE", "Singapore", "Europe",
                                                   "United Kingdom", "United States"]}}
    assert classify_region("Austin, TX", "onsite") == "us" and classify_region("Edinburgh", "onsite") == "uk"
    assert classify_region("Guindy", "onsite") == "chennai"

    def loc(location, desc="Odoo developer. Visa sponsorship provided."):
        job = SimpleNamespace(title="Odoo Developer", location=location, work_arrangement="onsite", description=desc,
                              salary_currency="", salary_max_annual=None, experience_min_years=None,
                              sponsorship="offered", relocation="unstated")
        r = score_job(job, extract(desc, job.title, location), profile)
        return {c.name: c.points for c in r.criteria}
    assert loc("New York, NY")["Location / work arrangement"] >= loc("London, UK")["Location / work arrangement"] == 8
    assert loc("Guindy, Chennai")["Location / work arrangement"] == 10
    assert loc("Austin, TX")["Sponsorship / relocation"] == 5


def test_short_descriptions_get_a_provisional_skill_score():
    from types import SimpleNamespace
    from app.extract import extract
    from app.scoring import score_job
    from tests.test_letters import PROFILE
    job = SimpleNamespace(title="Odoo Developer", location="Chennai, India", work_arrangement="onsite", description="",
                          salary_currency="", salary_max_annual=None, experience_min_years=None,
                          sponsorship="unstated", relocation="unstated")
    r = score_job(job, extract("", job.title, job.location), PROFILE)
    assert {c.name: c.points for c in r.criteria}["Technical skill match"] == 15
    assert any("Provisional" in c for c in r.concerns)


def test_salary_from_job_boards_is_used():
    from app.db import Job
    from app.services import apply_extraction
    job = Job(title="Odoo Developer", company="X", description="Odoo work", salary_text="₹1.5 - 2 Lakh/Yr")
    apply_extraction(job)
    assert job.salary_max_annual == 200_000 and job.salary_currency == "INR"
    assert parse_salary("Freshers (2023-2024 pass outs) - CTC 3.5 LPA")[3] == 350_000
    assert parse_salary("For salary details call 98400-12345")[3] is None
    assert parse_salary("Salary: 15000 - 20000")[3] == 240_000  # monthly in India
