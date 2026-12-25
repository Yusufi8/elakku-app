"""Generated documents contain only facts from the person's own profile (Phase 1 audit, finding C1).

Before the fix, every Odoo profile got the original user's facts: "Strong in Python, Odoo ORM, XML and QWeb",
"including internship experience", "Odoo 16 Enterprise", an invented "Odoo Developer Intern" job, and
"Your posting asks for Python, Odoo ORM, XML, QWeb and PostgreSQL" for postings that asked for none of them."""
import json
import re
from types import SimpleNamespace

import pytest

from app.letters import application_answers, application_email, cover_letter, outreach, portal_kit
from app.resume import build_cv, never_claim_hits, unsupported_skills

FUNCTIONAL = {
    "name": "Meera R", "current_designation": "Odoo Functional Consultant",
    "contact": {"email": "m@example.com", "location": "Pune, India"},
    "employment": [{"company": "Gamma ERP", "title": "Odoo Functional Consultant", "start": "2024-01", "end": None,
                    "highlights": [{"text": "Gathered sales requirements and configured quotation templates.", "tags": []},
                                   {"text": "Trained purchase users on approval rules.", "tags": []}]}],
    "education": [], "projects": [],
    "skills": {"technical": ["odoo"], "functional": ["sales", "purchase"], "partial": [], "tools": []},
    "exclusions": [], "review_flags": [],
    "locations": {"current_working": "Pune, Maharashtra, India", "willing_to_relocate": "No", "remote_preference": ""},
}
JOB = SimpleNamespace(title="Odoo Functional Consultant", company="Acme", location="Pune, India", work_arrangement="onsite",
                      description="We need a consultant who can talk to clients.", salary_currency="", salary_text="")
NOT_HERS = ["python", "qweb", "xml", "odoo orm", "postgresql", "intern", "odoo 16", "enterprise", "techno-functional",
            "visa sponsorship"]


def documents(profile, key):
    cv, _ = build_cv(profile, key, 2, JOB.title, JOB.description, JOB.location)
    return "\n".join([cv.headline, cv.summary, cover_letter(profile, JOB, cv), json.dumps(application_email(profile, JOB, cv)),
                      json.dumps(outreach(profile, JOB)), json.dumps(application_answers(profile, JOB)["answers"]),
                      json.dumps(portal_kit(profile))]).lower()


@pytest.mark.parametrize("key", ["developer", "techno_functional", "international"])
def test_functional_consultant_gets_no_claims_from_other_profiles(key):
    text = documents(FUNCTIONAL, key)
    assert not [w for w in NOT_HERS if re.search(rf"\b{re.escape(w)}\b", text)]
    cv, _ = build_cv(FUNCTIONAL, key, 2)
    assert cv.headline == "Odoo Functional Consultant"


def test_odoo_profile_with_no_modules_or_jobs_still_builds():
    bare = {**FUNCTIONAL, "employment": [], "skills": {"technical": ["odoo"], "functional": [], "partial": [], "tools": []}}
    cv, _ = build_cv(bare, "developer", 1)
    assert cv.summary == "Odoo Functional Consultant."


def test_relocation_and_remote_are_mentioned_only_when_the_profile_says_so():
    assert "relocation" not in build_cv(FUNCTIONAL, "international", 2)[0].summary
    willing = {**FUNCTIONAL, "locations": {**FUNCTIONAL["locations"], "willing_to_relocate": "Yes, with sponsorship",
                                           "remote_preference": "Open to remote roles"}}
    summary = build_cv(willing, "international", 2)[0].summary
    assert summary.endswith("Based in Pune, India; open to remote work and to relocation with employment visa sponsorship.")


def test_truth_check_spots_skills_and_never_claim_topics():
    assert unsupported_skills("Strong in Python, QWeb and Sales.", FUNCTIONAL) == ["python", "qweb"]
    ruled = {**FUNCTIONAL, "exclusions": ["SAP integration was never finished: never claim it"]}
    assert never_claim_hits("Built an SAP integration for payroll.", ruled) == ["sap integration"]
    with_sap = {**ruled, "projects": [{"name": "Payroll bridge", "where": "Gamma ERP", "summary": "SAP integration pilot.",
                                       "tags": []}]}
    with pytest.raises(ValueError, match="never to be claimed"):
        build_cv(with_sap, "developer", 2)
