"""Talking to Elakku in plain words (app/chat.py), setting up by chatting, and the quiet automations."""
from datetime import date, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import automations, chat, tgui
from app.db import Base, CVVersion, Job


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(tgui, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(chat, "MEMORY", tmp_path / "memory.json")
    monkeypatch.setattr(automations, "SENT", tmp_path / "sent.json")
    monkeypatch.setattr("app.profile.load_profile", lambda: {"name": "Asha", "contact": {"location": "Chennai, Tamil Nadu, India"},
                                                            "preferences": {"target_roles": ["Odoo Developer"]}})
    e = create_engine("sqlite://")
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e, expire_on_commit=False)()
    for title, company, loc, score in (("Odoo Developer", "Acme", "Chennai, India", 80), ("Odoo Consultant", "Beta", "Bonn, Germany", 70),
                                       ("Python Developer", "Gamma", "Remote (India)", 60), ("Odoo Lead", "Delta", "Ahmedabad, Gujarat", 75)):
        s.add(Job(title=title, company=company, location=loc, score=score, status="Discovered", description=f"{title} at {company}"))
    s.commit()
    return s


def test_find_by_place_and_pick_by_number(db):
    out = chat.reply(db, "find odoo jobs in Chennai")
    assert "1 job in Chennai" in out[0]["text"] and "Acme" in out[0]["text"]
    out = chat.reply(db, "jobs in Germany")
    assert "Beta" in out[0]["text"] and "Acme" not in out[0]["text"]
    assert "Gamma" in chat.reply(db, "remote jobs")[0]["text"]
    out = chat.reply(db, "any jobs in Gujarat")
    assert "Delta" in out[0]["text"]
    chat.reply(db, "find jobs")  # all four, best first: Acme, Delta, Beta, Gamma
    card = chat.reply(db, "show the second one")[0]
    assert "Odoo Lead" in card["text"] and "Step 1 of 3" in card["text"]
    assert chat._state()["_current"] == db.query(Job).filter(Job.company == "Delta").one().id
    assert chat.reply(db, "show 9")[0]["text"].startswith("Which job?")


def test_apply_to_it_makes_the_cv_first(db, monkeypatch):
    made = []
    monkeypatch.setattr(tgui, "on_tap", lambda db_, code: made.append(code) or [{"text": "made"}])
    chat.reply(db, "find jobs in Chennai")
    chat.reply(db, "show 1")
    chat.reply(db, "apply to it")
    assert made == [f"cv:{db.query(Job).filter(Job.company == 'Acme').one().id}"]


def test_memory_hide_and_pause(db):
    assert "Noted" in chat.reply(db, "remember I won't relocate")[0]["text"]
    assert "I won't relocate" in chat.profile_text()[0]["text"]
    chat.reply(db, "don't show Beta")
    assert "Beta" not in chat.reply(db, "find jobs")[0]["text"]
    chat.reply(db, "show Beta again")
    assert "Beta" in chat.reply(db, "find jobs")[0]["text"]
    assert chat.reply(db, "forget relocate")[0]["text"] == "🗑 Forgotten."
    chat.reply(db, "pause for a week")
    assert chat.paused() and not chat.paused(date.today() + timedelta(days=8))
    chat.reply(db, "resume")
    assert not chat.paused()
    assert chat.reply(db, "hello there") is None  # not one of these: the bot's other answers take it


def test_setup_by_chatting(db, monkeypatch, tmp_path):
    from app import cvimport, main
    saved, goal = {}, {}
    monkeypatch.setattr(cvimport, "DRAFT_PATH", tmp_path / "draft.json")
    monkeypatch.setattr(main, "load_profile", lambda: {"name": "Asha", "contact": {"location": "Chennai, Tamil Nadu, India"},
                                                       "preferences": {"target_roles": ["Odoo Developer"]}})
    monkeypatch.setattr(main, "_save_and_rescore", lambda p, db: saved.update(p))
    monkeypatch.setattr(main, "start_background", lambda trigger: True)
    monkeypatch.setattr("app.settings.save", lambda **k: goal.update(k))
    assert "1 of 8" in chat.setup_start()[1]["text"]
    chat.setup_answer("skip")  # no CV this time
    chat.setup_answer("Odoo Functional Consultant")
    chat.setup_answer("Chennai, remote India, Dubai")
    for _ in range(4):  # visa, how, pay, notice
        chat.setup_answer("skip")
    assert saved == {}  # saved together at the end
    assert "A number" in chat.setup_answer("lots")[0]["text"]
    assert "All set" in chat.setup_answer("12", db)[0]["text"] and goal == {"weekly_applications": 12}
    assert saved["preferences"]["target_roles"] == ["Odoo Functional Consultant"]
    assert saved["locations"]["preferred"] == ["Chennai", "remote India", "Dubai"]
    assert chat._state().get("_setup") is None


def test_automations_say_each_thing_once(db):
    today = date(2026, 12, 14)  # a Monday
    j = db.query(Job).filter(Job.company == "Acme").one()
    j.status, j.applied_date, j.follow_up_date, j.apply_channel = "Applied", today - timedelta(days=7), today, "company_website"
    db.commit()
    out = automations.run(db, today, send=False)
    texts = "\n".join(m["text"] for m in out)
    assert "1 follow-up due today" in texts and "Monday summary" in texts
    assert automations.run(db, today, send=False) == []  # already said today
    chat.reply(db, "pause for a week")
    assert automations.run(db, today + timedelta(days=1), send=False) == []  # paused: quiet
    done = automations.on_tap(db, "fd", str(j.id))
    assert "Next reminder" in done[0]["text"] and j.follow_ups == 1
