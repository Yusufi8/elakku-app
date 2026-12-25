"""The swipe deck: which jobs it shows, in which order, and what Yes, No and Later do."""
import json
from datetime import date, timedelta

from app import main, swipe
from app.db import CVVersion, Feedback, Job
from tests.test_display import client  # noqa: F401  (shared app + in-memory database)
from tests.test_letters import PROFILE

TODAY = date(2026, 12, 1)
JD = ("We are hiring an Odoo developer in Chennai to build custom modules in Python, design QWeb reports and support "
      "users across Sales, Purchase and Inventory. You will work with the functional team on requirements, testing "
      "and go-live, and train users. Odoo 16 or later, PostgreSQL and Git are expected. ") * 2
SCORE = json.dumps({"total": 88, "matching_skills": ["odoo", "python"], "missing_required": ["accounting"],
                    "criteria": [{"name": "Location / work arrangement", "points": 10, "max_points": 10, "reasons": ["Chennai: your current city."]},
                                 {"name": "Sponsorship / relocation", "points": 5, "max_points": 5, "reasons": ["India: no visa needed."]}]})


def job(id, score, status="Verified", rec="Strong apply", **kw):
    fields = {"title": f"Odoo Developer {id}", "company": f"Co {id}", "location": "Chennai, India", "description": JD,
              "score_json": SCORE, **kw}
    return Job(id=id, status=status, score=score, recommendation=rec, **fields)


def test_deck_order_and_what_it_leaves_out():
    jobs = [job(1, 70, rec="Apply"), job(2, 90), job(3, 95, status="Applied"), job(4, 99, status="Not Interested"),
            job(5, 85, snoozed_until=TODAY + timedelta(days=1)), job(6, 80, verify_state="expired"), job(7, 40, rec="Skip")]
    ids = [c["job"].id for c in swipe.deck(jobs, PROFILE, today=TODAY)]
    assert ids == [2, 1]  # strong matches first; applied, set aside, put off, closed and weak matches stay out
    assert [c["job"].id for c in swipe.deck(jobs, PROFILE, today=TODAY + timedelta(days=1))] == [2, 5, 1]  # Later is back
    assert len(swipe.deck([job(i, 90) for i in range(10, 25)], PROFILE, size=10, today=TODAY)) == 10
    approved = job(8, 99, status="Approved")
    approved.cv_versions = [CVVersion(version=1, base_key="techno_functional", status="Approved", folder="x")]
    assert 8 not in [c["job"].id for c in swipe.deck([approved, job(2, 90)], PROFILE, today=TODAY)]  # waits under Ready to send


def test_card_reasons_come_from_the_score():
    card = swipe.deck([job(2, 90)], PROFILE, today=TODAY)[0]
    assert card["why"]["have"] == ["odoo", "python"] and card["why"]["missing"] == ["accounting"]
    assert card["why"]["place"].startswith("Chennai") and card["step"][0] == "cv"


def test_no_sets_the_job_aside_and_learns_the_reason(client):  # noqa: F811
    c, Session = client
    s = Session()
    s.add(job(31, 90))
    s.add(CVVersion(id=301, job_id=31, version=1, base_key="techno_functional", status="Awaiting Review", folder="x"))
    s.commit()
    r = c.post("/swipe/31", data={"action": "no", "reason": "location"}).json()
    assert r["ok"]
    s = Session()
    assert s.get(Job, 31).status == "Not Interested" and s.get(CVVersion, 301).status == "Rejected"
    assert s.query(Feedback).filter_by(job_id=31, kind="not_interested").one().detail == "location"


def test_yes_approves_the_waiting_cv(client):  # noqa: F811
    c, Session = client
    s = Session()
    s.add(job(32, 90, status="Awaiting Review"))
    s.add(CVVersion(id=302, job_id=32, version=1, base_key="techno_functional", status="Awaiting Review", folder="x"))
    s.commit()
    assert c.post("/swipe/32", data={"action": "yes"}).json()["ok"]
    s = Session()
    assert s.get(CVVersion, 302).status == "Approved" and s.get(Job, 32).status == "Approved"
    again = c.post("/swipe/32", data={"action": "yes"}).json()
    assert not again["ok"]  # nothing left waiting: never approves twice


def test_yes_reports_a_cv_that_fails_the_truth_check(client, monkeypatch):  # noqa: F811
    c, Session = client
    s = Session()
    s.add(job(33, 90, status="Awaiting Review"))
    s.add(CVVersion(id=303, job_id=33, version=1, base_key="techno_functional", status="Awaiting Review", folder="x"))
    s.commit()

    def refuse(db, v, approve, note=""):
        raise ValueError("2 line(s) on this CV aren't backed by your profile.")
    monkeypatch.setattr(swipe, "review", refuse)
    r = c.post("/swipe/33", data={"action": "yes"}).json()
    assert not r["ok"] and "aren't backed" in r["message"] and r["fix"] == "/cv/303"
    assert Session().get(CVVersion, 303).status == "Awaiting Review"


def test_later_puts_the_job_off_until_tomorrow(client):  # noqa: F811
    c, Session = client
    s = Session()
    s.add(job(34, 90))
    s.commit()
    assert c.post("/swipe/34", data={"action": "later"}).json()["ok"]
    assert Session().get(Job, 34).snoozed_until == date.today() + timedelta(days=1)


def test_yes_without_a_cv_makes_one(client, monkeypatch):  # noqa: F811
    c, Session = client
    s = Session()
    s.add(job(35, 90))
    s.commit()
    made = []

    def fake_package(db, j, base_key=None):
        made.append(j.id)
        v = CVVersion(job_id=j.id, version=1, base_key="techno_functional", status="Awaiting Review", folder="x")
        db.add(v)
        db.commit()
        return v
    monkeypatch.setattr(swipe, "generate_package", fake_package)
    r = c.post("/swipe/35/make").json()
    assert r["ok"] and made == [35] and Session().get(Job, 35).status == "Shortlisted"


def test_the_deck_page(client, monkeypatch):  # noqa: F811
    c, Session = client
    monkeypatch.setattr(main, "load_profile", lambda: PROFILE)
    s = Session()
    s.add(job(36, 92))
    s.commit()
    html = c.get("/swipe").text
    assert "Odoo Developer 36" in html and "You have:" in html and "They want, you don't list:" in html
    assert 'data-step="cv"' in html and "swipe.js" in html
    assert 'href="/swipe"' in c.get("/").text  # the Today page and the tab bar lead here


def test_a_company_gets_at_most_two_cards_a_day():
    jobs = [job(70 + i, 95 - i, company="Captivea Software Private Limited") for i in range(5)] + [job(80, 70, rec="Apply")]
    ids = [c["job"].id for c in swipe.deck(jobs, PROFILE, today=TODAY)]
    assert ids == [70, 71, 80]  # the other three Captivea jobs wait for later days
    assert swipe.company_key("Captivea Software Private Limited") == swipe.company_key("CAPTIVEA SOFTWARE PVT. LTD.") == "captivea"


def test_no_reasons_move_similar_jobs_down_and_say_why():
    no_toulouse = job(90, 80, location="Toulouse, France")
    low_pay = job(91, 80, salary_max_annual=400000.0, salary_currency="INR")
    senior = job(92, 80, experience_min_years=5.0)
    contract = job(93, 80)
    contract.title = "Odoo Developer (Contract)"
    said_no = [(no_toulouse, "location"), (low_pay, "salary too low"), (senior, "too senior"), (contract, "contract/freelance"),
               (job(94, 80, company="Acme Corp"), "company")]
    candidates = [job(1, 90, location="Toulouse, France"), job(2, 85, salary_max_annual=360000.0, salary_currency="INR"),
                  job(3, 84, experience_min_years=6.0), job(4, 83), job(5, 82, company="ACME CORP PRIVATE LIMITED"),
                  job(6, 70, rec="Apply")]
    candidates[3].title = "Freelance Odoo Developer"
    cards = swipe.deck(candidates, PROFILE, today=TODAY, said_no=said_no)
    ids = [c["job"].id for c in cards]
    assert 5 not in ids  # you said No to that company
    assert ids[0] == 6  # the only job with nothing against it now comes first, though it scored lower
    learned = {c["job"].id: " ".join(c["learned"]) for c in cards}
    assert "Toulouse" in learned[1] and "pay" in learned[2] and "6+ years" in learned[3] and "contract" in learned[4]
    assert cards[0]["job"].score == 70  # scores are never changed, only the order


def test_apply_now_goes_to_the_employers_form_or_the_email_page():
    company = job(50, 90, job_url="https://www.linkedin.com/jobs/view/4488005720")
    company.apply_url = "https://careers.acme.com/jobs/42"
    t = swipe.apply_target(company)
    assert t["url"] == "https://careers.acme.com/jobs/42" and t["new_tab"] and t["label"] == "Apply now on Company website"
    board = job(51, 90, job_url="https://www.linkedin.com/jobs/view/4488005721")
    assert swipe.apply_target(board)["url"].startswith("https://www.linkedin.com") and "LinkedIn" in swipe.apply_target(board)["label"]
    mail = job(52, 90, description="Send your CV to hr@acme.in. " + JD)
    t = swipe.apply_target(mail)
    assert t["url"] == "/approve#ready-52" and not t["new_tab"] and t["label"] == "Write the email"
    assert swipe.deck([company], PROFILE, today=TODAY)[0]["apply"]["url"] == "https://careers.acme.com/jobs/42"


def test_each_card_says_how_many_of_the_jobs_skills_you_cover():
    score = json.dumps({"matching_skills": ["odoo", "python", "postgresql"], "missing_required": ["accounting"],
                        "extracted": {"required_skills": ["odoo", "python", "accounting"], "preferred_skills": ["postgresql"]},
                        "criteria": []})
    card = swipe.deck([job(60, 90, score_json=score)], PROFILE, today=TODAY)[0]
    assert (card["why"]["covered"], card["why"]["asked"]) == (3, 4)
    assert swipe.coverage({}) == {"asked": 0, "covered": 0}  # an old score without the job's skills shows nothing
