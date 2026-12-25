"""Employer evidence for jobs abroad: the UK and Dutch sponsor registers, the Gulf's employer-sponsored visas, and the
EU Blue Card salary line. Nothing is downloaded: the registers come from tiny copies in tests/fixtures."""
import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import sponsors
from app.extract import extract
from app.scoring import score_job
from tests.test_scoring import PROFILE, make_job

FIXTURES = Path(__file__).parent / "fixtures"
UK_CSV = "https://assets.publishing.service.gov.uk/media/test/register.csv"


def fake_fetch(url):
    if url == sponsors.UK_API:
        return json.dumps({"details": {"attachments": [{"url": UK_CSV, "content_type": "text/csv"}]}}).encode()
    if url == UK_CSV:
        return (FIXTURES / "sponsors_uk.csv").read_bytes()
    if url == sponsors.NL_PAGE:
        return (FIXTURES / "sponsors_nl.html").read_bytes()
    raise AssertionError(url)


@pytest.fixture
def empty(tmp_path, monkeypatch):
    monkeypatch.setattr(sponsors, "FOLDER", tmp_path / "sponsors")
    monkeypatch.setattr(sponsors, "MIN_NAMES", 1)
    monkeypatch.setattr(sponsors, "_cache", {})
    return tmp_path


@pytest.fixture
def registers(empty, monkeypatch):
    monkeypatch.setattr(sponsors, "_fetch", fake_fetch)
    assert sponsors.refresh(force=True) == ["UK", "NL"]


def spon(job, profile=PROFILE):
    r = score_job(job, extract(job.description, job.title, job.location), profile)
    return r, next(c for c in r.criteria if c.name == "Sponsorship / relocation")


def odoo_job(**kw):
    base = dict(title="Odoo Developer", description="Odoo developer. Python, PostgreSQL, XML.", company="")
    return make_job(**{**base, **kw})


def test_normalise():
    assert sponsors.normalise("Shell International Ltd.") == "shell international"
    assert sponsors.normalise("ASML Holding N.V.") == "asml"
    assert sponsors.normalise("2 Getthere Holding B.V.") == "2 getthere"
    assert sponsors.normalise("Accenture (UK) Limited") == "accenture uk"
    assert sponsors.normalise("The Marks & Spencer Group PLC") == "marks and spencer"
    assert sponsors.normalise("Société Générale") == "societe generale"
    assert sponsors.normalise('"Aa-Dee" Machinefabriek B.V.') == "aa dee machinefabriek"


def test_exact_and_prefix_match(registers):
    assert sponsors.lookup("Shell International Limited", "UK")["name"] == "Shell International Ltd"
    assert sponsors.lookup("Shell", "United Kingdom") == {"listed": True, "register": "UK", "name": "Shell International Ltd"}
    assert sponsors.lookup("Accenture", "UK")["name"] == "Accenture (UK) Limited"
    assert sponsors.lookup("ASML", "Netherlands")["name"] == "ASML Holding N.V."
    assert sponsors.lookup("booking.com", "NL")["listed"]


def test_no_false_positives(registers):
    # "Shell" never finds "Shellfish Ltd"; a longer name only counts when the extra words say nothing ("UK", "Ltd").
    assert sponsors.lookup("Shell", "UK")["name"] != "Shellfish Ltd"
    assert not sponsors.lookup("Shell Energy Retail", "UK")["listed"]
    amazon = sponsors.lookup("Amazon", "UK")
    assert not amazon["listed"] and amazon["similar"] == ["Amazon UK Services Ltd."]
    assert not sponsors.lookup("Odoo", "NL")["listed"]  # "Odoo Partner & Co" is another company
    assert not sponsors.lookup("St Mary's Church", "UK")["listed"]  # listed, but not for Skilled Workers
    assert sponsors.lookup("Shell", "Germany") is None  # no register there


def test_no_register_yet_says_nothing(empty):
    assert sponsors.lookup("Shell", "UK") is None
    _, c = spon(odoo_job(location="London, United Kingdom", company="Odoo SA"))
    assert c.points == 2 and not any("register" in r for r in c.reasons)


def test_uk_listed_and_not_listed(registers):
    r, c = spon(odoo_job(location="London, United Kingdom", company="Shell"))
    assert c.points == 5
    assert "On the UK register of licensed sponsors as Shell International Ltd." in c.reasons
    r, c = spon(odoo_job(location="London, United Kingdom", company="Odoo SA"))
    assert c.points == 2
    msg = "Not on the UK register of licensed sponsors: it can't sponsor a Skilled Worker visa unless it registers."
    assert msg in c.reasons and msg in r.concerns
    r, c = spon(odoo_job(location="London, United Kingdom", company="Amazon"))  # maybe its legal name: check, no concern
    assert c.points == 2 and any("Amazon UK Services Ltd." in x for x in c.reasons)
    assert not any("register" in x for x in r.concerns)


def test_nl_listed(registers):
    _, c = spon(odoo_job(location="Amsterdam, Netherlands", company="Booking.com"))
    assert c.points == 5
    assert "On the Dutch IND register of recognised sponsors as Booking.com B.V." in c.reasons


def test_gulf_employer_arranges_the_visa(empty):
    _, c = spon(odoo_job(location="Dubai, UAE", company="Some Trading LLC"))
    assert c.points == 5 and c.reasons == ["In the Gulf the employer arranges the work visa."]


@pytest.mark.parametrize("words", ["Own visa required.", "Visit visa holders can apply.", "Transferable visa preferred.",
                                   "Candidates in UAE only.", "Local hires only."])
def test_gulf_posting_wanting_your_own_visa_is_a_warning(empty, words):
    r, c = spon(odoo_job(location="Riyadh, Saudi Arabia" if "UAE" not in words else "Dubai, UAE",
                         description=f"Odoo developer. Python, PostgreSQL. {words}"))
    assert c.points <= 1 and not r.hard_blockers
    assert any("own visa" in x for x in r.concerns)
    assert "In the Gulf the employer arranges the work visa." not in c.reasons


def test_home_jobs_unchanged(empty, monkeypatch):
    uk_profile = {**PROFILE, "application_facts": {"authorized_to_work_in": ["United Kingdom"]}}
    jobs = [(odoo_job(location="Chennai, India", company="Shell"), PROFILE),
            (odoo_job(location="Dubai, UAE", company="Shell"), {**PROFILE, "application_facts": {"authorized_to_work_in": ["UAE"]}}),
            (odoo_job(location="London, United Kingdom", company="Odoo SA"), uk_profile)]
    before = [spon(j, p)[0].to_dict() for j, p in jobs]
    monkeypatch.setattr(sponsors, "_fetch", fake_fetch)
    sponsors.refresh(force=True)
    assert [spon(j, p)[0].to_dict() for j, p in jobs] == before


def test_blue_card_line(empty):
    _, c = spon(odoo_job(location="Berlin, Germany", salary_currency="EUR", salary_min_annual=55000, salary_max_annual=65000))
    assert "EU Blue Card (Germany, 2026): needs EUR 50,700 a year; the stated pay meets it." in c.reasons
    _, c = spon(odoo_job(location="Amsterdam, Netherlands", salary_currency="EUR", salary_min_annual=50000,
                         salary_max_annual=60000))
    assert any(x.startswith("EU Blue Card (Netherlands, 2026)") and "under it" in x for x in c.reasons)
    _, c = spon(odoo_job(location="Chennai, India", salary_currency="INR", salary_max_annual=900000))
    assert not any("Blue Card" in x for x in c.reasons)


def test_refresh_failure_keeps_the_old_copy(registers, monkeypatch):
    def down(url):
        raise OSError("offline")
    monkeypatch.setattr(sponsors, "_fetch", down)
    assert sponsors.refresh(force=True) == []
    assert sponsors.lookup("Shell", "UK")["listed"]
    state = json.loads((sponsors.FOLDER / "state.json").read_text())
    assert state["UK"]["count"] == 5 and state["UK"]["tried"] >= state["UK"]["ok"]


def test_refresh_at_most_once_a_week(registers, monkeypatch):
    calls = []
    monkeypatch.setattr(sponsors, "_fetch", lambda url: calls.append(url) or fake_fetch(url))
    assert sponsors.refresh(now=datetime.now() + timedelta(days=6)) == [] and not calls
    assert sponsors.refresh(now=datetime.now() + timedelta(days=8)) == ["UK", "NL"]


def test_a_page_without_names_keeps_the_old_copy(registers, monkeypatch):
    monkeypatch.setattr(sponsors, "_fetch", lambda url: b"<html>We moved</html>" if url == sponsors.NL_PAGE else fake_fetch(url))
    assert sponsors.refresh(force=True) == ["UK"]
    assert sponsors.lookup("ASML", "NL")["listed"]
