"""Job warnings, reposts, apply bar, no-reply, weekly goal, funnel, offers and take-home pay, drafts, CV checks."""
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pytest

from app import cvcheck, offers, settings, signals
from app.display import next_action
from app.letters import follow_up_email, thank_you_email
from app.services import note_repost
from app.tracking import funnel, no_reply_days, week_progress
from tests.test_display import client  # noqa: F401  (shared app + in-memory database)
from tests.test_letters import PROFILE

TODAY = date(2026, 11, 19)


def job(**kw):
    base = dict(id=1, title="Odoo Developer", company="Acme", location="Chennai", description="", status="Discovered",
                posted_date=None, verify_state="unchecked", repost_count=0, reposted_on=None, applied_date=None,
                follow_up_date=None, score=70, history=[], cv_versions=[], interview_dates="", offer_json="",
                work_arrangement="onsite")
    base.update(kw)
    return SimpleNamespace(**base)


def kinds(j, profile=None):
    return [f["kind"] for f in signals.job_flags(j, profile, today=TODAY)]


# --- warnings -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Selected candidates must pay a refundable security deposit of Rs 2000.",
    "Registration fee of ₹500 applies. Contact on WhatsApp only.",
    "Guaranteed job, no interview! Send your Aadhaar card and bank details on WhatsApp.",
])
def test_scam_wording_is_flagged(text):
    flags = signals.job_flags(job(description=text), today=TODAY)
    assert flags[0]["kind"] == "scam" and flags[0]["level"] == "bad" and signals.risky(flags)


def test_ordinary_posting_has_no_warnings():
    text = ("We are hiring an Odoo Developer with 1-3 years of experience in Python and PostgreSQL. You will be part "
            "of a team that builds modules for our clients. Send your CV to careers@acme.in. Contact me for details.")
    assert kinds(job(description=text, posted_date=TODAY - timedelta(days=3)), PROFILE) == []


def test_old_closed_and_talent_pool():
    j = job(posted_date=TODAY - timedelta(days=45), verify_state="expired",
            description="Join our talent pool for future openings.")
    assert kinds(j) == ["closed", "old", "ghost"]


def test_notice_period_knockout_uses_the_upper_end():
    profile = {**PROFILE, "application_facts": {"notice_period": "60 days"}}
    assert "notice" in kinds(job(description="Immediate joiners only."), profile)
    assert "notice" in kinds(job(description="Notice period: 0-30 days."), profile)
    assert "notice" not in kinds(job(description="Notice period up to 90 days is fine."), profile)
    assert "notice" not in kinds(job(description="Immediate joiners only."),
                                 {**PROFILE, "application_facts": {"notice_period": "Immediate joiner"}})


def test_degree_and_bond():
    profile = {**PROFILE, "education": [{"degree": "Bachelor of Computer Applications (BCA)"}]}
    assert "degree" in kinds(job(description="Qualification: B.Tech / B.E in Computer Science."), profile)
    assert "degree" not in kinds(job(description="B.Tech, BCA or MCA."), profile)
    assert "degree" not in kinds(job(description="B.E or any graduate."), profile)
    assert "bond" in kinds(job(description="Candidates must sign a service agreement of 2 years."))


def test_repost_counts_only_newer_dates():
    old = job(posted_date=date(2026, 10, 1))
    assert not note_repost(old, job(posted_date=date(2026, 10, 5)))  # same listing seen again
    assert note_repost(old, job(posted_date=date(2026, 10, 20)))
    assert not note_repost(old, job(posted_date=date(2026, 10, 22)))
    assert note_repost(old, job(posted_date=date(2026, 11, 10)))
    assert old.repost_count == 2 and "repost" in kinds(old)


# --- apply bar, no reply, weekly goal, funnel -----------------------------------------------------------

def test_next_step_respects_bar_and_red_flags():
    low = next_action(job(score=48), today=TODAY, bar=60)
    assert low["text"] == "Probably skip this one" and "60" in low["why"]
    scam = next_action(job(score=90), today=TODAY, bar=60, flags=[{"kind": "scam", "level": "bad", "text": "Possible scam: x. y"}])
    assert scam["tab"] == "fit" and scam["text"] == "Read the warnings first"
    assert next_action(job(score=90), today=TODAY, bar=60)["tab"] == "cv"


def test_no_reply_after_a_month_unless_still_chasing():
    j = job(status="Applied", applied_date=date.today() - timedelta(days=35))
    assert no_reply_days(j) == 35
    assert next_action(j)["text"] == "No reply for a month"
    j.follow_up_date = date.today() + timedelta(days=3)
    assert no_reply_days(j) == 0
    assert no_reply_days(job(status="Interview Scheduled", applied_date=date.today() - timedelta(days=50))) == 0


def test_week_progress_counts_since_monday():
    jobs = [job(applied_date=TODAY), job(applied_date=TODAY - timedelta(days=3)), job(applied_date=TODAY - timedelta(days=9))]
    w = week_progress(jobs, 4, today=TODAY)  # 19 Nov 2026 is a Thursday
    assert w["sent"] == 2 and w["pct"] == 50 and w["days_left"] == 3


def test_funnel_steps_and_reply_time():
    h = lambda to, d: SimpleNamespace(to_status=to, changed_at=datetime.combine(d, datetime.min.time()))
    a = job(status="Interview Scheduled", applied_date=date(2026, 11, 1),
            history=[h("Shortlisted", date(2026, 10, 30)), h("Applied", date(2026, 11, 1)), h("Interview Scheduled", date(2026, 11, 9))])
    b = job(status="Applied", applied_date=date(2026, 11, 2), history=[h("Applied", date(2026, 11, 2))])
    f = funnel([a, b], [a, b])
    assert [(s["step"], s["n"]) for s in f["steps"]] == [("Saved", 2), ("Applied", 2), ("Got a reply", 1), ("Interview", 1), ("Offer", 0)]
    assert f["steps"][2]["rate"] == 50 and f["days_to_reply"] == 8


def test_settings_are_clamped(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")
    assert settings.load() == settings.DEFAULTS
    assert settings.save(apply_bar="150", weekly_applications="5")["apply_bar"] == 100
    assert settings.load()["weekly_applications"] == 5


# --- offers ---------------------------------------------------------------------------------------------

def test_income_tax_new_regime():
    assert offers.income_tax(1200000) == 0  # 87A rebate
    assert offers.income_tax(1210000) == round(10000 * 1.04)  # marginal relief: no more than the income above 12 lakh
    # 16 lakh: 0 + 20,000 + 40,000 + 60,000 = 1,20,000, plus 4% cess
    assert offers.income_tax(1600000) == 124800


def test_take_home_for_a_5_lakh_offer():
    pay = offers.take_home(offers.Offer(ctc=500000))
    assert pay["basic"] == 200000 and pay["employee_pf"] == 21600 and pay["employer_pf"] == 21600
    assert pay["tax"] == 0 and pay["in_hand_month"] == round((500000 - 21600 - 21600 - 2500) / 12)


def test_variable_and_full_basic_pf():
    pay = offers.take_home(offers.Offer(ctc=1800000, variable=200000, basic=640000, pf_full_basic=True, gratuity_in_ctc=True))
    assert pay["employee_pf"] == 76800 and pay["gratuity"] == round(0.0481 * 640000)
    assert pay["tax"] > 0 and 0 < pay["variable_in_hand"] < 200000


def test_negotiation_mentions_another_offer_only_if_it_exists():
    j = job(id=1, title="Odoo Developer", company="Acme")
    offer = offers.Offer(ctc=400000)
    profile = {**PROFILE, "compensation": {"expected_india_min_annual": 500000}}
    script = offers.negotiation(j, offer, profile, [])
    assert script["below_expected"] and "₹5 LPA" in script["text"] and "another offer" not in script["text"]
    other = {"job": job(id=2), "offer": offers.Offer(ctc=600000)}
    assert "also have an offer at ₹6 LPA" in offers.negotiation(j, offer, profile, [other])["text"]
    happy = offers.negotiation(j, offers.Offer(ctc=700000), profile, [])
    assert not happy["below_expected"] and "salary review" in happy["text"]


def test_offer_form_and_compare_page(client):
    c, Session = client
    r = c.post("/jobs/2/offer", data={"ctc": "5.5 LPA", "pf_in_ctc": "1", "deadline": "25 Nov"}, follow_redirects=False)
    assert r.headers["location"].endswith("#track")
    from app.db import Job
    j = Session().get(Job, 2)
    assert j.status == "Offer Received" and offers.load(j).ctc == 550000 and j.salary_offered == "₹5.5 LPA"
    page = c.get("/offers").text
    assert "ERP Analyst" in page and "In hand a month" in page and "Reply by 25 Nov" in page
    assert "In your hand each month" in c.get("/jobs/2").text


def test_close_with_no_reply(client):
    c, Session = client
    c.post("/jobs/2/no-reply", data={"back": "/"})
    from app.db import Job
    j = Session().get(Job, 2)
    assert j.status == "Rejected" and "No reply" in j.history[-1].note


# --- drafts and CV checks -------------------------------------------------------------------------------

def test_drafts_use_only_known_facts():
    j = job(applied_date=date(2026, 11, 3), description="Python and PostgreSQL")
    f = follow_up_email(PROFILE, j)
    assert "03 November" in f["body"] and j.company in f["body"] and PROFILE["name"] in f["body"]
    t = thank_you_email(PROFILE, j)
    assert "[ADD:" in t["body"] and t["subject"].startswith("Thank you")


def test_ats_check_and_spaced_headings():
    text = "\n".join([PROFILE["name"], f"{PROFILE['contact']['email']} | +91 98765 43210", "EXPERIENCE", "word " * 100,
                      "EDUCATION", "BCA", "SKILLS", "Python"])
    checks = [c for c in cvcheck.ats_check(text, PROFILE)["checks"] if not c["text"].startswith("Read back")]  # no real jobs here
    assert all(c["ok"] for c in checks), [c["text"] for c in checks if not c["ok"]]
    spaced = text.replace("EDUCATION", "E D U C AT I O N")
    assert any("Education" in c["text"] and not c["ok"] for c in cvcheck.ats_check(spaced, PROFILE)["checks"])
    assert not cvcheck.ats_check("", PROFILE)["checks"][0]["ok"]


def test_cliches_point_out_but_never_rewrite():
    found = cvcheck.cliches("Results-driven team player.\nResponsible for Odoo modules, reports etc.")
    assert {c["phrase"].lower() for c in found} >= {"results-driven", "team player", "responsible for", "etc."}
    assert cvcheck.cliches("Built a purchase approval workflow in Odoo 16.") == []
