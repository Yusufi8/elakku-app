"""The profile form: what it shows is what it saves, and CV import never invents lines."""
import json
from html.parser import HTMLParser

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.cvimport as cvimport
import app.profile as profile_mod
from app import main
from app.db import Base
from app.profile_form import apply_profile_form, international_from_text, money
from tests.test_resume import PROFILE


class FormFields(HTMLParser):
    """What a browser submits for <form id=profileform> when nothing is touched."""
    def __init__(self):
        super().__init__()
        self.fields, self.inside, self.textarea = {}, False, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "form":
            self.inside = a.get("id") == "profileform"
        if not self.inside or "name" not in a:
            return
        if tag == "input":
            if a.get("type") in ("checkbox", "radio"):
                if "checked" in a:
                    self.fields[a["name"]] = "on"
            elif a.get("type") != "file":
                self.fields[a["name"]] = a.get("value", "")
        elif tag == "textarea":
            self.textarea = a["name"]
            self.fields[self.textarea] = ""

    def handle_data(self, data):
        if self.textarea:
            self.fields[self.textarea] += data

    def handle_endtag(self, tag):
        if tag == "textarea":
            if self.textarea:  # browsers drop one leading newline in a textarea
                self.fields[self.textarea] = self.fields[self.textarea].removeprefix("\n")
            self.textarea = None
        if tag == "form":
            self.inside = False


@pytest.fixture
def client(tmp_path, monkeypatch):
    path = tmp_path / "master_profile.json"
    p = json.loads(json.dumps(PROFILE))
    p["compensation"] = {"current_ctc_answer": "Discuss later", "expected_india_min_annual": 500000,
                         "expected_india_answer": "₹5 LPA or above", "expected_international": {"UAE": "AED 9,000 per month"}}
    p["application_facts"] = {"notice_period": "Immediate joiner", "authorized_to_work_in": ["India"],
                              "needs_sponsorship_outside_india": True}
    p["exclusions"] = ["Tally integration is incomplete"]
    path.write_text(json.dumps(p))
    monkeypatch.setattr(profile_mod, "PROFILE_PATH", path)
    monkeypatch.setattr(cvimport, "DRAFT_PATH", tmp_path / "draft.json")
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    main.app.dependency_overrides[main.get_db] = lambda: Session()
    yield TestClient(main.app, client=("127.0.0.1", 50000)), path
    main.app.dependency_overrides.clear()


def submitted(client, section="all"):
    parser = FormFields()
    parser.feed(client.get(f"/profile?edit={section}").text)
    return parser.fields


def test_saving_the_untouched_form_keeps_the_profile(client):
    c, path = client
    before = json.loads(path.read_text())
    fields = submitted(c)
    assert "emp.0.h.0.text" in fields and "skills.technical" in fields
    r = c.post("/profile", data=fields, follow_redirects=False)
    assert r.headers["location"] == "/profile?saved=1"
    after = json.loads(path.read_text())
    for k in ("name", "employment", "projects", "education", "exclusions", "application_facts", "compensation"):
        assert after[k] == before[k], k
    assert {k: v for k, v in after["skills"].items() if v} == {k: v for k, v in before["skills"].items() if v}


def test_form_edits_are_saved(client):
    c, path = client
    f = submitted(c)
    f["emp.0.h.0.text"] = "Edited line."
    f["emp.0.new"] = "A new true line."
    f["emp.0.h.1.delete"] = "on"
    f["skills.tools"] = "Docker, Figma"
    f["comp.expected_india_min_annual"] = "6 LPA"
    c.post("/profile", data=f)
    p = json.loads(path.read_text())
    hs = [h["text"] for h in p["employment"][0]["highlights"]]
    assert hs[0] == "Edited line." and hs[-1] == "A new true line." and len(hs) == len(PROFILE["employment"][0]["highlights"])
    assert p["skills"]["tools"] == ["Docker", "Figma"]
    assert p["compensation"]["expected_india_min_annual"] == 600000


def test_bad_dates_are_refused(client):
    c, path = client
    f = submitted(c)
    f["emp.0.start"] = "last year"
    r = c.post("/profile", data=f, follow_redirects=False)
    assert "error" in r.headers["location"]
    assert json.loads(path.read_text())["employment"][0]["start"] == PROFILE["employment"][0]["start"]


def test_money_and_international():
    assert money("500000") == 500000 and money("5,00,000") == 500000 and money("5 LPA") == 500000 and money("4.5") == 450000
    assert money("") is None
    assert international_from_text("AED 9,000 per month") == "AED 9,000 per month"
    assert international_from_text("UAE: AED 9,000\nSingapore: SGD 4,000") == {"UAE": "AED 9,000", "Singapore": "SGD 4,000"}
    assert international_from_text("") is None


def test_unknown_keys_survive():
    p = json.loads(json.dumps(PROFILE))
    p["my_own_field"] = 1
    assert apply_profile_form(p, {"name": "X"})["my_own_field"] == 1


# --- CV import -------------------------------------------------------------------------

CV_TEXT = """ASHA RAO
Coimbatore, India | +91 90000 12345 | someone@example.com | linkedin.com/in/someone | github.com/someone
EXPERIENCE
Odoo Developer, Acme Ltd, Chennai   Jul 2025 - Present
• Built purchase approval workflows in Odoo 16.
• Wrote QWeb reports for packing lists.
SKILLS: Python, PostgreSQL, Odoo
"""


def test_basic_fields_from_text():
    b = cvimport.basic_fields(CV_TEXT)
    assert b["name"] == "Asha Rao" and b["email"] == "someone@example.com"
    assert b["phone"].startswith("+91") and b["linkedin"] == "https://linkedin.com/in/someone"


def test_ai_import_drops_invented_lines(monkeypatch):
    monkeypatch.setattr(cvimport.ai, "ai_status", lambda: {"available": True, "model": "m", "message": ""})
    monkeypatch.setattr(cvimport.ai, "chat_json", lambda *a, **k: {
        "name": "Asha Rao", "current_designation": "Odoo Developer",
        "employment": [{"company": "Acme Ltd", "title": "Odoo Developer", "start": "2025-07", "end": None,
                        "highlights": ["Built purchase approval workflows in Odoo 16.",
                                       "Led a team of 12 engineers and cut costs by 40%."]},
                       {"company": "Made Up Corp", "title": "CTO", "start": "2020-01", "highlights": []}],
        "skills": ["Python", "PostgreSQL", "Kubernetes"]})
    draft, notes = cvimport.build_draft(json.loads(json.dumps(PROFILE)), CV_TEXT)
    assert [j["company"] for j in draft["employment"]] == ["Acme Ltd"]
    assert [h["text"] for h in draft["employment"][0]["highlights"]] == ["Built purchase approval workflows in Odoo 16."]
    assert "Kubernetes" not in json.dumps(draft["skills"])
    assert any("weren't in your CV" in n for n in notes)


def test_import_without_ai_reads_the_cv_by_its_headings(monkeypatch):
    monkeypatch.setattr(cvimport.ai, "ai_status", lambda: {"available": False, "model": "m", "message": "Ollama isn't running."})
    draft, notes = cvimport.build_draft(json.loads(json.dumps(PROFILE)), CV_TEXT)
    assert draft["contact"]["email"] == "someone@example.com"
    (job,) = draft["employment"]  # the CV's job, word for word: title, company, place and dates on one line
    assert (job["title"], job["company"], job["location"], job["start"], job["end"]) == ("Odoo Developer", "Acme Ltd", "Chennai", "2025-07", None)
    assert [h["text"] for h in job["highlights"]] == ["Built purchase approval workflows in Odoo 16.", "Wrote QWeb reports for packing lists."]
    assert {"Python", "PostgreSQL", "Odoo"} <= set(draft["skills"]["technical"] + draft["skills"]["functional"])  # "SKILLS: …" on one line
    assert "headings" in notes[0]


def test_import_route_makes_a_draft_and_save_applies_it(client, monkeypatch):
    c, path = client
    monkeypatch.setattr(cvimport.ai, "ai_status", lambda: {"available": False, "model": "m", "message": "off"})
    r = c.post("/setup/import", files={"cv": ("cv.txt", CV_TEXT.encode() * 2, "text/plain")}, follow_redirects=False)
    assert r.headers["location"] == "/profile"
    page = c.get("/profile").text
    assert "Imported from your CV" in page and "someone@example.com" in page
    assert json.loads(path.read_text())["contact"].get("email") != "someone@example.com"  # not saved yet
    c.post("/profile", data=submitted(c))
    assert json.loads(path.read_text())["contact"]["email"] == "someone@example.com"
    assert not cvimport.DRAFT_PATH.exists()


def test_dates_are_read_from_the_cv_itself():
    assert cvimport.to_month("Apr 2026") == "2026-04" and cvimport.to_month("September 2024") == "2024-09"
    assert cvimport.to_month("04/2026") == "2026-04" and cvimport.to_month("Present") == ""
    assert cvimport.dates_near(CV_TEXT, "Acme Ltd") == ("2025-07", None)


def test_missing_jobs_are_pointed_out(monkeypatch):
    text = CV_TEXT + "\nIntern, Other Co, Chennai   Jan 2025 - Jun 2025\n• Fixed bugs.\n"
    monkeypatch.setattr(cvimport.ai, "ai_status", lambda: {"available": True, "model": "m", "message": ""})
    monkeypatch.setattr(cvimport.ai, "chat_json", lambda *a, **k: {
        "employment": [{"company": "Acme Ltd", "title": "Odoo Developer", "start": "", "highlights": []}]})
    draft, notes = cvimport.build_draft(json.loads(json.dumps(PROFILE)), text)
    assert draft["employment"][0]["start"] == "2025-07"
    assert any("list 2 jobs but only 1 was read" in n for n in notes)


def test_profile_opens_as_a_summary_with_edit_buttons(client):
    c, path = client
    page = c.get("/profile").text
    assert 'name="emp.0.h.0.text"' not in page  # no edit boxes until you ask
    assert PROFILE["employment"][0]["highlights"][0]["text"][:40] in page
    for section in ("about", "where", "experience", "projects", "skills", "education", "answers", "never"):
        assert f"/profile?edit={section}" in page


def test_editing_one_section_keeps_the_rest(client):
    c, path = client
    before = json.loads(path.read_text())
    f = submitted(c, "skills")
    assert "skills.technical" in f and "emp.0.company" not in f and f["section"] == "skills"
    f["skills.tools"] = "Docker, Figma"
    r = c.post("/profile", data=f, follow_redirects=False)
    assert r.headers["location"] == "/profile?saved=1#skills"
    after = json.loads(path.read_text())
    assert after["skills"]["tools"] == ["Docker", "Figma"]
    for k in ("name", "employment", "projects", "education", "application_facts", "compensation", "preferences"):
        assert after[k] == before[k], k


def test_profile_strength_lists_what_to_add():
    from app.profile_form import profile_strength
    pct, todo = profile_strength({"name": "Your Name", "contact": {}, "skills": {}})
    assert pct < 30 and any(t["section"] == "experience" for t in todo)


def test_cv_import_keeps_only_what_the_cv_shows(monkeypatch):
    cv_text = ("Asha Rao\nasha@example.com\nJunior Accountant, Lotus Traders\n2021 - 2023\n"
               "Reconciled 3 bank accounts every month for the finance team\nB.Com, Madras University")
    monkeypatch.setattr(cvimport.ai, "ai_status", lambda: {"available": True, "model": "m", "message": ""})
    monkeypatch.setattr(cvimport.ai, "chat_json", lambda *a, **k: {
        "name": "Asha Rao",
        "employment": [{"company": "Lotus Traders", "title": "Senior Finance Manager", "start": "2016-01", "end": "",
                        "highlights": ["Reconciled 30 bank accounts every month for the finance team",
                                       "Reconciled 3 bank accounts every month for the finance team"]}],
        "education": [{"degree": "B.Com", "institution": "IIM Ahmedabad", "years": "2018"}]})
    draft, notes = cvimport.build_draft(json.loads(json.dumps(PROFILE)), cv_text)
    job = draft["employment"][0]
    assert job["title"] == "" and job["start"] == ""  # the model's upgrade and its 2016 aren't in the CV
    assert [h["text"] for h in job["highlights"]] == ["Reconciled 3 bank accounts every month for the finance team"]
    assert draft["education"][0]["institution"] == "" and draft["education"][0]["years"] == ""
    assert draft["current_designation"] != "Senior Finance Manager"
    assert any("Left blank" in n for n in notes)


def test_a_new_profile_from_a_cv_goes_to_one_short_step_then_the_first_search(client, monkeypatch):
    c, path = client
    p = json.loads(path.read_text())
    p.setdefault("preferences", {})["target_roles"] = []  # a new person hasn't chosen roles yet
    p["locations"] = {"current_working": "Bengaluru, Karnataka, India"}
    path.write_text(json.dumps(p))
    monkeypatch.setattr(cvimport.ai, "ai_status", lambda: {"available": False, "model": "m", "message": "off"})
    c.post("/setup/import", files={"cv": ("cv.txt", CV_TEXT.encode() * 2, "text/plain")})
    r = c.post("/profile", data=submitted(c), follow_redirects=False)
    assert r.headers["location"] == "/setup/search"
    page = c.get("/setup/search").text
    assert "A few questions" in page and "Odoo Developer" in page and "Bengaluru" in page  # from the CV
    started = []
    monkeypatch.setattr(main, "start_background", lambda trigger="manual": started.append(trigger) or True)
    r = c.post("/setup/search", data={"roles": "Odoo Developer\nERP Consultant", "places": "Bengaluru\nRemote", "relocate": "1"},
               follow_redirects=False)
    assert r.headers["location"].startswith("/?msg=Looking%20for%20your%20first%20jobs") and started == ["first"]
    saved = json.loads(path.read_text())
    assert saved["preferences"]["target_roles"] == ["Odoo Developer", "ERP Consultant"]
    assert saved["locations"]["preferred"] == ["Bengaluru", "Remote"] and saved["locations"]["willing_to_relocate"] == "Yes"
    assert c.post("/setup/search", data={"roles": " "}, follow_redirects=False).headers["location"].startswith("/setup/search?error=")
