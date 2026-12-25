"""Apply flow: channel detection, email draft, portal kit, capture, mark applied, follow-ups, Today queue, insights."""
from datetime import date, timedelta
from types import SimpleNamespace
from urllib.parse import unquote

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.capture import from_link, guess_fields
from app.channels import CHANNELS, detect, mailto
from app.db import Base, CVVersion, Job
from app.letters import portal_kit
from app.tracking import follow_up_done, insights, mark_applied, today_queue
from tests.test_letters import PROFILE


def job(**kw):
    base = dict(title="Odoo Developer", company="Acme", location="Chennai, India", job_url="", apply_url="",
                description="Python, Odoo ORM")
    base.update(kw)
    return SimpleNamespace(**base)


# --- channels -------------------------------------------------------------

def test_detect_company_job_system_from_apply_link():
    d = detect(job(job_url="https://www.linkedin.com/jobs/view/1", apply_url="https://boards.greenhouse.io/acme/jobs/9"))
    assert d["key"] == "ats" and d["ats"] == "Greenhouse"
    assert CHANNELS["ats"]["cv"] == 1


def test_detect_portals():
    assert detect(job(job_url="https://www.naukri.com/job-listings-odoo-x-123"))["key"] == "naukri"
    assert detect(job(job_url="https://www.linkedin.com/jobs/view/4012345678"))["key"] == "linkedin"
    assert detect(job(job_url="https://in.indeed.com/viewjob?jk=abc"))["key"] == "indeed"


def test_detect_email_application():
    d = detect(job(description="Interested candidates can send their resume to hr@acme.in", job_url="https://acme.in/careers"))
    assert d["key"] == "email" and d["email"] == "hr@acme.in"
    assert CHANNELS["email"]["cv"] == 2


def test_detect_company_website_uses_two_page_cv():
    d = detect(job(job_url="https://www.browseinfo.com/jobs/odoo-techno-functional-consultant-11"))
    assert d["key"] == "company_website" and CHANNELS[d["key"]]["cv"] == 2


def test_mailto_is_encoded():
    link = mailto("hr@acme.in", "Application for Odoo Developer - Asha", "Line 1\nLine & 2")
    assert link.startswith("mailto:hr%40acme.in?subject=")
    assert unquote(link.split("body=")[1]) == "Line 1\nLine & 2"


# --- portal kit -------------------------------------------------------------

def test_portal_kit_is_truthful_and_within_limits():
    profile = dict(PROFILE, current_designation="Odoo Developer")
    kit = portal_kit(profile)
    assert len(kit["naukri_headline"]) <= 250 and len(kit["linkedin_headline"]) <= 220
    owned = {s.lower() for g in ("technical", "functional") for s in profile["skills"][g]} | {"odoo"}
    from app.base_cvs import DISPLAY
    shown_back = {k: v for k, v in DISPLAY.items()}
    for skill in kit["naukri_key_skills"]:
        canonical = next((k for k, v in shown_back.items() if v == skill), skill.lower())
        assert canonical in owned, skill
    assert "2 years" not in kit["naukri_headline"]


# --- capture ----------------------------------------------------------------

def test_guess_from_linkedin_title():
    g = guess_fields("https://www.linkedin.com/jobs/view/1", "Acme Tech hiring Odoo Developer in Chennai, Tamil Nadu, India | LinkedIn")
    assert (g["title"], g["company"], g["location"]) == ("Odoo Developer", "Acme Tech", "Chennai, Tamil Nadu, India")


def test_guess_from_indeed_style_title():
    g = guess_fields("https://in.indeed.com/viewjob?jk=1", "Odoo Developer - Beta Infotech - Coimbatore, Tamil Nadu - Indeed.com")
    assert (g["title"], g["company"], g["location"]) == ("Odoo Developer", "Beta Infotech", "Coimbatore, Tamil Nadu")


def test_h1_wins_for_title():
    g = guess_fields("https://acme.com/jobs/1", "Careers | Acme", h1="Odoo Techno-Functional Consultant")
    assert g["title"] == "Odoo Techno-Functional Consultant"


def test_fill_from_link_refuses_sites_that_block_tools():
    r = from_link("https://www.linkedin.com/jobs/view/123")
    assert r["description"] == "" and "capture button" in r["note"]


# --- tracking (in-memory database) ------------------------------------------

@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def add(db, **kw):
    j = Job(title=kw.pop("title", "Odoo Developer"), company=kw.pop("company", "Acme"), status=kw.pop("status", "Approved"), **kw)
    db.add(j)
    db.commit()
    return j


def test_mark_applied_records_channel_and_follow_up(db):
    j = add(db)
    mark_applied(db, j, "naukri", date(2026, 11, 18), 7, "v3 (A. Odoo Developer) 1-page")
    assert j.status == "Applied" and j.apply_channel == "naukri"
    assert j.applied_date == date(2026, 11, 18) and j.follow_up_date == date(2026, 11, 25)
    assert j.cv_version.startswith("v3")
    assert "via Naukri" in j.history[-1].note


def test_mark_applied_rejects_unknown_channel(db):
    with pytest.raises(ValueError):
        mark_applied(db, add(db), "carrier-pigeon")


def test_mark_applied_keeps_later_status(db):
    j = add(db, status="Interview Scheduled")
    mark_applied(db, j, "email", date(2026, 11, 1), 0)
    assert j.status == "Interview Scheduled" and j.follow_up_date is None


def test_follow_up_done_reschedules_and_logs(db):
    j = add(db, status="Applied", follow_up_date=date.today())
    follow_up_done(db, j, 7, "emailed HR")
    assert j.follow_up_date == date.today() + timedelta(days=7) and j.follow_ups == 1
    assert "Followed up (1 of 2): emailed HR" in j.notes
    follow_up_done(db, j, 7)  # the second: no more reminders after it
    assert j.follow_up_date is None and j.follow_ups == 2 and "No more reminders." in j.notes
    k = add(db, status="Applied", follow_up_date=date.today())
    follow_up_done(db, k, 0)
    assert k.follow_up_date is None


def test_today_queue(db):
    today = date(2026, 11, 18)
    due = add(db, title="Due", status="Applied", follow_up_date=today - timedelta(days=1), applied_date=today - timedelta(days=8))
    later = add(db, title="Later", status="Applied", follow_up_date=today + timedelta(days=3))
    ready = add(db, title="Ready", status="Approved")
    review = add(db, title="Review", status="Awaiting Review")
    db.add(CVVersion(job=review, version=1, base_key="developer", folder="x", status="Awaiting Review"))
    match = add(db, title="Match", status="Discovered", score=80)
    weak = add(db, title="Weak", status="Discovered", score=40)
    db.commit()
    q = today_queue(db.query(Job).all(), today)
    assert [j.title for j in q["follow_up"]] == ["Due"]
    assert [j.title for j in q["ready_to_apply"]] == ["Ready"]
    assert [j.title for j in q["review"]] == ["Review"]
    assert [j.title for j in q["new_matches"]] == ["Match"]


def test_insights_by_channel(db):
    add(db, title="A", status="Interview Scheduled", applied_date=date(2026, 11, 1), apply_channel="naukri", source="Shine")
    add(db, title="B", status="Rejected", applied_date=date(2026, 11, 2), apply_channel="naukri", source="Shine")
    add(db, title="C", status="Applied", applied_date=date(2026, 11, 3), apply_channel="email", source="Odoo partner sites")
    add(db, title="D", status="Discovered")
    data = insights(db.query(Job).all())
    assert data["applied"] == 3
    naukri = data["by_channel"]["Naukri"]
    assert (naukri["applied"], naukri["positive"], naukri["rejected"], naukri["positive_rate"]) == (2, 1, 1, 50)
    assert data["by_channel"]["Email"]["waiting"] == 1


def test_insights_by_how_soon_and_where(db):
    add(db, title="Early", status="Interview Completed", posted_date=date(2026, 11, 1), applied_date=date(2026, 11, 2),
        location="Dubai, UAE")
    add(db, title="Late", status="Applied", posted_date=date(2026, 10, 1), applied_date=date(2026, 11, 20),
        location="Chennai, India")
    add(db, title="Remote", status="Rejected", applied_date=date(2026, 11, 3), location="Anywhere", work_arrangement="remote")
    data = insights(db.query(Job).all())
    assert data["by_age"]["Within 2 days"]["interview"] == 1 and data["by_age"]["Over 30 days"]["applied"] == 1
    assert list(data["by_age"])[0] == "Within 2 days"
    assert set(data["by_country"]) == {"UAE", "India", "Remote"} and data["by_country"]["UAE"]["interview_rate"] == 100


def _results(db, rows, applied=date(2026, 10, 1)):
    for score, status in rows:
        add(db, title=f"Job {score}", status=status, score=score, applied_date=applied)


def test_no_bar_is_suggested_from_a_handful(db):
    from app.tracking import suggest_bar
    _results(db, [(80, "Interview Scheduled"), (50, "Rejected")])
    assert suggest_bar(db.query(Job).all(), 60, today=date(2026, 12, 14)) == {"need": 13, "have": 2}
    recent = add(db, title="New", status="Applied", score=70, applied_date=date(2026, 12, 10))
    assert suggest_bar([recent], 60, today=date(2026, 12, 14))["have"] == 0  # four days of silence isn't an answer yet


def test_the_bar_follows_where_replies_fall_away(db):
    from app.tracking import suggest_bar
    good = [(s, "Recruiter Contacted") for s in (72, 75, 78, 81, 84, 86)] + [(s, "Applied") for s in (73, 79, 88)]
    poor = [(s, "Rejected") for s in (50, 55, 58, 61, 63, 66)] + [(64, "Applied"), (52, "Recruiter Contacted")]
    _results(db, good + poor)
    sb = suggest_bar(db.query(Job).all(), 60, today=date(2026, 12, 14))
    assert sb["bar"] == 70 and sb["change"] and sb["above"] == 67 and sb["below"] == 12
    assert suggest_bar(db.query(Job).all(), 70, today=date(2026, 12, 14))["change"] is False


def test_no_bar_when_low_scores_do_as_well(db):
    from app.tracking import suggest_bar
    _results(db, [(s, "Recruiter Contacted" if i % 2 else "Rejected") for i, s in enumerate(range(45, 95, 3))])
    assert suggest_bar(db.query(Job).all(), 60, today=date(2026, 12, 14))["bar"] is None


def test_old_database_gets_new_columns():
    """An older database without the apply_channel column is upgraded in place."""
    from sqlalchemy import inspect, text
    import app.db as dbmod
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE jobs (id INTEGER PRIMARY KEY, title VARCHAR(300) NOT NULL, company VARCHAR(300) NOT NULL)"))
    old_engine = dbmod.engine
    dbmod.engine = engine
    try:
        dbmod._add_missing_columns()
    finally:
        dbmod.engine = old_engine
    cols = {c["name"] for c in inspect(engine).get_columns("jobs")}
    assert {"apply_channel", "status", "follow_up_date"} <= cols


def test_guess_keeps_dash_inside_title():
    g = guess_fields("https://www.example-infotech.com/jobs/odoo-developer-fresher-1-year-exp-12",
                     "Odoo Developer (Fresher - 1 year Exp) | Example Infotech", h1="Odoo Developer (Fresher - 1 year Exp)")
    assert (g["title"], g["company"]) == ("Odoo Developer (Fresher - 1 year Exp)", "Example Infotech")


def test_proof_reads_a_company_forms_thank_you():
    from app.proof import confirmed
    assert confirmed("Thank you \u2014 we have your enquiry and will call you back.")  # OdooBots' careers form
    assert not confirmed("Please leave a phone number or an email address so we can reply.")


def test_review_screen_picks_how_to_apply():
    from app.approve import answers_from, method_for
    assert method_for(job(apply_url="https://acme.com/careers#apply")) == "form"
    assert method_for(job(apply_url="https://boards.greenhouse.io/acme/jobs/9")) == "form"
    assert method_for(job(description="Send your resume to hr@acme.in", job_url="https://acme.in/careers")) == "email"
    assert method_for(job(job_url="https://www.linkedin.com/jobs/view/1")) == "site"
    assert method_for(job(job_url="https://www.linkedin.com/jobs/view/1"), "email") == "email"
    assert answers_from({"q_1": "Why us?", "a_1": " Because. ", "q_2": "Left empty", "a_2": ""}) == {"Why us?": "Because."}


def test_role_question_picks_the_jobs_option():
    from app.autoapply import _role_answer
    options = ["Odoo Implementation Executive", "Odoo Implementation Manager"]
    assert _role_answer("Which role are you applying for?", options, "Odoo Implementation Executive") == options[0]
    assert _role_answer("Which role are you applying for?", options, "Accountant") == ""
    assert _role_answer("Your city", ["Chennai"], "Odoo Implementation Executive") == ""


def test_form_submits_are_never_repeated(monkeypatch, tmp_path):
    from app import autoapply
    monkeypatch.setattr(autoapply, "LEDGER", tmp_path / "form_submits.json")
    assert autoapply.submitted_for(7) is None
    autoapply._write([{"job_id": 7, "at": "2026-12-11T10:00:00", "status": "stopped"}])
    assert autoapply.submitted_for(7) is None  # the checks stopped it before Submit: may be tried again
    autoapply._write([{"job_id": 7, "at": "2026-12-11T10:00:00", "status": "uncertain"}])
    assert autoapply.submitted_for(7)["status"] == "uncertain"
    with pytest.raises(ValueError, match="never sends twice"):
        autoapply.submit(None, SimpleNamespace(id=7, apply_url="https://acme.com/apply", job_url=""), {})


def test_swipe_board_groups_every_job_by_stage(db):
    from app.swipe import board, stage
    today = date(2026, 12, 11)
    new = add(db, title="New", status="Discovered")
    later = add(db, title="Later", status="Discovered", snoozed_until=today + timedelta(days=1))
    waiting = add(db, title="Waiting", status="Awaiting Review")
    db.add(CVVersion(job=waiting, version=1, base_key="developer", folder="x", status="Awaiting Review"))
    done = add(db, title="Done", status="Applied")
    no = add(db, title="No", status="Not Interested")
    db.commit()
    assert [stage(j, today) for j in (new, later, waiting, done, no)] == ["decide", "later", "cv", "applied", "no"]
    groups = {g["key"]: [j.title for j in g["jobs"]] for g in board(db.query(Job).all(), today)}
    assert groups["cv"] == ["Waiting"] and groups["decide"] == ["New"]


def test_telegram_buttons_and_questions():
    from app import tgui
    m = tgui._markup({"buttons": [[("Approve", "ok:3"), ("Here", "http://127.0.0.1:8000/jobs/3")], [("Empty", "")]]})
    assert m == {"inline_keyboard": [[{"text": "Approve", "callback_data": "ok:3"}]]}
    assert tgui._markup({"ask": "Your answer"})["force_reply"] is True
    m = tgui.ASKED.search("Job 182 · question 2\nWhat are you earning now?")
    assert (m.group(1), m.group(3)) == ("182", "2")
    assert tgui.ASKED.search("Job 9 · email address\nWhich address…").group(2) == "email address"


def test_telegrams_job_site_step_has_the_short_answers_ready_to_copy(db, monkeypatch, tmp_path):
    import copy
    from app import tgui
    from app.letters import site_answers
    profile = copy.deepcopy(PROFILE)
    profile["application_facts"]["notice_period"] = "30 days <negotiable>"
    monkeypatch.setattr(tgui, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(tgui, "_profile", lambda: profile)
    j = add(db, job_url="https://www.linkedin.com/jobs/view/1", location="Chennai, India")
    out = tgui.apply_step(db, j)
    answers = next(m for m in out if "may ask for" in m["text"])["text"]
    lines = answers.split("\n")[2:]
    assert [line.split(":")[0] for line in lines] == ["Notice period", "Expected salary", "Experience", "Current location", "Visa"]
    assert "<code>30 days &lt;negotiable&gt;</code>" in answers and "₹5 LPA" in answers and "authorized to work in India" in answers
    abroad = add(db, title="Berlin", job_url="https://www.linkedin.com/jobs/view/2", location="Berlin, Germany")
    keys = [k for k, _ in site_answers(profile, abroad)]
    assert "Expected salary" not in keys and "Visa" in keys  # no salary set for abroad yet: [ADD: …] is left out


def _approved(db, j, *keys):
    import json as _json
    from app.packages import output_path
    files = {}
    for k in keys:
        files[k] = f"jobs/{j.id}/v2/{k}.pdf"
        output_path(files[k]).parent.mkdir(parents=True, exist_ok=True)
        output_path(files[k]).write_bytes(b"%PDF-1.4 test")
    db.add(CVVersion(job=j, version=2, base_key="developer", folder=f"jobs/{j.id}/v2", status="Approved",
                     files_json=_json.dumps(files)))
    db.commit()


def test_which_cv_went_is_recorded_and_insights_counts_it(db, monkeypatch, tmp_path):
    from app import autoapply, proof, tgui
    from app.tracking import cv_sent
    monkeypatch.setattr(tgui, "STATE", tmp_path / "state.json")
    site = add(db, title="Site", job_url="https://www.linkedin.com/jobs/view/1")
    _approved(db, site, "cv_1page_pdf", "cv_2page_pdf")
    tgui.on_tap(db, f"ap:{site.id}")  # Telegram sent the 1-page CV for a job site
    assert site.cv_version == "v2 1-page (A. Odoo Developer)"
    form = add(db, title="Form", apply_url="https://acme.com/careers#apply")
    _approved(db, form, "cv_1page_pdf", "cv_2page_pdf")
    monkeypatch.setattr(proof, "save", lambda *a, **k: True)
    autoapply.record(db, form, {}, "Thank you for applying", b"")  # a company form gets the 2-page CV
    assert form.cv_version == "v2 2-page (A. Odoo Developer)"
    only_two = add(db, title="Email")
    _approved(db, only_two, "cv_2page_pdf")
    assert cv_sent(only_two, "cv_2page_pdf") == "v2 2-page (A. Odoo Developer)" and cv_sent(only_two) == "v2 (A. Odoo Developer)"
    add(db, title="Old", status="Applied", applied_date=date(2026, 11, 1), cv_version="v1")
    data = insights(db.query(Job).all())
    assert list(data["by_pages"]) == ["1-page", "2-page", "not recorded"]
    assert data["by_pages"]["1-page"]["applied"] == 1 and data["by_pages"]["not recorded"]["applied"] == 1
    assert data["by_cv"]["A. Odoo Developer"]["applied"] == 2  # the base CV is still read


def test_copying_laptop_jobs_online_merges_without_doubles():
    import json as _json
    from app import transfer
    from app.db import Answer, StatusChange
    from app.packages import output_path

    def new_db():
        e = create_engine("sqlite://")
        Base.metadata.create_all(e)
        return sessionmaker(bind=e, expire_on_commit=False)()
    laptop, online = new_db(), new_db()
    job = Job(title="Odoo Executive", company="Acme", status="Approved", dedup_key="acme|odoo executive", score=81,
              applied_date=None, follow_up_date=date(2026, 12, 18))
    laptop.add(job)
    laptop.flush()
    pdf = output_path("jobs/7-acme/v1/cv.pdf")
    pdf.parent.mkdir(parents=True, exist_ok=True)
    pdf.write_bytes(b"%PDF-1.4 test")
    laptop.add(CVVersion(job=job, version=1, base_key="functional", folder="jobs/7-acme/v1", status="Approved",
                         files_json=_json.dumps({"cv_2page_pdf": "jobs/7-acme/v1/cv.pdf"})))
    laptop.add(StatusChange(job_id=job.id, from_status="Discovered", to_status="Approved", note="Approved on Swipe"))
    laptop.add(Answer(question="Notice period?", key="notice period", answer="Immediate", company=""))
    laptop.commit()
    packed = transfer.pack(laptop, job)
    answers = [transfer._row(a) for a in laptop.query(Answer)]
    assert transfer.take(online, [packed], answers) == {"added": 1, "already": 0, "cvs": 1, "filled": 0, "answers": 1}
    copy = online.query(Job).one()
    assert (copy.title, copy.score, copy.follow_up_date) == ("Odoo Executive", 81, date(2026, 12, 18))
    v = copy.cv_versions[0]
    rel = _json.loads(v.files_json)["cv_2page_pdf"]
    assert rel == "jobs/from-laptop/7-acme/v1/cv.pdf" and output_path(rel).read_bytes() == b"%PDF-1.4 test"
    assert v.folder == "jobs/from-laptop/7-acme/v1" and online.query(StatusChange).count() == 1
    # again: nothing doubled
    assert transfer.take(online, [packed], answers) == {"added": 0, "already": 1, "cvs": 0, "filled": 0, "answers": 0}
    # a job already online without a CV gets the laptop's, and moves on from New; one with its own CV keeps it
    bare = Job(title="Odoo Consultant", company="Beta", status="Discovered", dedup_key="beta|odoo consultant")
    own = Job(title="Odoo Lead", company="Gamma", status="Awaiting Review", dedup_key="gamma|odoo lead")
    online.add_all([bare, own])
    online.flush()
    online.add(CVVersion(job_id=own.id, version=1, base_key="technical", folder="jobs/9-gamma/v1", status="Awaiting Review"))
    online.commit()
    for k in ("beta|odoo consultant", "gamma|odoo lead"):
        packed.update(dedup_key=k, status="Awaiting Review")
        assert transfer.take(online, [packed], [])["already"] == 1
    online.refresh(bare), online.refresh(own)
    assert len(bare.cv_versions) == 1 and bare.status == "Awaiting Review"
    assert online.query(StatusChange).filter(StatusChange.job_id == bare.id).one().note == "CV copied from your laptop"
    assert [v.base_key for v in own.cv_versions] == ["technical"]
    assert transfer.take(online, [packed], [])["filled"] == 0  # again: nothing doubled


def test_places_sort_jobs_into_tiers():
    from app.geo import where
    profile = {"contact": {"location": "Chennai, Tamil Nadu, India"}}
    at = lambda loc, arr="unknown": where(SimpleNamespace(location=loc, work_arrangement=arr), profile)
    assert at("Guindy, Chennai")["tier"] == "home" and at("Chennai, TN, India")["label"] == "Chennai"
    assert at("Tiruppur, TN, India")["tier"] == "state" and at("Coimbatore")["label"] == "Tamil Nadu"
    assert (at("Gurugram")["tier"], at("Gurugram")["label"]) == ("country", "Delhi NCR")
    assert at("Bengaluru, Karnataka")["label"] == "Karnataka" and at("All India")["tier"] == "country"
    assert at("Remote (India)")["tier"] == "remote" and at("", "remote")["tier"] == "remote"
    assert (at("Bonn, Germany")["tier"], at("Bonn, Germany")["country"]) == ("abroad", "Germany")
    assert at("Dubai, Dubai, United Arab Emirates")["country"] == "UAE" and at("Strassen")["country"] == "Luxembourg"
    assert at("Mexico City, Mexico")["country"] == "Mexico" and at("")["tier"] == "unknown"


def test_a_second_submit_tap_is_refused_before_the_browser_opens(monkeypatch, tmp_path):
    from app import autoapply, proof
    monkeypatch.setattr(autoapply, "LEDGER", tmp_path / "ledger.json")
    autoapply.claim(9, "https://acme.com/apply")
    with pytest.raises(ValueError, match="never sends twice"):
        autoapply.claim(9, "https://acme.com/apply")
    autoapply.mark(9, "https://acme.com/apply", "stopped", ["a required question is empty"])
    autoapply.claim(9, "https://acme.com/apply")  # stopped by the checks before the click: may be tried again
    # judged on what appeared after Submit, not on words elsewhere on a long page
    assert proof.confirmed("Sent\nThank you — we have your application. If it fits, someone will call you.")
    assert not proof.confirmed("Please fill in your name.")


def test_cv_match_offers_only_what_the_profile_backs():
    import json as _json
    from app import cvmatch
    doc = {"sections": [{"key": "skills", "title": "Skills", "visible": True,
                         "groups": [{"name": "ERP modules", "items": [{"text": "Sales", "onepage": True}]},
                                    {"name": "Backend & integration", "items": [{"text": "Python", "onepage": True}]}]}]}
    v = SimpleNamespace(doc_json=_json.dumps(doc))
    j = job(description="We need Odoo, Python, PostgreSQL, Tally and Kubernetes.")
    profile = {"skills": {"technical": ["Python", "PostgreSQL"], "functional": ["Tally"]},
               "exclusions": ["Tally integration is incomplete: never present it as a completed project"]}
    from unittest.mock import patch
    fake = {"score": 40, "found": ["python"], "add": ["postgresql", "tally"], "lack": ["kubernetes"]}
    with patch("app.cvdoc.keyword_match", return_value=dict(fake)):
        m = cvmatch.match(v, j, profile)
    assert m["add"] == ["postgresql"] and "tally" in m["lack"] and m["total"] == 4
    assert cvmatch._group_for("postgresql", doc["sections"][0]["groups"], profile)["name"] == "Backend & integration"


def test_the_insights_page_offers_the_suggested_bar(db, monkeypatch):
    from fastapi.testclient import TestClient
    from app import main
    from app.tracking import insights as real
    good = [(s, "Recruiter Contacted") for s in (72, 75, 78, 81, 84, 86)] + [(s, "Applied") for s in (73, 79, 88)]
    _results(db, good + [(s, "Rejected") for s in (50, 55, 58, 61, 63, 66)] + [(64, "Applied"), (52, "Recruiter Contacted")])
    jobs = db.query(Job).all()
    for j in jobs:
        j.history  # loaded here: the page runs in another thread  # noqa: B018
    monkeypatch.setattr(main, "insights", lambda _jobs, bar: real(jobs, bar))
    monkeypatch.setattr(main.settings, "load", lambda: {**main.settings.DEFAULTS, "apply_bar": 60})
    page = TestClient(main.app, client=("127.0.0.1", 50000)).get("/insights").text
    assert "Use 70 as my bar" in page and "By how soon you applied" in page and "By country" in page
