"""Phase 4, the application assistant: the site the form is on, Yes/No answers only when the visa decision is clear,
and recording the application after the person presses Submit themselves."""
import shutil
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import extension_api
from app.db import CVVersion, Feedback, Job
from tests.test_letters import PROFILE
from tests.test_display import client  # noqa: F401  (shared app + in-memory database)
from tests.test_phase4 import EXT, api  # noqa: F401  (the extension API on that database, and its header)

WILLING = dict(PROFILE, locations=dict(PROFILE["locations"], willing_to_relocate="Yes"))
NOT_WILLING = dict(PROFILE, locations=dict(PROFILE["locations"], willing_to_relocate="No"))


def job(location, arrangement="onsite", description="Python, Odoo ORM"):
    return SimpleNamespace(location=location, work_arrangement=arrangement, description=description)


def test_platform_names_and_channels():
    assert extension_api.platform_for("https://boards.greenhouse.io/acme/jobs/1") == {"name": "Greenhouse", "channel": "ats"}
    assert extension_api.platform_for("https://acme.wd5.myworkdayjobs.com/en-US/careers/job/x/apply") == {"name": "Workday", "channel": "ats"}
    assert extension_api.platform_for("https://jobs.lever.co/acme/1/apply")["name"] == "Lever"
    assert extension_api.platform_for("https://www.linkedin.com/jobs/view/123") == {"name": "LinkedIn", "channel": "linkedin"}
    assert extension_api.platform_for("https://www.naukri.com/job-listings-x") == {"name": "Naukri", "channel": "naukri"}
    assert extension_api.platform_for("https://acme.example/careers/apply") == {"name": "", "channel": "company_website"}


def test_yes_no_only_when_the_visa_decision_is_clear():
    india = extension_api.yes_no(WILLING, job("Chennai, India"))
    assert india["needs_sponsorship"] == "No" and india["authorized_here"] == "Yes"
    dubai = extension_api.yes_no(WILLING, job("Dubai, UAE"))
    assert dubai == {"needs_sponsorship": "Yes", "authorized_here": "No", "willing_relocate": "Yes"}
    unclear = extension_api.yes_no(WILLING, job("Remote", "remote", "Remote role with a friendly team."))
    assert unclear == {}  # "does it need a visa?" isn't clear: the person answers, nothing is guessed
    remote_india = extension_api.yes_no(WILLING, job("Remote", "remote", "Open to candidates in India."))
    assert remote_india.get("needs_sponsorship") == "No" and "willing_relocate" not in remote_india  # no move needed


def test_relocation_follows_the_profile():
    assert extension_api.yes_no(NOT_WILLING, job("Dubai, UAE"))["willing_relocate"] == "No"
    assert "willing_relocate" not in extension_api.yes_no(PROFILE, job("Dubai, UAE"))  # the profile doesn't say


def test_fill_sends_the_platform_and_yes_no(api, monkeypatch):  # noqa: F811
    c, Session = api
    monkeypatch.setattr(extension_api, "load_profile", lambda: WILLING)
    s = Session()
    s.add(Job(id=31, title="Odoo Developer", company="Acme", description="Odoo", location="Dubai, UAE",
              job_url="https://boards.greenhouse.io/acme/jobs/31"))
    s.commit()
    r = c.get("/api/fill", params={"url": "https://boards.greenhouse.io/acme/jobs/31"}, headers=EXT).json()
    assert r["platform"] == "Greenhouse" and r["job"]["id"] == 31 and not r["job"]["applied"]
    assert r["yes_no"]["needs_sponsorship"] == "Yes"
    r = c.get("/api/fill", params={"url": "https://example.org/apply"}, headers=EXT).json()
    assert r["yes_no"] == {} and r["platform"] == ""  # no saved job: profile details only


def test_submit_records_the_application_once(api, monkeypatch):  # noqa: F811
    c, Session = api
    monkeypatch.setattr(extension_api, "load_profile", lambda: WILLING)
    s = Session()
    s.add(Job(id=41, title="Odoo Developer", company="Acme", description="Odoo", location="Chennai, India",
              status="Approved", job_url="https://acme.wd3.myworkdayjobs.com/careers/job/Chennai/Odoo-Developer_R41"))
    s.add(CVVersion(job_id=41, version=2, base_key="techno_functional", status="Approved", folder="x"))
    s.commit()
    url = "https://acme.wd3.myworkdayjobs.com/careers/job/Chennai/Odoo-Developer_R41/apply"
    assert c.post("/api/applied", json={"url": url, "job_id": 41}).status_code == 403  # extension header required

    r = c.post("/api/applied", json={"url": url, "job_id": 41}, headers=EXT).json()
    assert r["recorded"] and r["path"] == "/jobs/41"
    s = Session()
    j = s.get(Job, 41)
    assert j.status == "Applied" and j.apply_channel == "ats" and j.cv_version == "v2 (B. Odoo Techno-Functional)" and j.applied_date and j.follow_up_date
    assert "Workday" in j.history[-1].note
    assert s.query(Feedback).filter_by(job_id=41, kind="applied").count() == 1

    again = c.post("/api/applied", json={"url": url, "job_id": 41}, headers=EXT).json()
    assert not again["recorded"] and again["already"]
    assert Session().query(Feedback).filter_by(job_id=41, kind="applied").count() == 1


def test_submit_on_another_page_records_nothing(api, monkeypatch):  # noqa: F811
    c, Session = api
    monkeypatch.setattr(extension_api, "load_profile", lambda: WILLING)
    s = Session()
    s.add(Job(id=51, title="Odoo Developer", company="Acme", description="Odoo", job_url="https://acme.example/careers/odoo"))
    s.commit()
    for body in ({"url": "https://other.example/apply", "job_id": 51}, {"url": "https://acme.example/careers/odoo", "job_id": "x"},
                 {"url": "https://acme.example/careers/odoo", "job_id": 999}):
        assert not c.post("/api/applied", json=body, headers=EXT).json()["recorded"]
    assert Session().get(Job, 51).status == "Discovered"


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js isn't installed")
def test_extension_form_checks_in_jsdom():
    script = Path(__file__).resolve().parents[1] / "extension" / "tests" / "fill_cases.js"
    if subprocess.run(["node", "-e", "require('jsdom')"], capture_output=True).returncode:
        pytest.skip("the jsdom package isn't installed")
    run = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout + run.stderr


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js isn't installed")
def test_extension_page_reading_checks_in_jsdom():
    script = Path(__file__).resolve().parents[1] / "extension" / "tests" / "grab_cases.js"
    if subprocess.run(["node", "-e", "require('jsdom')"], capture_output=True).returncode:
        pytest.skip("the jsdom package isn't installed")
    run = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stdout + run.stderr


def test_saving_a_linkedin_job_fills_in_the_email_snippet(api, monkeypatch):  # noqa: F811
    c, Session = api
    monkeypatch.setattr(extension_api, "load_profile", lambda: WILLING)
    s = Session()
    s.add(Job(id=42, title="Odoo Developer", company="Acme", description="", location="Chennai, India",
              status="Discovered", source="LinkedIn alert (Gmail)", job_url="https://www.linkedin.com/jobs/view/4488005720"))
    s.commit()
    text = "About the job. " + "We build Odoo 17 modules in Python and PostgreSQL for manufacturing clients. " * 6
    page = {"url": "https://www.linkedin.com/jobs/collections/recommended/?currentJobId=4488005720",  # another address
            "description": text, "apply_url": "https://careers.acme.com/jobs/42", "text": "the whole page"}
    r = c.post("/api/jobs", json=page, headers=EXT).json()
    assert r["id"] == 42 and not r["created"] and r["updated"]
    j = Session().get(Job, 42)
    assert j.description == text.strip() and j.apply_url == "https://careers.acme.com/jobs/42" and j.verify_state == "active"
    assert "python" in j.score_json  # read and scored again
    assert not c.post("/api/jobs", json=page, headers=EXT).json()["updated"]  # nothing new the second time


def test_the_apply_queue_lists_approved_jobs_and_records_their_forms(api, monkeypatch):  # noqa: F811
    c, Session = api
    monkeypatch.setattr(extension_api, "load_profile", lambda: WILLING)
    s = Session()
    s.add_all([
        Job(id=51, title="Odoo Developer", company="Acme", score=80, status="Approved",
            job_url="https://acme.example/careers/odoo-developer", apply_url="https://boards.greenhouse.io/acme/jobs/51"),
        Job(id=52, title="Odoo Consultant", company="Beta", score=90, status="Approved",
            job_url="https://www.linkedin.com/jobs/view/52"),
        Job(id=53, title="ERP Analyst", company="Gamma", score=95, status="Awaiting Review",
            job_url="https://gamma.example/jobs/53"),  # CV not approved yet: not in the queue
        Job(id=54, title="Odoo Lead", company="Delta", score=70, status="Applied",
            job_url="https://delta.example/jobs/54"),  # already applied
    ])
    s.add_all([CVVersion(job_id=51, version=1, base_key="developer", status="Approved", folder="x"),
               CVVersion(job_id=52, version=1, base_key="developer", status="Approved", folder="y"),
               CVVersion(job_id=53, version=1, base_key="developer", status="Awaiting Review", folder="z"),
               CVVersion(job_id=54, version=1, base_key="developer", status="Approved", folder="w")])
    s.commit()
    jobs = c.get("/api/queue", headers=EXT).json()["jobs"]
    assert [(j["id"], j["how"]) for j in jobs] == [(52, "open"), (51, "fill")]  # best first; LinkedIn only opened
    assert jobs[1]["url"] == "https://boards.greenhouse.io/acme/jobs/51" and jobs[1]["site"] == "Greenhouse"

    # The form moved to another address after it opened: the queued job is still the one filled and recorded.
    moved = "https://job-boards.greenhouse.io/embed/job_app?for=acme&token=51"
    assert c.get("/api/fill", params={"url": moved, "job_id": 51}, headers=EXT).json()["job"]["id"] == 51
    assert not c.post("/api/applied", json={"url": moved, "job_id": 51}, headers=EXT).json()["recorded"]
    assert c.post("/api/applied", json={"url": moved, "job_id": 51, "queued": True}, headers=EXT).json()["recorded"]
    assert [j["id"] for j in c.get("/api/queue", headers=EXT).json()["jobs"]] == [52]
    # "queued" never records a job that isn't waiting in the queue.
    assert not c.post("/api/applied", json={"url": moved, "job_id": 53, "queued": True}, headers=EXT).json()["recorded"]


def test_answers_learned_on_one_form_fill_the_next(api, monkeypatch):  # noqa: F811
    c, Session = api
    s = Session()
    s.add(Job(id=61, title="Odoo Developer", company="Acme", job_url="https://acme.example/jobs/61"))
    s.commit()
    saved = c.post("/api/answers/learn", headers=EXT, json={"job_id": 61, "url": "https://acme.example/jobs/61/apply", "answers": [
        {"q": "Which Odoo versions have you worked with?", "a": "15, 16 and 17"},
        {"q": "Why do you want to join Acme?", "a": "Odoo for factories."},
        {"q": "Gender", "a": "x"}]}).json()
    assert saved == {"saved": 2}
    got = c.post("/api/answers/match", headers=EXT, json={"url": "https://other.example/apply", "questions": [
        {"q": "Which Odoo versions have you worked with? *", "options": []},
        {"q": "Why do you want to join Acme?", "options": []},
        {"q": "Gender", "options": ["Male", "Female"]}]}).json()
    assert got == {"answers": {"Which Odoo versions have you worked with? *": "15, 16 and 17"}}  # Acme's answer stays with Acme
    assert c.post("/api/answers/match", headers=EXT, json={"job_id": 61, "questions": [{"q": "Why do you want to join Acme?"}]}
                  ).json()["answers"] == {"Why do you want to join Acme?": "Odoo for factories."}
    assert c.post("/api/answers/match", json={"questions": []}).status_code == 403  # extension header required


def test_the_knock_out_check_before_applying(api, monkeypatch):  # noqa: F811
    import json
    from app import knockout
    c, Session = api
    monkeypatch.setattr(extension_api, "load_profile", lambda: WILLING)
    score = {"hard_blockers": ["Needs German, which isn't among the languages in your profile."],
             "concerns": ["Asks for 5+ years, well above your 1 year.", "Provisional score: paste the full job description for an accurate match.",
                          "Pay is below your minimum.", "Needs a move to a place that isn't on your list."]}
    s = Session()
    s.add(Job(id=71, title="Odoo Berater", company="Gmbh", score=70, status="Approved", job_url="https://gmbh.example/jobs/71",
              score_json=json.dumps(score), verify_state="expired"))
    s.add(CVVersion(job_id=71, version=1, base_key="developer", status="Approved", folder="x"))
    s.commit()
    items = knockout.check(Session().get(Job, 71))
    assert [(i["level"], i["kind"]) for i in items] == [("stop", "language"), ("stop", "closed"), ("check", "years"),
                                                        ("check", "pay"), ("check", "place"), ("check", "details")]
    assert items[-1]["text"] == knockout.DETAILS
    queued = c.get("/api/queue", headers=EXT).json()["jobs"][0]
    assert [k["level"] for k in queued["knockouts"]].count("stop") == 2


def test_proof_is_kept_with_an_applied_job(api, monkeypatch, tmp_path):  # noqa: F811
    import base64
    from app import proof as proof_mod
    c, Session = api
    monkeypatch.setattr(proof_mod, "OUTPUT_DIR", tmp_path)
    s = Session()
    s.add_all([Job(id=81, title="Odoo Developer", company="Acme", status="Applied"),
               Job(id=82, title="ERP Analyst", company="Beta", status="Approved")])
    s.commit()
    jpeg = "data:image/jpeg;base64," + base64.b64encode(b"\xff\xd8\xff\xe0 fake jpeg").decode()
    r = c.post("/api/proof", headers=EXT, json={"job_id": 81, "text": "Thank you for applying to Acme!", "image": jpeg}).json()
    assert r == {"saved": True, "confirmed": True}
    j = Session().get(Job, 81)
    assert j.proof_confirmed == 1 and j.proof_text.startswith("Thank you") and (tmp_path / j.proof_image).read_bytes().startswith(b"\xff\xd8")
    assert c.post("/api/proof", headers=EXT, json={"job_id": 82, "text": "x"}).json() == {"saved": False}  # not applied
    bad = c.post("/api/proof", headers=EXT, json={"job_id": 81, "text": "Error: try again", "image": "data:image/png;base64,iVBOR"}).json()
    assert bad == {"saved": True, "confirmed": False}


def test_the_job_page_shows_the_proof(client):  # noqa: F811
    c, Session = client
    s = Session()
    j = s.get(Job, 2)  # applied
    j.proof_text, j.proof_confirmed, j.proof_image = "Thank you for applying to Beta.", 1, "proof/job-2.jpg"
    j.follow_ups = 1
    s.commit()
    html = c.get("/jobs/2").text
    assert "The employer&#39;s page confirmed it" in html or "The employer's page confirmed it" in html
    assert 'href="/files/proof/job-2.jpg"' in html and "Followed up 1 of 2 times." in html


def test_submit_for_you_only_where_allowed(api, monkeypatch, tmp_path):  # noqa: F811
    import json
    from app import settings
    from app.db import StatusChange
    c, Session = api
    monkeypatch.setattr(extension_api, "load_profile", lambda: WILLING)
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")
    s = Session()
    stop = json.dumps({"hard_blockers": ["Needs German, which isn't among the languages in your profile."], "concerns": []})
    s.add_all([
        Job(id=91, title="Odoo Developer", company="Acme", score=90, status="Approved", job_url="https://boards.greenhouse.io/acme/jobs/91"),
        Job(id=92, title="Odoo Consultant", company="Beta", score=80, status="Approved", job_url="https://beta.wd3.myworkdayjobs.com/job/92"),
        Job(id=93, title="Odoo Berater", company="Gmbh", score=70, status="Approved", job_url="https://jobs.lever.co/gmbh/93", score_json=stop),
    ])
    s.add_all([CVVersion(job_id=i, version=1, base_key="developer", status="Approved", folder="x") for i in (91, 92, 93)])
    s.commit()
    off = {j["id"]: (j["auto_submit"], j["auto_submit_note"]) for j in c.get("/api/queue", headers=EXT).json()["jobs"]}
    assert off[91] == (False, "Submit for you is off.")  # off until you turn it on
    settings.save(auto_submit=1)
    on = {j["id"]: (j["auto_submit"], j["auto_submit_note"]) for j in c.get("/api/queue", headers=EXT).json()["jobs"]}
    assert on[91] == (True, "")
    assert not on[92][0] and "Greenhouse, Lever, Ashby and Workable" in on[92][1]   # Workday: you submit
    assert not on[93][0] and "may stop" in on[93][1]                                 # a stop in its check
    r = c.post("/api/applied", headers=EXT, json={"url": "https://boards.greenhouse.io/acme/jobs/91", "job_id": 91,
                                                   "queued": True, "auto": True}).json()
    assert r["recorded"]
    note = Session().query(StatusChange).filter_by(job_id=91, to_status="Applied").one().note
    assert extension_api.AUTO_NOTE in note and "10 seconds to stop it" in note
    monkeypatch.setattr(extension_api, "AUTO_SUBMIT_DAILY", 1)
    s = Session()
    s.add(Job(id=94, title="Odoo Lead", company="Delta", score=60, status="Approved", job_url="https://jobs.ashbyhq.com/delta/94"))
    s.add(CVVersion(job_id=94, version=1, base_key="developer", status="Approved", folder="z"))
    s.commit()
    capped = {j["id"]: j for j in c.get("/api/queue", headers=EXT).json()["jobs"]}[94]
    assert not capped["auto_submit"] and "Today's 1 submissions" in capped["auto_submit_note"]
