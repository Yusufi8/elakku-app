"""Other professions: fields, skills, scoring, CVs, letters and job search work for a nurse or a marketer,
while Odoo profiles keep the original rules unchanged."""
import json
from types import SimpleNamespace

import pytest

from app import discovery, fields
from app.base_cvs import choose_base
from app.extract import SKILLS, extract
from app.letters import application_answers, cover_letter, outreach, portal_kit
from app.profile_form import apply_profile_form
from app.resume import build_cv
from app.scoring import score_job
from app.sources.alerts import GENERIC_JOB_WORDS
from tests.fixtures.profiles import MARKETER, NURSE
from tests.test_letters import PROFILE as ODOO_PROFILE


def job(title, desc, loc="Madurai, Tamil Nadu", **kw):
    base = dict(title=title, description=desc, location=loc, work_arrangement="onsite", salary_currency="",
                salary_min_annual=None, salary_max_annual=None, experience_min_years=None, sponsorship="unstated",
                relocation="unstated", company="Acme Hospital")
    return SimpleNamespace(**{**base, **kw})


def score(profile, j):
    return score_job(j, extract(j.description, j.title, j.location, vocab=fields.vocabulary(profile)), profile)


def test_fields_are_worked_out_from_the_profile():
    assert fields.field_ids(NURSE) == ["healthcare"]
    assert fields.field_ids(MARKETER) == ["marketing"]
    assert fields.is_odoo(ODOO_PROFILE) and fields.vocabulary(ODOO_PROFILE) is fields.ODOO_VOCAB
    assert set(SKILLS) <= set(fields.ODOO_VOCAB) and "sap" in fields.ODOO_VOCAB  # plus what ERP postings also ask for
    chosen = {**MARKETER, "preferences": {**MARKETER["preferences"], "fields": ["sales"]}}
    assert fields.field_ids(chosen) == ["sales"]


def test_vocabulary_has_the_persons_own_skills():
    vocab = fields.vocabulary(NURSE)
    assert "patient care" in vocab and "python" not in vocab
    assert "medication administration" in extract("Experience in medication administration.", vocab=vocab).required_skills


def test_nurse_scores_nursing_jobs_high_and_other_fields_low():
    icu = score(NURSE, job("Staff Nurse - ICU", "BLS certified. ICU patient care, vital signs, medication administration. "
                                               "Infection control. ACLS preferred.", experience_min_years=1))
    assert icu.total >= 80 and icu.recommendation == "Strong apply" and not icu.missing_required
    odoo = score(NURSE, job("Odoo Developer", "Python, Odoo ORM, PostgreSQL.", "Bengaluru"))
    assert odoo.total < 45 and odoo.criteria[1].points == 0 and odoo.criteria[0].points == 0
    senior = score(NURSE, job("Senior Nursing Superintendent", "10 years experience leading nurses.", experience_min_years=10))
    assert senior.criteria[2].points == 4


def test_related_field_gets_partial_credit():
    r = score(MARKETER, job("Sales Executive", "B2B sales, lead generation and cold calling.", "Pune"))
    assert r.criteria[1].points == 10 and "close to your field" in r.criteria[1].reasons[0]


def test_preferred_city_not_chennai_by_default():
    r = score(MARKETER, job("Digital Marketing Executive", "SEO and Google Ads.", "Chennai"))
    assert "Chennai" not in r.criteria[4].reasons[0] or "preferred" not in r.criteria[4].reasons[0]
    assert score(MARKETER, job("Digital Marketing Executive", "SEO", "Mumbai")).criteria[4].reasons[0].startswith("Mumbai")


def test_cv_and_letters_have_no_odoo_wording():
    j = job("Staff Nurse - ICU", "ICU patient care, BLS, vital signs.")
    key, _ = choose_base(j.title, j.location, j.work_arrangement, j.description, NURSE)
    assert key == "general"
    cv, meta = build_cv(NURSE, key, 2, j.title, j.description, j.location)
    text = "\n".join([cv.plain_text(), cover_letter(NURSE, j, cv), json.dumps(application_answers(NURSE, j)),
                      json.dumps(outreach(NURSE, j)), json.dumps(portal_kit(NURSE))])
    assert "odoo" not in text.lower() and "python" not in text.lower()
    assert cv.headline == "Staff Nurse | ICU Nurse" and cv.summary.startswith("Staff Nurse with")
    assert cv.skills[0][0] == "Core skills" and "ACLS (basic)" in cv.skills[0][1]
    assert "Cared for up to 6 ICU patients" in cover_letter(NURSE, j, cv)
    abroad = choose_base("Staff Nurse", "Dubai, UAE", "onsite", "", NURSE)[0]
    assert abroad == "general_international"


def test_fresher_without_jobs_still_gets_a_cv():
    fresher = {**NURSE, "employment": [], "current_designation": "B.Sc Nursing graduate"}
    cv, _ = build_cv(fresher, "general", 1)
    assert cv.summary.startswith("B.Sc Nursing graduate.") and cv.experience == []
    j = job("Staff Nurse", "Patient care")
    assert "I am a B.Sc Nursing graduate." in cover_letter(fresher, j, cv)


def test_search_follows_target_roles(tmp_path, monkeypatch):
    cfg = discovery.config_for(NURSE)
    assert not cfg["sources"]["odoo_partners"]["enabled"] and cfg["sources"]["shine"]["queries"] == ["staff-nurse-jobs", "icu-nurse-jobs"]
    assert discovery.title_relevant("ICU Staff Nurse", cfg)[0] and not discovery.title_relevant("Odoo Developer", cfg)[0]
    assert discovery.config_for(ODOO_PROFILE) is discovery.DEFAULT_CONFIG
    # A new install follows the profile; an older settings file keeps what it says.
    monkeypatch.setattr(discovery, "CONFIG_PATH", tmp_path / "sources.json")
    monkeypatch.setattr("app.profile.load_profile", lambda: MARKETER)
    auto = discovery.load_config()
    assert auto["auto"] and any("marketing" in p for p in auto["title_include"])
    (tmp_path / "sources.json").write_text(json.dumps({"title_include": ["odoo"]}))
    assert discovery.load_config()["title_include"] == ["odoo"]


def test_profile_form_saves_chosen_fields():
    p = apply_profile_form(json.loads(json.dumps(MARKETER)), {"prefs.fields_shown": "1", "prefs.field.sales": "1",
                                                               "prefs.field.marketing": "1"})
    assert p["preferences"]["fields"] == ["marketing", "sales"]
    p = apply_profile_form(p, {"prefs.fields_shown": "1"})
    assert p["preferences"]["fields"] == [] and fields.field_ids(p) == ["marketing"]  # back to automatic


@pytest.mark.parametrize("title", ["Staff Nurse", "Primary Teacher", "Accounts Executive", "Graphic Designer"])
def test_alert_emails_recognise_other_job_titles(title):
    assert GENERIC_JOB_WORDS.search(title)
