from types import SimpleNamespace

from app.extract import extract
from app.services import apply_extraction
from app.scoring import classify_region, score_job

PROFILE = {
    "name": "Test", "current_designation": "Odoo Developer",
    "employment": [{"company": "A", "title": "Odoo Developer", "start": "2025-06", "end": None}],
    "skills": {"technical": ["python", "odoo", "odoo orm", "xml", "postgresql", "qweb", "git", "javascript", "rest api"],
               "functional": ["sales", "purchase", "inventory", "manufacturing", "invoicing"],
               "partial": ["owl"]},
    "preferences": {"salary_min_inr_annual": 400000, "salary_target_inr_annual": 500000},
}


def make_job(**kw):
    base = dict(title="", location="", work_arrangement="unknown", description="", salary_currency="",
                salary_min_annual=None, salary_max_annual=None, salary_text="", experience_min_years=None,
                experience_text="", sponsorship="unstated", relocation="unstated")
    base.update(kw)
    job = SimpleNamespace(**base)
    apply_extraction(job)
    return job


def score(job):
    return score_job(job, extract(job.description, job.title, job.location), PROFILE)


def test_strong_chennai_odoo_developer():
    job = make_job(title="Odoo Developer", location="Chennai, India",
                   description="Requirements\n1-3 years Odoo 16 development\nPython, ORM, XML, QWeb, PostgreSQL\n"
                               "Sales, Purchase, Inventory\nSalary: 30,000 - 70,000 per month")
    r = score(job)
    assert r.total >= 80, r.summary
    assert r.recommendation == "Strong apply"
    assert not r.hard_blockers


def test_senior_role_scores_lower():
    job = make_job(title="Senior Odoo Architect", location="Chennai, India",
                   description="8+ years of Odoo experience leading teams. Python, ORM.")
    r = score(job)
    assert r.total < 75
    assert any("8+" in c for c in r.concerns)


def test_us_remote_without_work_rights_is_blocked():
    job = make_job(title="Odoo Developer", location="Remote, United States", work_arrangement="remote",
                   description="Python, Odoo. Candidates must have the right to work in the US. We do not sponsor.")
    r = score(job)
    assert r.hard_blockers
    assert r.recommendation == "Skip (blocked)"


def test_missing_optional_skill_does_not_sink_good_job():
    job = make_job(title="Odoo Developer", location="Remote, India", work_arrangement="remote",
                   description="Requirements\nPython, Odoo ORM, XML, PostgreSQL\nNice to have\nDocker\nOdoo.sh")
    r = score(job)
    assert "docker" in r.missing_preferred
    assert r.total >= 70


def test_low_salary_flagged():
    job = make_job(title="Odoo Developer", location="Kochi, India",
                   description="Odoo, Python. Salary: 15,000 - 25,000 per month")
    r = score(job)
    assert any("below your minimum" in c for c in r.concerns)


def test_region_classification():
    assert classify_region("Chennai, Tamil Nadu", "onsite") == "chennai"
    assert classify_region("Bengaluru", "remote") == "remote_india"
    assert classify_region("Dubai, UAE", "onsite") == "uae"
    assert classify_region("Remote", "remote") == "remote_unknown"


LOC_PROFILE = dict(PROFILE, locations={"current_working": "Coimbatore, Tamil Nadu, India"})


def score_with(job, profile):
    return score_job(job, extract(job.description, job.title, job.location), profile)


def criterion(r, name):
    return next(c for c in r.criteria if c.name == name)


def test_current_city_needs_no_relocation():
    r = score_with(make_job(title="Odoo Developer", location="Coimbatore, India", description="Odoo, Python"), LOC_PROFILE)
    assert criterion(r, "Location / work arrangement").points == 10
    other = score_with(make_job(title="Odoo Developer", location="Pune, India", description="Odoo, Python"), LOC_PROFILE)
    assert "relocation from Coimbatore" in criterion(other, "Location / work arrangement").reasons[0]


def test_remote_from_india_is_not_blocked_by_no_sponsorship():
    job = make_job(title="Odoo Developer", location="Remote, Netherlands", work_arrangement="remote",
                   description="Open to candidates based in India. We do not sponsor visas. Python, Odoo.")
    r = score_with(job, LOC_PROFILE)
    assert not r.hard_blockers
    assert criterion(r, "Sponsorship / relocation").points == 5


def test_abroad_onsite_without_sponsorship_is_blocked():
    job = make_job(title="Odoo Developer", location="London, United Kingdom",
                   description="Python, Odoo. We are unable to sponsor visas.")
    assert score_with(job, LOC_PROFILE).hard_blockers


def test_posting_language():
    from app.scoring import posting_language
    assert posting_language("Odoo ERP-Consultant (M/W/D)", "") == "German"
    assert posting_language("Business Analyst - Odoo (H/F)", "") == "French"
    assert posting_language("Analista Funzionale ERP Odoo", "") == "Italian"
    assert posting_language("Odoo Developer", "We build ERP for clients") == ""


def test_unclear_where_you_can_work_from_is_never_a_strong_apply():
    """A remote job that doesn't say whether people in India can do it: worth applying, but checked first."""
    desc = ("Requirements\n1-3 years Odoo 16 development\nPython, ORM, XML, QWeb, PostgreSQL\nSales, Purchase, Inventory\n"
            "You will build custom modules, QWeb reports and integrations with the functional team, and support users. "
            "Fully remote role.")
    r = score(make_job(title="Odoo Developer", location="Remote", work_arrangement="remote", description=desc))
    assert r.total >= 75 and r.recommendation == "Apply", r.summary
    assert any("working from India" in c for c in r.concerns)
    r = score(make_job(title="Odoo Developer", location="Remote", work_arrangement="remote",
                       description=desc + " Open to candidates in India."))
    assert r.recommendation == "Strong apply"  # once the posting says India is fine, it is
