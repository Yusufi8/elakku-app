import copy

import pytest

from app.base_cvs import choose_base
from app.profile import highlights
from app.resume import _assert_truthful, build_cv

PROFILE = {
    "name": "Test Person", "current_designation": "Odoo Developer",
    "contact": {"email": "t@example.com", "location": "Chennai, India"},
    "employment": [
        {"company": "Now Co", "title": "Odoo Developer", "start": "2026-04", "end": None, "highlights": [
            {"text": "Built QWeb PDF reports for export packing.", "tags": ["dev"]},
            {"text": "Trained Sales and Inventory users on new workflows.", "tags": ["tf"]},
            {"text": "Implemented REST API endpoints in Python and tested them with Postman.", "tags": ["dev"]},
            {"text": "Wrote PostgreSQL queries to debug stock moves.", "tags": ["dev"]},
            {"text": "Mapped purchase approval requirements with users.", "tags": ["tf"]},
        ]},
        {"company": "Then Co", "title": "Odoo Developer Intern", "start": "2025-06", "end": "2026-04", "highlights": [
            {"text": "Customized invoices with Python and XML.", "tags": ["dev"]},
        ]},
    ],
    "education": [{"degree": "MCA", "institution": "Uni", "years": "2025-2027"}],
    "projects": [{"name": "Packing Reports", "where": "Now Co", "summary": "QWeb reports.", "tags": ["dev"]}],
    "skills": {"technical": ["python", "odoo", "xml", "qweb", "postgresql", "rest api", "postman"],
               "functional": ["sales", "inventory", "purchase"], "partial": ["owl"], "tools": ["VS Code"]},
    "exclusions": ["Tally integration is incomplete: never present it as a completed project"],
    "review_flags": [],
    "preferences": {"salary_min_inr_annual": 400000, "salary_target_inr_annual": 500000},
}

JD = "Requirements\nREST API integrations in Python\nPostgreSQL\nNice to have\nDocker"


def all_bullets(cv):
    return [b for job in cv.experience for b in job["bullets"]]


def test_tailoring_puts_relevant_bullets_first():
    cv, meta = build_cv(PROFILE, "developer", 2, "Odoo Developer", JD, "Chennai")
    assert cv.experience[0]["bullets"][0].startswith("Implemented REST API")
    assert "docker" in meta.keywords_not_claimed
    assert "docker" not in cv.plain_text().lower()


def test_every_bullet_is_verbatim_from_profile():
    source = {h["text"] for j in PROFILE["employment"] for h in highlights(j)}
    for pages in (1, 2):
        cv, _ = build_cv(PROFILE, "techno_functional", pages, "Odoo Consultant", JD, "Chennai")
        assert set(all_bullets(cv)) <= source


def test_job_order_and_titles_never_change():
    cv, _ = build_cv(PROFILE, "developer", 2, "Senior Odoo Architect", JD, "Chennai")
    assert [j["company"] for j in cv.experience] == ["Now Co", "Then Co"]
    assert cv.experience[0]["title"] == "Odoo Developer"


def test_one_page_limits_and_records_omissions():
    cv, meta = build_cv(PROFILE, "developer", 1, "Odoo Developer", JD, "Chennai")
    assert len(cv.experience[0]["bullets"]) == 5
    assert any("one-page" in o["why"] for o in meta.omitted)


def test_truth_check_rejects_invented_bullet_and_tally():
    cv, _ = build_cv(PROFILE, "developer", 2)
    bad = copy.deepcopy(cv)
    bad.experience[0]["bullets"].append("Led a team of 10 developers.")
    with pytest.raises(ValueError):
        _assert_truthful(bad, PROFILE)
    tally = copy.deepcopy(cv)
    tally.summary += " Delivered a Tally integration."
    with pytest.raises(ValueError):
        _assert_truthful(tally, PROFILE)


def test_experience_gap_is_reported_not_hidden():
    _, meta = build_cv(PROFILE, "developer", 2, "Odoo Developer", "Requirements\n3+ years of Odoo development", "Chennai")
    assert any("3+ years" in c for c in meta.concerns)


def test_choose_base():
    assert choose_base("Odoo Developer", "Chennai", "onsite")[0] == "developer"
    assert choose_base("Odoo Techno-Functional Consultant", "Chennai", "onsite")[0] == "techno_functional"
    assert choose_base("Odoo Developer", "Dubai, UAE", "onsite")[0] == "international"


def test_summary_uses_truthful_experience_wording_and_current_city():
    profile = dict(PROFILE, locations={"current_working": "Coimbatore, Tamil Nadu, India"})
    cv, _ = build_cv(profile, "international", 2)
    assert "of professional Odoo development experience." in cv.summary and "internship" not in cv.summary
    assert "2 years" not in cv.summary and "2+ years" not in cv.summary
    assert "Based in Coimbatore, India" in cv.summary
    assert cv.contact_line.startswith("Coimbatore")


def test_a_cv_without_a_job_has_one_title_for_its_kind():
    targeting = {**PROFILE, "current_designation": "Odoo Techno-Functional Consultant",
                 "preferences": {"target_roles": ["Odoo Developer", "Odoo Techno-Functional Consultant"]}}
    assert build_cv(targeting, "developer", 2)[0].headline == "Odoo Developer"
    assert build_cv(targeting, "techno_functional", 2)[0].headline == "Odoo Techno-Functional Consultant"
    cv, _ = build_cv(targeting, "international", 2)
    assert "|" not in cv.headline and cv.experience[0]["title"] == "Odoo Developer"  # job titles stay official
    # Without a developer target role, only the person's own title: no role they didn't ask for.
    assert build_cv(PROFILE, "developer", 2)[0].headline == "Odoo Developer"


def test_a_summary_written_in_the_profile_leads_every_cv():
    import copy
    p = copy.deepcopy(PROFILE)
    p["summary"] = "Odoo developer who supports users and ships tested Odoo changes."
    assert build_cv(p, "developer", 2)[0].summary == p["summary"]
    assert build_cv(p, "international", 2)[0].summary.startswith(p["summary"] + " ")  # plus where they can work
    p["employment"][-1]["title"] = "Odoo Technical Trainee"
    p.pop("summary")
    assert "trainee" not in build_cv(p, "developer", 2)[0].summary  # the summary is who you are, not training


TF = {**PROFILE, "current_designation": "Odoo Techno-Functional Consultant",
      "preferences": {"target_roles": ["Odoo Developer", "Odoo Technical Consultant", "Odoo Functional Consultant",
                                       "ERP Administrator", "ERP Support Engineer", "ERP Consultant"]}}


@pytest.mark.parametrize("title, headline", [
    ("ERP Administrator", "ERP Administrator"),
    ("Sr. ERP Support Engineer (Remote)", "ERP Support Engineer"),        # seniority and noise left out
    ("Odoo Functional Consultant/ Implementor", "Odoo Functional Consultant/Implementor"),
    ("Odoo Technical Consultant", "Odoo Technical Consultant"),
    ("Python Odoo Developer - 2 yrs", "Python Odoo Developer"),
    ("Senior ERP Developer", "ERP Developer"),
    ("Odoo Team Lead", "Odoo Techno-Functional Consultant"),             # not a role you chose: your own title
    ("Accounting Odoo Consultant (M/F)", "Accounting Odoo Consultant"),  # the post's role, in its words
    ("Junior Python Engineer", "Python Engineer"),
    ("Head of Odoo", "Odoo Techno-Functional Consultant"),               # not a role: your own title
    ("Sr. Odoo Techno-Functional Consultant (Remote)", "Odoo Techno-Functional Consultant"),
    ("ODOO TECHNICAL EXPERT", "Odoo Technical Expert"),                   # capitals as a heading reads them
    ("SR. ERP CONSULTANT", "ERP Consultant"),
    ("Junior Developer", "Odoo Developer"),                               # a bare "Developer": your developer title
])
def test_one_title_the_posts_role_or_yours(title, headline):
    from app.resume import job_headline, main_title, post_headline
    assert (post_headline(title) or job_headline(title, TF) or main_title(TF, title)) == headline


def test_every_new_cv_gets_the_jobs_role_as_its_headline_without_ai():
    cv, _ = build_cv(TF, "techno_functional", 2, "ERP Administrator", "We need an ERP administrator for Odoo.")
    assert cv.headline == "ERP Administrator"
    assert cv.experience[0]["title"] == "Odoo Developer"  # your job titles stay as they were
    # A role you didn't choose gets your own title.
    assert build_cv(TF, "techno_functional", 2, "Odoo Team Lead", "Lead a team.")[0].headline == "Odoo Techno-Functional Consultant"


def test_nothing_is_said_twice_on_a_cv():
    profile = copy.deepcopy(TF)
    profile["skills"]["tools"] = ["Postman", "VS Code"]
    profile["projects"] = PROFILE["projects"] + [
        {"name": "Hobby ERP", "where": "personal project", "summary": "A small Odoo module.", "tags": ["dev"]}]
    cv, meta = build_cv(profile, "developer", 2, "Odoo Developer", "Odoo developer, Python, Postman.")
    named = [i for _, items in cv.skills for i in items]
    assert named.count("Postman") == 1  # in one skill group only
    assert [p["name"] for p in cv.projects] == ["Hobby ERP"]  # "Packing Reports" is already an experience bullet
    assert any("already described" in o["why"] for o in meta.omitted)
    assert cv.headline == "Odoo Developer"  # one title


@pytest.mark.parametrize("title, description, functional", [
    ("Odoo Functional Consultant", "", True),
    ("Odoo Techno-Functional Consultant", "", False),
    ("Odoo Functional and Technical Consultant", "", False),
    ("Odoo Implementation Executive", "Python is not required. This is a functional role.", True),
    ("Odoo Implementation Executive", "No coding needed.", True),
    ("Odoo Implementation Executive", "Coding is needed.", False),
    ("Odoo Developer", "Strong Python required.", False),
])
def test_functional_roles_are_recognised(title, description, functional):
    from app.resume import functional_role
    assert functional_role(title, description) is functional


def test_a_functional_role_leads_with_work_done_with_users():
    p = copy.deepcopy(PROFILE)
    p["summary"] = "Odoo developer who ships tested Odoo changes."
    p["summary_functional"] = "Odoo consultant who trains Sales and Inventory users."
    jd = "Configure Sales and Inventory, train users.\nPython is not required: this is a functional role."
    cv, _ = build_cv(p, "techno_functional", 2, "Odoo Implementation Executive", jd, "Chennai")
    bullets = cv.experience[0]["bullets"]
    assert bullets[0].startswith("Trained Sales and Inventory users")
    assert bullets.index("Mapped purchase approval requirements with users.") < bullets.index(
        "Implemented REST API endpoints in Python and tested them with Postman.")
    assert cv.summary == p["summary_functional"]
    assert build_cv(p, "techno_functional", 2, "Odoo Developer", "Python and QWeb.", "Chennai")[0].summary == p["summary"]


def test_languages_the_job_names_come_first():
    p = {**PROFILE, "languages": ["English (fluent)", "Hindi (fluent)", "Tamil (native)"]}
    cv, _ = build_cv(p, "developer", 2, "Odoo Consultant", "Spoken Tamil and English for floor staff.", "Chennai")
    assert cv.languages == ["Tamil (native)", "English (fluent)", "Hindi (fluent)"]
    assert build_cv(p, "developer", 2)[0].languages == p["languages"]
