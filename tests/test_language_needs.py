"""A job that needs a language you don't speak is blocked, with the reason; one that only welcomes it is a note."""
from types import SimpleNamespace as N

import pytest

from app.scoring import language_needs

ME = {"languages": ["English (fluent)", "Hindi (fluent)", "Tamil (native)", "Urdu (native)"]}


@pytest.mark.parametrize("title, text, need, nice", [
    ("Odoo Functional Consultant (German Speaking)", "", ["German"], []),
    ("Odoo Developer", "You speak fluent German and good English.", ["German"], []),
    ("Odoo Developer", "German is a plus. English required.", [], ["German"]),
    ("Berater", "Sehr gute Deutschkenntnisse in Wort und Schrift", ["German"], []),       # the German original
    ("Analyste", "Maîtrise du français exigée.", ["French"], []),                         # the French original
    ("Analyst", "Arabic speaker preferred", [], ["Arabic"]),
    ("Odoo Developer", "Our team is based in Germany and works with German clients.", [], []),  # not about speaking
    ("Analyst", "Excellent communication skills in English and Hindi.", [], []),          # languages you have
])
def test_language_needs(title, text, need, nice):
    assert language_needs(N(title=title, description=text), ME) == (need, nice)


def test_the_original_text_of_a_translated_job_counts_too():
    job = N(title="Consultant", description="You advise customers on Odoo.",
            description_original="Sie beraten Kunden zu Odoo. Fließend Deutsch ist ein Muss.")
    assert language_needs(job, ME) == (["German"], [])


def test_a_job_needing_another_language_is_never_recommended(monkeypatch):
    from app.extract import extract
    from app.scoring import score_job
    from tests.test_resume import PROFILE
    job = N(title="Odoo Developer", location="Berlin, Germany", work_arrangement="onsite", description=(
        "We build Odoo modules in Python and PostgreSQL. Fluent German is required for our customers. ") * 3,
        salary_min_annual=None, salary_max_annual=None, salary_currency="", experience_min_years=None,
        sponsorship="", relocation="")
    r = score_job(job, extract(job.description, job.title, job.location), {**PROFILE, "languages": ME["languages"]})
    assert r.recommendation == "Skip (blocked)" and any("Needs German" in b for b in r.hard_blockers)


def test_a_tool_you_use_counts_when_a_job_asks_for_it():
    from app.extract import extract
    from app.fields import vocabulary
    from app.scoring import score_job
    from tests.test_resume import PROFILE
    job = N(title="Odoo Developer", location="Chennai, India", work_arrangement="onsite", description=(
        "Build Odoo modules in Python. You track your work in Jira and test APIs with Postman. ") * 3,
        salary_min_annual=None, salary_max_annual=None, salary_currency="", experience_min_years=None, sponsorship="", relocation="")
    ex = extract(job.description, job.title, job.location, vocab=vocabulary(PROFILE))
    without = score_job(job, ex, {**PROFILE, "skills": {**PROFILE["skills"], "tools": []}})
    with_jira = score_job(job, ex, {**PROFILE, "skills": {**PROFILE["skills"], "tools": ["Jira"]}})
    assert "jira" in without.missing_required + without.missing_preferred and "jira" in with_jira.matching_skills
