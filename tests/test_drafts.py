"""The AI's answers to a form's open questions: from the profile only, checked, kept, shown before Submit."""
from types import SimpleNamespace

import pytest

from app import ai, autoapply, drafts
from tests.test_letters import PROFILE

JOB = SimpleNamespace(id=7, title="Odoo Consultant", company="Captivea", description="Odoo implementation partner.")


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(drafts, "STORE", tmp_path / "drafts.json")


def fake_ai(monkeypatch, answers):
    calls = []

    def ask(system, user, **k):
        calls.append(user)
        return {"answers": answers}
    monkeypatch.setattr(ai, "ask_json", ask)
    return calls


def test_open_questions_get_checked_answers_from_the_profile(monkeypatch):
    calls = fake_ai(monkeypatch, {
        "Short introduction": "I build Odoo modules in Python and support users across Sales and Inventory.",
        "Why us?": "I led 40 projects at Google.",            # invented: left for you
        "Willing to relocate?": "Maybe",                       # not one of its choices: left for you
        "Notice period": "30 days"})
    qs = [{"q": "Short introduction"}, {"q": "Why us?"}, {"q": "Willing to relocate?", "options": ["Yes", "No"]},
          {"q": "Date of birth"}, {"q": "Notice period"}]
    got = drafts.answer(PROFILE, JOB, qs)
    assert got["Short introduction"].startswith("I build Odoo modules")
    assert "Why us?" not in got and "Willing to relocate?" not in got
    assert "Date of birth" not in calls[0]  # sensitive questions never go to the AI
    assert '"phone"' not in calls[0] and PROFILE["contact"]["email"] not in calls[0]  # no contact details sent
    assert drafts.kept(7) == got  # kept, so the picture and the submit match
    fake_ai(monkeypatch, {"Short introduction": "something else"})
    assert drafts.answer(PROFILE, JOB, [{"q": "Short introduction"}])["Short introduction"] == got["Short introduction"]


def test_no_ai_means_the_questions_stay_yours(monkeypatch):
    def down(*a, **k):
        raise ai.AIError("none set up")
    monkeypatch.setattr(ai, "ask_json", down)
    assert drafts.answer(PROFILE, JOB, [{"q": "Short introduction"}]) == {}


def test_the_form_matcher_uses_saved_answers_then_the_ai(monkeypatch):
    from app import answers
    monkeypatch.setattr(answers, "match", lambda db, q, company, options: "Chennai" if q == "City" else None)
    monkeypatch.setattr("app.profile.load_profile", lambda: PROFILE)
    fake_ai(monkeypatch, {"Short introduction": "I build Odoo modules in Python."})
    got = autoapply._matcher(None, "Captivea", JOB)([{"q": "City"}, {"q": "Short introduction"}])
    assert got == {"City": "Chennai", "Short introduction": "I build Odoo modules in Python."}
    assert autoapply.drafted_for(JOB) == {"Short introduction": "I build Odoo modules in Python."}


def test_the_chain_tries_groq_first_then_your_choice_then_local(monkeypatch):
    monkeypatch.setattr(ai, "ai_settings", lambda: {"provider": "gemini", "model": "", "free_auth": {},
                                                    "free_models": {"gemini": "gemini-flash", "groq": "llama-3.3-70b"}})
    monkeypatch.setattr(ai, "free_key", lambda name: "k")
    monkeypatch.setattr(ai, "_ollama_status", lambda: {"available": True})
    assert ai.chain() == ["groq:llama-3.3-70b", "gemini:gemini-flash", ai.OLLAMA_MODEL]
    tried = []

    def chat(system, user, model, **k):
        tried.append(model)
        if model.startswith("groq"):
            raise ai.AIError("rate limited")
        return {"ok": model}
    monkeypatch.setattr(ai, "chat_json", chat)
    assert ai.ask_json("s", "u") == {"ok": "gemini:gemini-flash"} and tried == ["groq:llama-3.3-70b", "gemini:gemini-flash"]


def test_a_site_that_blocks_browsers_is_named_not_called_formless():
    page = SimpleNamespace(title=lambda: "403 Forbidden", inner_text=lambda sel: "403 Forbidden\nRequest forbidden")
    assert autoapply.blocked(page) == "403 Forbidden"
    ok = SimpleNamespace(title=lambda: "Odoo Developer | Acme", inner_text=lambda sel: "Apply now")
    assert autoapply.blocked(ok) == ""
    assert "blocks automatic browsers" in autoapply.BLOCKED.format(what="403 Forbidden")


def test_test_mode_never_submits_a_form(monkeypatch):
    started = []
    monkeypatch.setenv("ELAKKU_TEST_MODE", "1")
    monkeypatch.setattr("app.approve.start_preview", lambda job_id, yours=None, notify=False: started.append((job_id, yours)))
    monkeypatch.setattr(autoapply, "claim", lambda *a: pytest.fail("test mode must not claim a submit"))
    monkeypatch.setattr(autoapply, "run", lambda *a, **k: pytest.fail("test mode must not open the form to send"))
    drafts._keep(7, {"Short introduction": "Hi"})
    job = SimpleNamespace(id=7, apply_url="https://acme.com/jobs/apply/1", job_url="", title="x", company="Acme")
    monkeypatch.setattr("app.extension_api.fill", lambda **k: {})
    assert autoapply.submit(None, job, {"City": "Chennai"}).startswith("🧪 Test mode")
    assert started == [(7, {"Short introduction": "Hi", "City": "Chennai"})]


def test_facts_from_the_profile_are_allowed_but_new_numbers_are_not(monkeypatch):
    import copy
    profile = copy.deepcopy(PROFILE)
    profile["summary"] = "Odoo 16 developer."
    fake_ai(monkeypatch, {"Intro": "I work with Odoo 16 every day.", "Team size": "I managed 12 people."})
    got = drafts.answer(profile, JOB, [{"q": "Intro"}, {"q": "Team size"}])
    assert got == {"Intro": "I work with Odoo 16 every day."}
