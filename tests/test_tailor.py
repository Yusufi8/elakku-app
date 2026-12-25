"""Tailoring a CV to its job: the job's title as the headline, the AI's wording checked, only ticked changes applied."""
import copy
import json
from types import SimpleNamespace

import pytest

from app import ai, cvdoc, tailor
from app.resume import build_cv
from tests.test_resume import PROFILE

JD = ("Odoo Functional Consultant. Gather requirements, configure Odoo Sales and Inventory, run UAT and train users. "
      "Experience with PostgreSQL and REST API integrations. Knowledge of Kubernetes is a plus.")
PROFILE_T = {**copy.deepcopy(PROFILE), "preferences": {**PROFILE.get("preferences", {}),
             "target_roles": ["Odoo Developer", "Odoo Functional Consultant"]}}


@pytest.fixture
def doc():
    return cvdoc.from_content(build_cv(PROFILE_T, "developer", 2)[0], build_cv(PROFILE_T, "developer", 1)[0])


def job(title="Odoo Functional Consultant (M/F)"):
    return SimpleNamespace(title=title, company="Acme", description=JD)


@pytest.mark.parametrize("title, headline", [
    ("Odoo Functional Consultant (M/F)", "Odoo Functional Consultant"),
    ("Senior Odoo Developer - Chennai", "Odoo Developer"),       # seniority is never claimed
    ("Sr. Odoo Functional Consultant", "Odoo Functional Consultant"),
    ("Sales Manager", ""),                                        # not a role you've chosen
    ("Odoo Team Lead", ""),
])
def test_the_headline_uses_the_jobs_title_only_for_roles_you_chose(title, headline):
    assert tailor.headline_for(title, PROFILE_T) == headline


def test_the_match_splits_skills_into_on_the_cv_addable_and_not_yours(doc):
    m = tailor.match(doc, JD, PROFILE_T)
    assert "postgresql" in m["on_cv"] and "uat" in m["missing"] and m["total"] >= 3  # this test profile has no UAT


def test_ai_wording_is_checked_and_only_real_fields_are_kept(doc, monkeypatch):
    fields = ai.editable_fields(doc)
    summary = next(k for k in fields if k.endswith(".text") and ".j." not in k)
    bullet = next(k for k in fields if ".b." in k)
    sent = {}

    def fake_chat(system, user, model, **kw):
        sent["user"] = user
        return {"changes": [
            {"id": summary, "text": "In short: " + fields[summary], "why": "puts the matching skills first"},
            {"id": bullet, "text": fields[bullet] + " Led a team of 12.", "why": "leadership"},
            {"id": "header.headline", "text": "Head of ERP"},          # the headline is never the AI's to change
            {"id": "not.a.field", "text": "x"}], "note": "2 changes"}
    monkeypatch.setattr(tailor, "ai_status", lambda: {"available": True, "model": "groq:x", "message": ""})
    monkeypatch.setattr(tailor, "chat_json", fake_chat)
    r = tailor.suggest(doc, job(), PROFILE_T)
    assert r["headline"]["new"] == "Odoo Functional Consultant"
    assert [c["id"] for c in r["changes"]] == [summary, bullet]
    assert not r["changes"][0]["warnings"]
    assert any("12" in w for w in r["changes"][1]["warnings"])  # the invented team size is flagged
    assert "Kubernetes" in sent["user"] and "header.headline" not in sent["user"]  # job as data; headline not sent


def test_without_ai_the_headline_and_match_still_work(doc, monkeypatch):
    monkeypatch.setattr(tailor, "ai_status", lambda: {"available": False, "model": "", "message": "No AI key."})
    r = tailor.suggest(doc, job(), PROFILE_T)
    assert not r["ok"] and "No AI key." in r["message"] and r["headline"] and r["match"]["total"]


def test_only_the_chosen_fields_change(doc):
    fields = ai.editable_fields(doc)
    bullet = next(k for k in fields if ".b." in k)
    out = tailor.set_fields(doc, {"header.headline": "Odoo Functional Consultant", bullet: "Configured Odoo Sales."})
    assert out["header"]["headline"] == "Odoo Functional Consultant"
    assert ai.editable_fields(out)[bullet] == "Configured Odoo Sales."
    changed = {k for k, v in ai.editable_fields(out).items() if ai.editable_fields(doc)[k] != v}
    assert changed == {"header.headline", bullet}
    assert json.dumps(out["sections"][0].get("visible")) == json.dumps(doc["sections"][0].get("visible"))


def test_a_title_you_dont_hold_is_flagged_and_tiny_changes_are_dropped(doc, monkeypatch):
    fields = ai.editable_fields(doc)
    summary = next(k for k in fields if k.endswith(".text") and ".j." not in k)
    bullet = next(k for k in fields if ".b." in k)
    old_bullet = fields[bullet]
    monkeypatch.setattr(tailor, "ai_status", lambda: {"available": True, "model": "groq:x", "message": ""})
    monkeypatch.setattr(tailor, "chat_json", lambda *a, **k: {"changes": [
        {"id": summary, "text": "Odoo Functional Consultant who " + fields[summary][0].lower() + fields[summary][1:]},
        {"id": bullet, "text": old_bullet[:-1] + "s" + old_bullet[-1]}]})  # one letter: not worth a version
    r = tailor.suggest(doc, job(), PROFILE_T)
    assert [c["id"] for c in r["changes"]] == [summary]
    assert any("odoo functional consultant" in w for w in r["changes"][0]["warnings"])


def test_a_past_job_put_in_the_present_tense_is_flagged(doc, monkeypatch):
    exp = next(s for s in doc["sections"] if s["key"] == "experience")
    si = doc["sections"].index(exp)
    ji = next(i for i, j in enumerate(exp["items"]) if "present" not in j["dates"].lower())
    bi = next(i for i, b in enumerate(exp["items"][ji]["bullets"]) if b["text"].split()[0].endswith("ed"))
    fid = f"s.{si}.j.{ji}.b.{bi}.text"
    old = exp["items"][ji]["bullets"][bi]["text"]
    new = old.split()[0][:-2] + " and test " + " ".join(old.split()[1:])  # "Developed X" -> "Develop and test X"
    monkeypatch.setattr(tailor, "ai_status", lambda: {"available": True, "model": "groq:x", "message": ""})
    monkeypatch.setattr(tailor, "chat_json", lambda *a, **k: {"changes": [{"id": fid, "text": new}]})
    r = tailor.suggest(doc, job(), PROFILE_T)
    assert any("present tense" in w for w in r["changes"][0]["warnings"])


def test_the_ai_never_swaps_your_title_for_the_jobs(doc, monkeypatch):
    """Seen with a small local model: the summary's "<your title> with ..." became "<the job's title> with ...".
    Both dropping your own title and calling you by the job's title are flagged, so the change is never applied."""
    fields = ai.editable_fields(doc)
    own = PROFILE_T["current_designation"]
    summary = next(k for k in fields if k.endswith(".text") and ".j." not in k and own.lower() in fields[k].lower())
    swapped = fields[summary].replace(own, "Odoo / Python Developer")
    monkeypatch.setattr(tailor, "ai_status", lambda: {"available": True, "model": "qwen2.5:3b", "message": ""})
    monkeypatch.setattr(tailor, "chat_json", lambda *a, **k: {"changes": [{"id": summary, "text": swapped, "why": "the job"}]})
    r = tailor.suggest(doc, job("Odoo / Python Developer"), PROFILE_T)
    warnings = r["changes"][0]["warnings"]
    assert any("drops your own title" in w for w in warnings)
    assert any("uses the job's title" in w for w in warnings)


def test_a_rewording_must_stay_the_same_line(doc, monkeypatch):
    """Also seen with a small local model: a bullet replaced by another bullet of the same CV (so a real line is lost),
    and a change of the first word only. The first two are flagged; the last isn't offered at all."""
    fields = ai.editable_fields(doc)
    bullets = [k for k in fields if ".b." in k]
    first, second = bullets[0], bullets[1]
    tense = fields[second].split(" ", 1)
    monkeypatch.setattr(tailor, "ai_status", lambda: {"available": True, "model": "qwen2.5:3b", "message": ""})
    monkeypatch.setattr(tailor, "chat_json", lambda *a, **k: {"changes": [
        {"id": first, "text": fields[second], "why": "x"},
        {"id": second, "text": tense[0] + "s " + tense[1], "why": "tense"}]})
    r = tailor.suggest(doc, job(), PROFILE_T)
    assert [c["id"] for c in r["changes"]] == [first]
    assert any("copies another line" in w for w in r["changes"][0]["warnings"])
    assert any("different content" in w for w in r["changes"][0]["warnings"])


def test_a_rewording_may_not_cut_the_line(doc, monkeypatch):
    """Seen with a small local model: the summary "tailored" by deleting its last sentence (the strongest one)."""
    fields = ai.editable_fields(doc)
    summary = max((k for k in fields if not k.startswith("header")), key=lambda k: len(fields[k]))
    cut = fields[summary][: int(len(fields[summary]) * 0.6)].rsplit(" ", 1)[0]
    monkeypatch.setattr(tailor, "ai_status", lambda: {"available": True, "model": "qwen2.5:3b", "message": ""})
    monkeypatch.setattr(tailor, "chat_json", lambda *a, **k: {"changes": [{"id": summary, "text": cut, "why": "shorter"}]})
    r = tailor.suggest(doc, job(), PROFILE_T)
    assert any("cuts a large part" in w for w in r["changes"][0]["warnings"])
