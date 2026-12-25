"""Sharper CVs: numbers in your CV lines (asked once, never invented), the recruiter check on every CV, and the
1-page CV for job sites."""
import copy
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import chat, cvcheck, cvdoc, main, packages, sharpen, tgui
from app.db import Base, CVVersion, Job
from app.evidence import check_cv
from app.resume import build_cv
from tests.test_resume import PROFILE


@pytest.fixture
def profile(monkeypatch, tmp_path):
    """Your profile, kept in memory: sharpen reads and saves it like the real file."""
    box = {"p": copy.deepcopy(PROFILE)}
    monkeypatch.setattr(sharpen, "load_profile", lambda: copy.deepcopy(box["p"]))
    monkeypatch.setattr(sharpen, "save_profile", lambda p: box.update(p=copy.deepcopy(p)))
    monkeypatch.setattr(sharpen, "refresh_later", lambda extra=None: box.setdefault("refreshed", []).append(extra))
    monkeypatch.setattr(chat, "MEMORY", tmp_path / "memory.json")
    return box


def line(box, ji=0, hi=0):
    return box["p"]["employment"][ji]["highlights"][hi]


def test_version_numbers_and_years_are_not_measures():
    assert not sharpen.measured("Own Odoo 16 Enterprise support since 2023, with Python 3.11.")
    assert sharpen.measured("Trained 40 users on Odoo 16.")
    assert sharpen.measured("Cut month-end close by 30%.")


def test_each_line_gets_a_question_that_fits_it():
    assert "train" in sharpen.question_for("Trained Sales and Inventory users on new workflows.")[0]
    assert "records" in sharpen.question_for("Cleaned contact and product master data.")[0]
    # judged on the CV's short wording first: the full line's "issue" doesn't make this a support question
    assert "time" in sharpen.question_for("Replaced manual material requests with one Odoo flow.",
                                          "Replaced manual requests; each issue goes to stores.")[0]


def test_asks_only_lines_without_a_figure_latest_job_first(profile):
    todo = sharpen.lacking(profile["p"])
    assert [t["company"] for t in todo][:1] == ["Now Co"] and len(todo) == 6
    assert all(t["question"] and t["example"] for t in todo)


def test_your_number_goes_into_the_profile_line(profile):
    h = sharpen.add(0, 1, "about 40 users in 5 teams")
    assert h["text"] == "Trained Sales and Inventory users on new workflows (about 40 users in 5 teams)."
    assert h["metric"] == "about 40 users in 5 teams" and h["before"]["text"].endswith("new workflows.")
    assert line(profile, 0, 1) == h
    assert len(sharpen.lacking(profile["p"])) == 5 and sharpen.counts(profile["p"]) == (1, 6)


def test_a_number_without_digits_or_without_what_it_counts_is_refused(profile):
    with pytest.raises(ValueError, match="digits"):
        sharpen.add(0, 1, "many users")
    with pytest.raises(ValueError, match="40 what"):
        sharpen.add(0, 1, "40")
    with pytest.raises(ValueError, match="lost the number"):
        sharpen.add(0, 1, "40 users", line="Trained users on new workflows.")
    assert "metric" not in line(profile, 0, 1)


def test_your_own_wording_is_the_cv_line(profile):
    h = sharpen.add(0, 1, "40 users", line="Trained 40 Sales and Inventory users on new workflows.")
    assert h["short"] == "Trained 40 Sales and Inventory users on new workflows."
    assert h["text"].endswith("(40 users).")


def test_skip_is_remembered_and_undo_puts_the_line_back(profile):
    sharpen.skip(0, 0)
    assert line(profile)["metric"] == "" and all(t["h"] != 0 or t["job"] != 0 for t in sharpen.lacking(profile["p"]))
    sharpen.add(0, 1, "40 users")
    new = line(profile, 0, 1)["text"]
    sharpen.undo(0, 1)
    assert line(profile, 0, 1)["text"] == "Trained Sales and Inventory users on new workflows."
    assert "metric" not in line(profile, 0, 1) and "before" not in line(profile, 0, 1)
    assert profile["refreshed"][-1] == {new: "Trained Sales and Inventory users on new workflows."}  # waiting CVs go back too


def test_a_cv_with_your_number_is_backed_by_the_profile(profile):
    sharpen.add(0, 1, "about 40 users")
    p = profile["p"]
    two, one = build_cv(p, "developer", 2)[0], build_cv(p, "developer", 1)[0]
    doc = cvdoc.from_content(two, one)
    assert any("about 40 users" in b for j in two.experience for b in j["bullets"])
    assert check_cv(doc, p)["problems"] == 0


@pytest.fixture
def db():
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    return sessionmaker(bind=e, expire_on_commit=False)()


def _version(db, status, bullet):
    doc = cvdoc.from_content(build_cv(PROFILE, "developer", 2)[0], build_cv(PROFILE, "developer", 1)[0])
    exp = next(s for s in doc["sections"] if s["key"] == "experience")
    exp["items"][0]["bullets"][0]["text"] = bullet
    job = Job(title="Odoo Developer", company="Acme", status="Discovered", description="")
    v = CVVersion(job=job, version=1, base_key="developer", folder="x", files_json="{}", package_json="{}",
                  status=status, doc_json=json.dumps(doc))
    db.add_all([job, v])
    db.commit()
    return v


def test_waiting_cvs_get_the_new_line_approved_ones_keep_theirs(profile, db, monkeypatch):
    old = "Trained Sales and Inventory users on new workflows."
    waiting, approved = _version(db, "Awaiting Review", old), _version(db, "Approved", old)
    sharpen.add(0, 1, "40 users")
    saved = []
    monkeypatch.setattr(packages, "save_edits", lambda db, v, doc: saved.append((v.id, doc)))
    monkeypatch.setattr(cvdoc, "page_count", lambda doc, pages: 1)
    assert sharpen.refresh_waiting(db, profile["p"]) == 1
    vid, doc = saved[0]
    assert vid == waiting.id and vid != approved.id
    bullets = [b["text"] for s in doc["sections"] if s["key"] == "experience" for j in s["items"] for b in j["bullets"]]
    assert "Trained Sales and Inventory users on new workflows (40 users)." in bullets and old not in bullets
    assert sharpen.refresh_waiting(db, PROFILE) == 0  # nothing added: nothing changes


def test_numbers_by_chatting_one_line_at_a_time(profile):
    out = sharpen.chat_start()
    assert "Built QWeb PDF reports" in out[-1]["text"] and out[-1]["ask"]
    out = sharpen.chat_answer("skip")
    assert "Skipped" in out[0]["text"] and "Trained Sales" in out[-1]["text"]
    out = sharpen.chat_answer("lots")
    assert "digits" in out[0]["text"]  # asked again, nothing saved
    out = sharpen.chat_answer("about 40 users")
    assert "(about 40 users)" in out[0]["text"] and line(profile, 0, 1)["metric"] == "about 40 users"
    out = sharpen.chat_answer("stop")
    assert "stopped" in out[0]["text"] and chat._state().get("_numbers") is None and profile["refreshed"]


def test_telegram_routes_numbers_and_keeps_links_out(profile, monkeypatch, tmp_path):
    monkeypatch.setattr(tgui, "STATE", tmp_path / "state.json")
    sent = []
    monkeypatch.setattr(tgui, "send", lambda msgs: sent.extend(msgs))
    tgui.handle({"message": {"text": "numbers"}})
    assert chat._state().get("_numbers") and "Built QWeb" in sent[-1]["text"]
    monkeypatch.setattr("app.telegram.answer", lambda t: "saved")
    sent.clear()
    tgui.handle({"message": {"text": "https://acme.example/jobs/12345 apply"}})
    assert "metric" not in line(profile, 0, 0)  # a pasted job link is never taken as your number


def _rc_version(doc, one_pages=1):
    return SimpleNamespace(id=7, doc_json=json.dumps(doc), files_json="{}",
                           package_json=json.dumps({"formats": {"1": {"actual_pages": one_pages}}}))


def test_recruiter_check_on_a_cv(monkeypatch):
    doc = cvdoc.from_content(build_cv(PROFILE, "developer", 2)[0], build_cv(PROFILE, "developer", 1)[0])
    rc = cvcheck.recruiter(_rc_version(doc, one_pages=2), PROFILE)
    runs = next(i for i in rc["items"] if "1-page CV runs to 2 pages" in i["text"])
    assert runs["fix"] == ("Fit it to one page", "/cv/7/edit?pages=1")
    nums = next(i for i in rc["items"] if "lines show a number" in i["text"])
    assert not nums["ok"] and nums["fix"] == ("Add your numbers", "/profile/numbers") and rc["numbers"][0] == 0
    assert rc["passed"] < rc["total"]
    exp = next(s for s in doc["sections"] if s["key"] == "experience")
    exp["items"][0]["bullets"][0]["text"] = "Responsible for " + " ".join(["reports"] * 30) + "."
    rc = cvcheck.recruiter(_rc_version(doc), PROFILE)
    bad = [i["text"] for i in rc["items"] if not i["ok"]]
    assert any("past 28 words" in t for t in bad) and any("responsible for" in t.lower() for t in bad)
    assert cvcheck.recruiter(SimpleNamespace(doc_json=None), PROFILE) is None


def test_recruiter_line_in_telegram():
    rc = {"items": [{"ok": False, "text": "The 1-page CV runs to 2 pages: job sites show recruiters only the first."},
                    {"ok": False, "text": "0 of 6 lines show a number (people, records, time saved)."}],
          "passed": 3, "total": 5, "numbers": (0, 6), "ask": 6}
    t = tgui.recruiter_line(rc)
    assert "3 of 5 ✓" in t and "runs to 2 pages" in t and "Say <b>numbers</b>" in t
    assert tgui.recruiter_line(None) == ""


def test_job_sites_get_the_one_page_cv_in_telegram(monkeypatch, tmp_path):
    for n in (1, 2):
        (tmp_path / f"cv-{n}.pdf").write_bytes(b"%PDF-" + str(n).encode())
    monkeypatch.setattr(packages, "output_path", lambda rel: tmp_path / rel)
    monkeypatch.setattr(tgui, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(tgui, "_profile", lambda: PROFILE)
    v = SimpleNamespace(files_json=json.dumps({"cv_1page_pdf": "cv-1.pdf", "cv_2page_pdf": "cv-2.pdf"}), status="Approved")
    job = SimpleNamespace(id=5, title="Odoo Developer", company="Acme", cv_versions=[v])
    monkeypatch.setattr("app.approve.method_for", lambda job, chosen="": "site")
    doc = tgui.cv_message(job)["document"]
    assert doc["data"] == b"%PDF-1" and doc["name"] == f"{PROFILE['name']} - Odoo Developer.pdf"  # named for you and the job
    monkeypatch.setattr("app.approve.method_for", lambda job, chosen="": "form")
    assert tgui.cv_message(job)["document"]["data"] == b"%PDF-2"  # company forms and email: the full CV


def test_numbers_page(profile, monkeypatch):
    monkeypatch.setattr(main, "load_profile", lambda: copy.deepcopy(profile["p"]))
    c = TestClient(main.app, client=("127.0.0.1", 50000))
    r = c.get("/profile/numbers")
    assert r.status_code == 200 and "Built QWeb PDF reports" in r.text and "0 of 6 lines have a number" in r.text
    r = c.post("/profile/numbers", data={"job": 0, "h": 0, "fact": "12 reports", "action": "save"}, follow_redirects=False)
    assert r.status_code == 303 and "Saved" in r.headers["location"] and line(profile)["metric"] == "12 reports"
    r = c.post("/profile/numbers", data={"job": 0, "h": 1, "fact": "many", "action": "save"}, follow_redirects=False)
    assert "error=" in r.headers["location"] and "metric" not in line(profile, 0, 1)
    r = c.post("/profile/numbers", data={"job": 0, "h": 1, "action": "skip"}, follow_redirects=False)
    assert line(profile, 0, 1)["metric"] == ""
