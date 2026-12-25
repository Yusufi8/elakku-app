"""A new person's first minutes: their profile from LinkedIn's copy of their data (or a CV), then a few questions
(what, where, how they want to work, pay, notice, companies to skip) that change which jobs they're shown."""
import copy
import io
import zipfile
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import chat, cvimport, linkedin_export, main, morning, network
from app.db import Job
from app.extract import Extracted
from app.scoring import score_job
from tests.test_morning import DESCRIPTION, add, db  # noqa: F401  (the morning tests' database)
from tests.test_resume import PROFILE

POSITIONS = '''Company Name,Title,Description,Location,Started On,Finished On
Browseinfo Pvt Ltd,Odoo Developer,"Built 12 custom Odoo modules for retail clients.
- Cut month-end close from 5 days to 2",Chennai,Mar 2023,
Acme Analytics,Junior Python Developer,,Bengaluru,Jun 2021,Feb 2023
'''
PROFILE_CSV = '''First Name,Last Name,Maiden Name,Address,Birth Date,Headline,Summary,Industry,Zip Code,Geo Location,Twitter Handles,Websites,Instant Messengers
Asha,Kumar,,,,Odoo Developer | Python,Odoo developer with three years of ERP work.,IT Services,,"Chennai, Tamil Nadu, India",,,
'''
CONNECTIONS = '''Notes:
"When exporting your connection data, you may notice that some of the email addresses are missing."

First Name,Last Name,URL,Email Address,Company,Position,Connected On
Priya,Raman,https://www.linkedin.com/in/priya,priya@example.com,Browseinfo,Talent Acquisition,01 Mar 2025
'''


def export_zip(**extra) -> bytes:
    files = {"Profile.csv": PROFILE_CSV, "Positions.csv": POSITIONS,
             "Education.csv": "School Name,Start Date,End Date,Notes,Degree Name,Activities\nAnna University,2017,2021,,B.E. Computer Science,\n",
             "Skills.csv": "Name\nPython\nOdoo\nPostgreSQL\n", "Email Addresses.csv": "Email Address,Confirmed,Primary,Updated On\nasha@example.com,Yes,Yes,\n",
             "Connections.csv": CONNECTIONS, **extra}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(f"Basic_LinkedInDataExport_12-12-2026/{name}", text)
    return buf.getvalue()


def test_linkedins_export_becomes_a_profile_draft_word_for_word():
    basic, fields, people, notes = linkedin_export.read(export_zip())
    assert basic["name"] == "Asha Kumar" and basic["email"] == "asha@example.com"
    assert fields["location"] == "Chennai, Tamil Nadu, India"
    first, second = fields["employment"]
    assert (first["company"], first["title"], first["start"], first["end"]) == ("Browseinfo Pvt Ltd", "Odoo Developer", "2023-03", None)
    assert [h["text"] for h in first["highlights"]] == ["Built 12 custom Odoo modules for retail clients.", "Cut month-end close from 5 days to 2"]
    assert second["end"] == "2023-02" and second["highlights"] == []  # nothing invented for a job without a description
    assert fields["current_designation"] == "Odoo Developer"  # the latest job's title, not the headline slogan
    assert fields["education"] == [{"degree": "B.E. Computer Science", "institution": "Anna University", "years": "2017–2021"}]
    assert fields["skills"] == ["Python", "Odoo", "PostgreSQL"]
    assert [p["name"] for p in people] == ["Priya Raman"] and "email" not in people[0]
    assert "2 job(s)" in notes[0] and "1 connections" in notes[0]
    draft, _, _ = linkedin_export.build_draft(copy.deepcopy(PROFILE), export_zip())
    assert draft["preferences"] == PROFILE["preferences"]  # your answers are kept


def test_other_files_are_refused_plainly():
    with pytest.raises(ValueError, match="isn't a zip"):
        linkedin_export.read(b"%PDF-1.4 not a zip")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("photos/a.txt", "x")
    with pytest.raises(ValueError, match="LinkedIn's data export"):
        linkedin_export.read(buf.getvalue())


def test_setup_reads_the_zip_and_keeps_the_connections(monkeypatch, tmp_path):
    monkeypatch.setattr(network, "FILE", tmp_path / "people.json")
    monkeypatch.setattr(cvimport, "DRAFT_PATH", tmp_path / "draft.json")
    monkeypatch.setattr(main, "load_profile", lambda: copy.deepcopy(PROFILE))
    c = TestClient(main.app, client=("127.0.0.1", 50000))
    r = c.post("/setup/import", files={"cv": ("Basic_LinkedInDataExport.zip", export_zip(), "application/zip")}, follow_redirects=False)
    assert r.headers["location"] == "/profile"
    assert cvimport.load_draft()["profile"]["employment"][0]["company"] == "Browseinfo Pvt Ltd"
    assert [p["name"] for p in network.load()] == ["Priya Raman"]
    r = c.post("/setup/import", files={"cv": ("photo.zip", b"nope", "application/zip")}, follow_redirects=False)
    assert "error=" in r.headers["location"]
    assert "LinkedIn" in c.get("/setup").text and ".zip" in c.get("/setup").text


def test_the_questions_are_saved_where_matching_reads_them(monkeypatch, tmp_path):
    saved = {}
    monkeypatch.setattr(main, "load_profile", lambda: copy.deepcopy(PROFILE))
    monkeypatch.setattr(main, "_save_and_rescore", lambda profile, db: saved.update(profile=profile))
    monkeypatch.setattr(main, "start_background", lambda trigger: True)
    monkeypatch.setattr(chat, "MEMORY", tmp_path / "memory.json")
    c = TestClient(main.app, client=("127.0.0.1", 50000))
    page = c.get("/setup/search").text
    assert "How do you want to work?" in page and "Companies to skip" in page and "When can you start?" in page
    r = c.post("/setup/search", data={"roles": "Odoo Developer\nPython Developer", "places": "Chennai\nRemote", "mode": "remote",
                                      "pay_min": "6", "pay_target": "9.5", "notice": "30 days", "skip": "Acme Analytics\n"},
               follow_redirects=False)
    assert r.status_code == 303
    p = saved["profile"]
    assert p["preferences"]["target_roles"] == ["Odoo Developer", "Python Developer"]
    assert p["locations"]["remote_preference"] == "Remote only"
    assert (p["preferences"]["salary_currency"], p["preferences"]["salary_min_annual"], p["preferences"]["salary_target_annual"]) \
        == ("INR", 600000, 950000)
    assert "salary_min_inr_annual" not in p["preferences"]  # one answer, not two
    assert p["application_facts"]["notice_period"] == "30 days"
    assert chat.memory()["hide"] == ["Acme Analytics"]
    assert "lakhs" in c.post("/setup/search", data={"roles": "X", "pay_min": "6.5.5"}, follow_redirects=False).headers["location"]


def test_a_sentence_of_your_own_about_work_is_kept():
    assert main.work_mode("Prefers on-site roles in Chennai; also open to remote and hybrid roles") == "any"
    assert main.work_mode("Remote only") == "remote" and main.work_mode("remote or hybrid") == "remote_hybrid"


def _job(arrangement):
    return SimpleNamespace(title="Odoo Developer", location="Bengaluru, India", work_arrangement=arrangement, description=DESCRIPTION,
                           salary_max_annual=None, salary_currency="", experience_min_years=None, sponsorship="unknown",
                           relocation="unknown", description_original="")


def test_remote_only_lowers_office_jobs():
    p = copy.deepcopy(PROFILE)
    ex = Extracted()
    loc = lambda r: next(c for c in r.criteria if c.name.startswith("Location"))
    before = score_job(_job("onsite"), ex, p)
    p.setdefault("locations", {})["remote_preference"] = "Remote only"
    after = score_job(_job("onsite"), ex, p)
    assert loc(after).points <= 2 < loc(before).points or loc(before).points <= 2
    assert any("remote jobs only" in c for c in after.concerns)
    assert not any("remote jobs only" in c for c in score_job(_job("remote"), ex, p).concerns)
    p["locations"]["remote_preference"] = "Remote or hybrid"
    assert any("remote or hybrid" in c for c in score_job(_job("onsite"), ex, p).concerns)
    assert not any("remote or hybrid" in c for c in score_job(_job("hybrid"), ex, p).concerns)


def test_skipped_companies_get_no_cv_and_no_card(db, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(chat, "MEMORY", tmp_path / "memory.json")
    keep, skip = add(db, "Odoo Developer", 85, status="Verified"), add(db, "Odoo Consultant", 90, status="Verified")
    skip.company = "Acme Analytics Pvt Ltd"
    db.commit()
    chat._save({"hide": ["acme analytics"]})
    assert skip not in morning.to_prepare(db.query(Job).all(), 5, 60)
    assert chat.shown([keep, skip]) == [keep]


# --- someone who doesn't live in India ---------------------------------------------------------------------

from app.eligibility import authorized, decide, decide_for  # noqa: E402
from app.letters import relocation_answer  # noqa: E402


def test_a_job_in_your_own_country_needs_no_visa_wherever_that_is():
    dubai = ["UAE"]
    d = decide("Dubai, UAE", "onsite", "Odoo developer", dubai)
    assert (d.scope, d.sponsorship_required) == ("home", "no") and "authorized to work in the UAE" in d.work_auth_answer
    d = decide("Chennai, India", "onsite", "Odoo developer", dubai)
    assert (d.scope, d.sponsorship_required) == ("abroad", "yes") and "based in the UAE" in d.answer
    d = decide("Remote", "remote", "Open to candidates based in the UAE.", dubai)
    assert (d.sponsorship_required, d.remote_from_home) == ("no", True) and "remotely from the UAE" in d.answer
    d = decide("Remote", "remote", "Remote role, must be located in EMEA.", dubai)
    assert d.sponsorship_required == "no"  # the UAE is in EMEA
    d = decide("Remote", "remote", "Fully remote. Not open to candidates in the UAE.", dubai)
    assert d.sponsorship_required == "yes"


def test_the_uk_is_not_europe_for_work_rights():
    assert decide("London, UK", "onsite", "", ["United Kingdom"]).sponsorship_required == "no"
    assert decide("Berlin, Germany", "onsite", "", ["United Kingdom"]).sponsorship_required == "yes"
    assert decide("Berlin, Germany", "onsite", "", ["Europe"]).sponsorship_required == "no"


def test_a_country_elakku_has_no_list_for():
    d = decide("Nairobi, Kenya", "onsite", "", ["Kenya"])
    assert (d.scope, d.sponsorship_required) == ("home", "no")
    assert authorized({"application_facts": {"authorized_to_work_in": ["Kenya"]}}) == ["Kenya"]
    assert authorized({"application_facts": {"authorized_to_work_in": ["Dubai", "Germany", "UK"]}}) == ["UAE", "Europe", "United Kingdom"]
    assert authorized({}) == ["India"]  # as before, for a profile that doesn't say


def _abroad(location, arrangement="onsite", description=DESCRIPTION):
    return SimpleNamespace(title="Odoo Developer", location=location, work_arrangement=arrangement, description=description,
                           salary_max_annual=None, salary_currency="", experience_min_years=None, sponsorship="unknown",
                           relocation="unknown", description_original="", company="Acme")


def test_scores_follow_where_you_live():
    p = copy.deepcopy(PROFILE)
    p["contact"]["location"] = "Dubai, UAE"
    p["locations"] = {"current_working": "Dubai, UAE", "preferred": ["Dubai"]}
    p["application_facts"] = {"authorized_to_work_in": ["UAE"]}
    ex = Extracted()
    crit = lambda r, name: next(c for c in r.criteria if c.name.startswith(name))
    home = score_job(_abroad("Dubai, UAE"), ex, p)
    india = score_job(_abroad("Chennai, India"), ex, p)
    assert crit(home, "Sponsorship").points == 5 and "the UAE: no visa needed" in " ".join(crit(home, "Sponsorship").reasons)
    assert crit(home, "Location").points == 10
    assert crit(india, "Location").points < 10 and crit(india, "Sponsorship").points < 5  # India is abroad for them
    remote = score_job(_abroad("Abu Dhabi, UAE", "remote"), ex, p)
    assert "Remote within the UAE" in " ".join(crit(remote, "Location").reasons)
    assert "the UAE" in relocation_answer(p, _abroad("Remote", "remote", "Open to candidates based in the UAE."),
                                          decide("Remote", "remote", "Open to candidates based in the UAE.", ["UAE"]))


def test_the_visa_question_is_asked_and_saved(monkeypatch, tmp_path):
    saved = {}
    monkeypatch.setattr(main, "load_profile", lambda: copy.deepcopy(PROFILE))
    monkeypatch.setattr(main, "_save_and_rescore", lambda profile, db: saved.update(profile=profile))
    monkeypatch.setattr(main, "start_background", lambda trigger: True)
    monkeypatch.setattr(chat, "MEMORY", tmp_path / "memory.json")
    c = TestClient(main.app, client=("127.0.0.1", 50000))
    assert "Where can you work without a visa?" in c.get("/setup/search").text
    c.post("/setup/search", data={"roles": "Odoo Developer", "countries": "UAE, India"}, follow_redirects=False)
    assert saved["profile"]["application_facts"]["authorized_to_work_in"] == ["UAE", "India"]


# --- pay in the person's own currency ---------------------------------------------------------------------

from app import pay  # noqa: E402
from app.letters import salary_answer  # noqa: E402
from app.profile_form import apply_profile_form  # noqa: E402


def test_pay_is_read_as_people_write_it():
    assert pay.read("6.5", "INR") == 650000 and pay.read("6.5 LPA", "INR") == 650000 and pay.read("5,00,000", "INR") == 500000
    assert pay.read("120k", "AED") == 120000 and pay.read("AED 120,000", "AED") == 120000 and pay.read("90", "USD") == 90000
    assert pay.read("1.2m", "GBP") == 1_200_000 and pay.read("", "EUR") == 0
    with pytest.raises(ValueError):
        pay.read("6.5.5", "INR")
    assert pay.read(pay.as_typed(1234567, "INR"), "INR") == 1234567 and pay.as_typed(120000, "AED") == "120,000"
    assert pay.show(650000, "INR") == "₹6.5 LPA" and pay.show(120000, "AED") == "AED 120,000"


def test_older_profiles_keep_their_rupees():
    old = {"preferences": {"salary_min_inr_annual": 400000, "salary_target_inr_annual": 500000},
           "application_facts": {"authorized_to_work_in": ["UAE"]}}
    assert pay.wanted(old) == ("INR", 400000, 500000)  # even after a move: the amounts were rupees
    assert pay.wanted({"application_facts": {"authorized_to_work_in": ["UAE"]}}) == ("AED", 0, 0)
    assert pay.wanted({}) == ("INR", 0, 0)


def _dubai_profile():
    p = copy.deepcopy(PROFILE)
    p["contact"]["location"] = "Dubai, UAE"
    p["locations"] = {"current_working": "Dubai, UAE", "preferred": ["Dubai"]}
    p["application_facts"] = {"authorized_to_work_in": ["UAE"]}
    p["preferences"] = {"salary_currency": "AED", "salary_min_annual": 120000, "salary_target_annual": 150000}
    return p


def _paid(location, top, currency):
    job = _abroad(location)
    job.salary_max_annual, job.salary_currency = top, currency
    return job


def test_pay_is_scored_in_your_own_currency():
    p = _dubai_profile()
    sal = lambda job: next(c for c in score_job(job, Extracted(), p).criteria if c.name.startswith("Salary"))
    good = sal(_paid("Dubai, UAE", 180000, "AED"))
    assert good.points == 10 and "meets your target" in good.reasons[0] and "≈" not in good.reasons[0]
    low = sal(_paid("Chennai, India", 1_200_000, "INR"))  # 12 LPA is about AED 52,000
    assert low.points == 2 and "≈ AED 52,174" in low.reasons[0] and "below your AED 120,000 minimum" in low.reasons[0]
    assert sal(_paid("Dubai, UAE", 200000, "")).points == 10  # a job at home with no currency is paid in yours
    assert sal(_paid("Dubai, UAE", 130000, "AED")).points == 7
    assert main.pays_enough(_paid("Dubai, UAE", 130000, "AED"), p) and not main.pays_enough(_paid("Pune, India", 900000, "INR"), p)


def test_rupee_scores_are_unchanged_for_indian_profiles():
    p = copy.deepcopy(PROFILE)  # Chennai; rupees under the older fields
    sal = lambda job: next(c for c in score_job(job, Extracted(), p).criteria if c.name.startswith("Salary"))
    r = sal(_paid("Dubai, UAE", 120000, "AED"))
    assert "(≈ ₹27.6 LPA, approximate conversion)" in r.reasons[0] and r.points == 10
    assert "below your ₹4.0 LPA minimum" in sal(_paid("Pune, India", 300000, "INR")).reasons[0]


def test_setup_asks_pay_in_the_currency_where_you_live(monkeypatch, tmp_path):
    saved = {}
    monkeypatch.setattr(main, "load_profile", lambda: copy.deepcopy(PROFILE))
    monkeypatch.setattr(main, "_save_and_rescore", lambda profile, db: saved.update(profile=profile))
    monkeypatch.setattr(main, "start_background", lambda trigger: True)
    monkeypatch.setattr(chat, "MEMORY", tmp_path / "memory.json")
    c = TestClient(main.app, client=("127.0.0.1", 50000))
    assert 'name="currency"' in c.get("/setup/search").text
    c.post("/setup/search", data={"roles": "Odoo Developer", "countries": "UAE", "pay_min": "120k", "pay_target": "150,000"},
           follow_redirects=False)
    prefs = saved["profile"]["preferences"]
    assert (prefs["salary_currency"], prefs["salary_min_annual"], prefs["salary_target_annual"]) == ("AED", 120000, 150000)
    c.post("/setup/search", data={"roles": "Odoo Developer", "countries": "UAE", "currency": "usd", "pay_min": "40"},
           follow_redirects=False)
    assert saved["profile"]["preferences"]["salary_currency"] == "USD" and saved["profile"]["preferences"]["salary_min_annual"] == 40000
    monkeypatch.setattr(main, "load_profile", _dubai_profile)
    page = c.get("/setup/search").text
    assert 'value="AED"' in page and 'value="120,000"' in page


def test_the_profile_editor_keeps_pay_in_its_currency():
    p = apply_profile_form(copy.deepcopy(PROFILE), {"prefs.salary_currency": "gbp", "prefs.salary_min_annual": "40k",
                                                     "prefs.salary_target_annual": "55,000"})
    assert pay.wanted(p) == ("GBP", 40000, 55000) and "salary_min_inr_annual" not in p["preferences"]
    p = apply_profile_form(copy.deepcopy(PROFILE), {"prefs.salary_currency": "INR", "prefs.salary_min_annual": "4",
                                                     "prefs.salary_target_annual": "5"})
    assert pay.wanted(p) == ("INR", 400000, 500000)


def test_the_salary_answer_at_home_is_your_own():
    p = _dubai_profile()
    p["compensation"] = {"expected_india_answer": "AED 12,000 a month"}
    job = _paid("Remote", 150000, "AED")
    job.work_arrangement, job.description = "remote", "Open to candidates based in the UAE."
    assert "AED 12,000 a month" in salary_answer(p, job, decide_for(job, p))
