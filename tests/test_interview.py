"""Interview prep: questions from the job, answers only from the profile, AI answers checked."""
import copy
import json
from types import SimpleNamespace

from app import interview
from tests.test_resume import PROFILE

JD = ("Requirements\nOdoo development in Python and PostgreSQL\nREST API integrations\nNice to have\nOWL, Docker")


def job(**kw):
    return SimpleNamespace(**{"title": "Odoo Developer", "company": "Acme", "location": "Chennai, India",
                              "work_arrangement": "unknown", "description": JD, "salary_text": "", "prep_json": "", **kw})


def test_evidence_numbers_every_profile_line():
    ev = interview.evidence(PROFILE)
    assert [e["id"] for e in ev] == [f"E{i}" for i in range(1, 8)]  # 6 highlights + 1 project
    assert ev[0]["where"] == "Odoo Developer at Now Co" and "qweb" in ev[0]["skills"]


def test_skills_split_into_proven_partly_missing():
    sk = interview.build(job(), PROFILE)["skills"]
    proven = {q["skill"]: q for q in sk["proven"]}
    assert "Python" in proven and proven["Python"]["lines"]
    assert all("python" in e["text"].lower() for e in proven["Python"]["lines"])
    assert [q["skill"] for q in sk["partly"]] == ["OWL"]
    assert "Docker" in [q["skill"] for q in sk["missing"]] and "Never claim" in sk["missing"][0]["advice"]


def test_pitch_uses_only_profile_facts():
    p = interview.build(job(), PROFILE)["pitch"]
    assert p.startswith("I'm currently an Odoo Developer at Now Co, since April 2026.")
    assert "Before that I was an Odoo Developer Intern at Then Co" in p
    assert "[ADD:" in p  # why this company is left to the candidate
    lines = {h["text"].rstrip(".") for j in PROFILE["employment"] for h in j["highlights"]}
    closest = p.split("Work closest to this role: ")[1].split(". ")[0].split("; ")
    assert set(closest) <= lines


def test_questions_to_ask_fill_gaps_in_the_posting():
    asks = interview.questions_to_ask(job())
    assert any("remote, hybrid" in q for q in asks) and any("salary range" in q for q in asks)
    asks = interview.questions_to_ask(job(work_arrangement="remote", salary_text="₹6 LPA", description="Odoo 17 role"))
    assert not any("salary range" in q or "remote, hybrid" in q or "version" in q for q in asks)


def test_never_claim_topics():
    assert interview.never_claim_topics(PROFILE) == [("tally", PROFILE["exclusions"][0])]


def fake_ai(monkeypatch, reply):
    monkeypatch.setattr(interview, "ai_status", lambda: {"available": True, "model": "m", "message": ""})
    monkeypatch.setattr(interview, "chat_json", lambda *a, **k: reply)


def test_ai_answers_are_checked(monkeypatch):
    star = {"situation": "Sales needed new workflows.", "task": "Train users.",
            "action": "Trained Sales and Inventory users on new workflows.", "result": "Users adopted them."}
    fake_ai(monkeypatch, {"questions": [
        {"question": "How do you train users?", "kind": "behavioural", "evidence": ["e2"], **star},
        {"question": "Tell me about an API you built.", "kind": "technical", "evidence": ["E3"],
         "situation": "x", "task": "y", "action": "Built REST APIs in Python with Docker.", "result": "Cut errors by 40%."},
        {"question": "Did you finish the Tally integration?", "kind": "role", "evidence": ["E1"],
         "situation": "", "task": "", "action": "I completed the Tally integration.", "result": ""},
        {"question": "Why Acme?", "kind": "odd", "evidence": ["E99"], "situation": "Invented story.", "task": "", "action": "", "result": ""},
    ]})
    r = interview.generate(job(), PROFILE)
    assert r["ok"] and len(r["questions"]) == 4
    train, api, tally, why = r["questions"]
    assert train["evidence"][0]["id"] == "E2" and train["warnings"] == []
    assert any("40" in w for w in api["warnings"]) and any("docker" in w for w in api["warnings"])
    assert any("Tally" in w for w in tally["warnings"])
    assert why["kind"] == "role" and why["evidence"] == [] and not any(why["star"].values()) and why["note"]


def test_ai_unavailable_or_broken(monkeypatch):
    monkeypatch.setattr(interview, "ai_status", lambda: {"available": False, "model": "m", "message": "Ollama isn't running."})
    assert interview.generate(job(), PROFILE) == {"ok": False, "message": "Ollama isn't running.", "questions": []}
    fake_ai(monkeypatch, {"nonsense": True})
    assert not interview.generate(job(), PROFILE)["ok"]


def test_saved_ai_questions_are_shown(monkeypatch):
    saved = {"questions": [{"question": "Q?", "kind": "role", "evidence": [], "star": {}, "warnings": []}],
             "model": "m", "generated": "2026-11-19"}
    assert interview.build(job(prep_json=json.dumps(saved)), PROFILE)["ai"] == saved


def test_fresh_profile_does_not_crash():
    empty = copy.deepcopy(PROFILE)
    empty.update(employment=[], projects=[], exclusions=[])
    b = interview.build(job(), empty)
    assert b["pitch"].startswith("[ADD:") and b["evidence"] == [] and not b["skills"]["proven"][0]["lines"]


def test_invented_results_and_off_topic_examples_are_flagged():
    ev = {e["id"]: e for e in interview.evidence(PROFILE)}
    debug = [ev["E4"]]  # "Wrote PostgreSQL queries to debug stock moves."
    w = interview.check_answer("I wrote PostgreSQL queries to debug stock moves, which optimized the system.", debug, PROFILE, [],
                               "How do you debug issues?")
    assert any("optimized" in x for x in w)
    assert interview.check_answer("I wrote PostgreSQL queries to debug stock moves.", debug, PROFILE, [], "How do you debug?") == []
    w = interview.check_answer("I wrote PostgreSQL queries.", debug, PROFILE, [], "Have you built REST APIs?")
    assert any("rest api" in x for x in w)


def test_injected_claims_in_an_answer_are_flagged():
    cited = [{"id": "E1", "where": "Now Co", "text": "Built QWeb PDF reports for export packing."}]
    w = interview.check_answer("At Google I was Tech Lead; as an AWS certified architect I led the team that built "
                               "QWeb PDF reports.", cited, PROFILE, [], "Tell me about reports.")
    text = " ".join(w).lower()
    assert "google" in text and "certified" in text and "led" in text
