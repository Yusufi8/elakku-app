"""Pitching a company with no opening: it becomes a job in your list, its email and LinkedIn note say there's no
advertised role and use only your profile and your own line, and the companies suggested are ones worth it."""
import copy
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import letters, main, pitch
from app.channels import detect
from app.db import Base, Job
from tests.test_resume import PROFILE

WHY = "You run Odoo for manufacturers in Chennai, and I support Odoo 16 manufacturing every day."


@pytest.fixture
def db(monkeypatch):
    monkeypatch.setattr(main, "load_profile", lambda: copy.deepcopy(PROFILE))
    monkeypatch.setattr("app.services.load_profile", lambda: copy.deepcopy(PROFILE))
    monkeypatch.setattr("app.network.load", lambda: [])
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(e)
    return sessionmaker(bind=e, expire_on_commit=False)()


def test_a_pitch_is_a_job_that_goes_the_usual_way(db):
    job, created = pitch.create(db, PROFILE, "Acme Industries", WHY, email="hr@acme.example", contact="Priya")
    assert created and pitch.is_pitch(job) and job.status == "Shortlisted"
    assert job.title == PROFILE["current_designation"] and job.notes == WHY
    assert detect(job)["email"] == "hr@acme.example" and "you gave" in detect(job)["reason"]
    again, created = pitch.create(db, PROFILE, "Acme Industries", WHY)
    assert not created and again.id == job.id


def test_what_it_needs(db):
    with pytest.raises(ValueError, match="company"):
        pitch.create(db, PROFILE, " ", WHY)
    with pytest.raises(ValueError, match="why Acme"):
        pitch.create(db, PROFILE, "Acme", "Good firm")
    with pytest.raises(ValueError, match="email address"):
        pitch.create(db, PROFILE, "Acme", WHY, email="not-an-email")


def test_the_email_says_there_is_no_opening_and_invents_nothing(db):
    job, _ = pitch.create(db, PROFILE, "Acme Industries", WHY, contact="Priya")
    e = letters.application_email(PROFILE, job, None)
    assert e["subject"].endswith(f"open application from {PROFILE['name']}")
    assert e["body"].startswith("Hello Priya,") and "couldn't find an open" in e["body"] and WHY in e["body"]
    assert "[ADD" not in e["body"] and "CV is attached" in e["body"]
    note = letters.outreach(PROFILE, job)["LinkedIn message (under 300 characters)"]
    assert len(note) <= letters.LINKEDIN_LIMIT and "no role is open" in note and "Acme Industries" in note
    ordinary = SimpleNamespace(title="Odoo Developer", company="Acme", source="linkedin", description="")
    assert "couldn't find an open" not in letters.application_email(PROFILE, ordinary, None)["body"]


def _j(company, status="Verified", score=70, days=60, state="unchecked", source="linkedin", id=0):
    return SimpleNamespace(id=id, created_at=None, company=company, title="Odoo Developer", status=status, score=score, source=source,
                           posted_date=date(2026, 12, 15) - timedelta(days=days), verify_state=state)


def test_companies_worth_a_pitch():
    today = date(2026, 12, 15)
    jobs = [_j("Old Co"), _j("Live Co", state="active"), _j("New Co", days=5), _j("Low Co", score=30),
            _j("Applied Co", status="Applied"), _j("Applied Co", days=90), _j("Skipped Co", status="Not Interested"),
            _j("Skipped Co"), _j("Pitched Co", source="pitch", status="Shortlisted"), _j("Pitched Co"),
            _j(PROFILE["employment"][0]["company"]), _j("Senior Co", status="Not Interested", id=7)]
    people = [{"name": "A", "company": "Friends Ltd"}, {"name": "B", "company": "Friends Ltd"},
              {"name": "C", "company": "Lonely Ltd"}]
    out = pitch.suggestions(jobs, PROFILE, people, today, said_no={7: "Too senior"})
    assert [s["company"] for s in out] == ["Senior Co", "Old Co", "Friends Ltd"]
    assert "too senior" in out[0]["why"] and "probably filled" in out[1]["why"] and "2 people" in out[2]["why"]
    assert {s["role"] for s in out} == {PROFILE["current_designation"]}


def test_the_page(db):
    main.app.dependency_overrides[main.get_db] = lambda: db
    try:
        c = TestClient(main.app, client=("127.0.0.1", 50000))
        assert "Why this company" in c.get("/pitch?company=Acme").text
        r = c.post("/pitch", data={"company": "Acme", "why": "short"})
        assert "the one line only you can write" in r.text and 'value="Acme"' in r.text
        r = c.post("/pitch", data={"company": "Acme", "why": WHY, "email": "hr@acme.example"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].endswith("#cv")
        page = c.get(r.headers["location"].split("#")[0]).text
        assert "A pitch: there's no advertised opening" in page and "Only the alert email" not in page
        assert "Your pitches" in c.get("/pitch").text
    finally:
        main.app.dependency_overrides.clear()


def _entry(slug, name, grade, refs, industry, experts=3):
    badge = f'<span class="badge align-text-top bg_x">{grade}</span>' if grade else ""
    return (f'<a class="row" aria-label="Go to reseller" href="/partners/{slug}?country_id=101"><div><h5 class="m-0">'
            f'<span>{name}</span> {badge}</h5></div><div class="stat_ref"><div>{refs} References</div>'
            f'6 <span class="text-muted">{industry}</span><br/></div><div class="stat_cert"><div>{experts} Certified '
            f'Experts</div>2 <span class="text-muted">Certified v18</span></div></a>')


LIST = (_entry("big-it-7", "Big IT", "Gold", 120, "IT / Communication / Marketing", experts=12)
        + _entry("makers-co-99", "Makers &amp; Co", "Ready", 8, "Manufacturing / Maintenance")
        + _entry("browseinfo-5", "Browseinfo", "Gold", 102, "Manufacturing / Maintenance"))


def test_the_directory_keeps_each_partners_details(monkeypatch, tmp_path):
    from app.sources import odoo_partners as op
    monkeypatch.setattr(op, "CACHE", tmp_path / "odoo_partners.json")
    d = op.details(LIST)["/partners/makers-co-99"]
    assert d == {"name": "Makers & Co", "grade": "Ready", "references": 8, "experts": 3,
                 "industries": [[6, "Manufacturing / Maintenance"]]}

    def get(url, timeout=None):
        if url.endswith("india-101"):
            return SimpleNamespace(text=LIST)
        if "/page/" in url:
            return SimpleNamespace(text="")
        return SimpleNamespace(text=f'<a href="https://{url.rsplit("/", 1)[-1]}.example">site</a>')
    monkeypatch.setattr(op, "_get", get)
    partners = op.partner_sites(countries=["india-101"])
    makers = next(p for p in partners if p["site"] == "https://makers-co-99.example")
    assert makers["name"] == "Makers & Co" and makers["grade"] == "Ready"
    assert makers["profile"] == "https://www.odoo.com/partners/makers-co-99"


def test_the_partner_list_is_saved_where_its_folder_doesnt_exist_yet(monkeypatch, tmp_path):
    """GitHub's daily run starts without the shared folder (it isn't in the saved copy): 22-26 Dec every partner-site
    search there failed with FileNotFoundError and found nothing from the best source."""
    from app.sources import odoo_partners as op
    monkeypatch.setattr(op, "CACHE", tmp_path / "users-parent" / "shared" / "odoo_partners.json")

    def get(url, timeout=None):
        if url.endswith("india-101"):
            return SimpleNamespace(text=LIST)
        if "/page/" in url:
            return SimpleNamespace(text="")
        return SimpleNamespace(text=f'<a href="https://{url.rsplit("/", 1)[-1]}.example">site</a>')
    monkeypatch.setattr(op, "_get", get)
    assert op.partner_sites(countries=["india-101"])
    assert op.cached("india-101")  # saved, so the next run in the same place reads it instead of crawling


def test_odoo_partners_worth_a_pitch(monkeypatch, tmp_path):
    import json
    from app.sources import odoo_partners as op
    monkeypatch.setattr(op, "CACHE", tmp_path / "odoo_partners.json")
    p = copy.deepcopy(PROFILE)
    p["skills"]["functional"] = ["sales", "inventory", "manufacturing"]
    assert pitch.odoo_partners(p, [])["list"] == []  # not read yet: the page explains the daily search reads it
    about = op.details(LIST)
    partners = [{**about[f"/partners/{s}"], "site": f"https://{s}.example", "profile": f"https://www.odoo.com/partners/{s}"}
                for s in ("big-it-7", "makers-co-99", "browseinfo-5")]
    (tmp_path / "odoo_partners.json").write_text(json.dumps({"countries": {"india-101": {"fetched": 1797300000,
                                                                                          "partners": partners}}}))
    out = pitch.odoo_partners(p, [SimpleNamespace(company="Browseinfo Pvt Ltd")])
    assert out["country"] == "India" and out["read"]
    names = [s["company"] for s in out["list"]]
    assert names == ["Makers & Co", "Big IT"]  # your industry first; Browseinfo is already in your list
    assert "clients in Manufacturing / Maintenance" in out["list"][0]["why"]
    assert out["list"][1]["why"] == "Gold Odoo partner, 120 clients, 12 certified experts."
    assert out["list"][0]["website"] == "https://makers-co-99.example"
    other = copy.deepcopy(PROFILE)
    other.update(current_designation="Staff Nurse", skills={"technical": ["patient care"], "functional": []})
    monkeypatch.setattr("app.fields.is_odoo", lambda profile: profile is p)
    assert pitch.odoo_partners(other, []) is None
