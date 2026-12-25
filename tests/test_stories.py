"""Interview stories (app/stories.py): a true story for each usual question, practice one question at a time in Telegram
with plain feedback, and the debrief after an interview that feeds the next practice."""
import copy
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import automations, chat, main, stories, tgui
from app.db import Base, Job
from tests.test_resume import PROFILE

GOOD = ("At Browseinfo our retail client's month-end close took five days because invoices were matched by hand. My task "
        "was to automate the matching. I wrote an Odoo module that matched bank lines to invoices and tested it with the "
        "accountants for two weeks. As a result the close now takes two days and the team stopped working weekends.")


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(stories, "STORE", tmp_path / "stories.json")
    monkeypatch.setattr(tgui, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(chat, "MEMORY", tmp_path / "memory.json")
    monkeypatch.setattr(automations, "SENT", tmp_path / "sent.json")
    monkeypatch.setattr("app.profile.load_profile", lambda: copy.deepcopy(PROFILE))
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)  # one database for the page's thread too
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e, expire_on_commit=False)()
    monkeypatch.setattr("app.db.SessionLocal", lambda: s)  # Telegram's handler opens its own session
    return s


def _interview(db, when: str, status="Interview Scheduled", company="Acme"):
    j = Job(title="Odoo Developer", company=company, location="Chennai, India", status=status, interview_dates=when,
            description="Odoo developer: Python, PostgreSQL, accounting modules.")
    db.add(j)
    db.commit()
    return j


def test_each_question_gets_a_different_line_of_yours():
    fit = stories.suggestions(PROFILE)
    assert fit and len({e["id"] for e in fit.values()}) == len(fit)
    assert all(k in stories.ASKED for k in fit) and "mistake" not in fit  # a mistake is never guessed from a CV line


def test_feedback_says_what_to_tighten_without_ai():
    good = stories.tips(GOOD, {"note": "five days two days"})
    assert good[0].startswith("Good shape")
    short = stories.tips("We built it.", PROFILE)
    assert any("Short" in t for t in short) and any("result" in t for t in short)
    assert any("Say what you did" in t for t in stories.tips("We did this and we did that and we shipped it. " * 5, PROFILE))
    assert any("“45%” isn't in your profile" in t for t in stories.tips(GOOD + " Sales went up 45%.", PROFILE))


def test_practice_in_telegram_one_question_at_a_time(db, monkeypatch):
    sent = []
    monkeypatch.setattr(tgui, "send", lambda msgs, chat="": sent.extend(msgs))
    tgui.handle({"message": {"text": "practice"}})
    assert "Question 1 of" in sent[-1]["text"] and sent[-1]["buttons"]
    first = chat._state()["_practice"]["items"][0]["key"]
    tgui.handle({"message": {"text": GOOD}})
    assert "Feedback" in sent[-1]["text"] and ("💾 Save as my story", "pr:save") in sent[-1]["buttons"][0]
    out = tgui.on_tap(db, "pr:save")
    assert stories.load()["stories"][first]["text"] == GOOD and "Question 2 of" in out[-1]["text"]
    assert "💡" in tgui.on_tap(db, "pr:hint")[0]["text"]
    tgui.handle({"message": {"text": "stop"}})
    assert chat._state().get("_practice") is None and "stopped" in sent[-1]["text"]
    assert stories.load()["practised"]


def test_your_next_interview_and_questions_really_asked_come_first(db):
    _interview(db, (date.today() + timedelta(days=3)).isoformat())
    stories.keep_story("proud", "A story.")
    q = stories.queue(db, PROFILE)
    assert q[0]["question"].startswith("Tell me about yourself") and "Acme" in q[0]["why"]
    stories.save_debrief(db, _interview(db, "2026-01-05", company="Beta").id,
                         {"asked": "Why did you leave your last job?\nok"})
    q = [x["question"] for x in stories.queue(db, PROFILE)]
    assert "Why did you leave your last job?" in q and "ok" not in q
    usual = [x for x in q if x in stories.ASKED.values()]
    assert usual[-1] == stories.ASKED["proud"]  # questions with a story already go last


def test_after_the_interview_a_debrief_is_asked_once(db, monkeypatch):
    sent = []
    monkeypatch.setattr(tgui, "send", lambda msgs, chat="": sent.extend(msgs))
    job = _interview(db, (datetime.now() - timedelta(hours=3)).strftime("%Y-%m-%d %H:%M"))
    _interview(db, (date.today() + timedelta(days=2)).isoformat(), company="Later Co")
    prompts = automations.debriefs(db)
    assert len(prompts) == 1 and "Acme" in prompts[0]["text"] and automations.debriefs(db) == []
    out = tgui.on_tap(db, f"dq:{job.id}")
    assert "1 of 4" in out[0]["text"]
    for answer in ("Tell me about a module you built\nHow do you test?", "The demo", "Shorter intro", "skip"):
        tgui.handle({"message": {"text": answer}})
    assert "Interview stories" in sent[-1]["text"] and ("🎤 Practise them now", "pr:start") in sent[-1]["buttons"][0]
    d = stories.load()["debriefs"][str(job.id)]
    assert d["well"] == "The demo" and d["next"] == "" and db.get(Job, job.id).status == "Interview Completed"
    assert stories.debrief_due(db) == []


def test_not_this_one_stops_the_question(db):
    job = _interview(db, "", status="Interview Completed")
    assert stories.debrief_due(db) == [job]
    tgui.on_tap(db, f"dx:{job.id}")
    assert stories.debrief_due(db) == [] and stories.asked_questions() == []


def test_the_stories_page(db, monkeypatch):
    monkeypatch.setattr(main, "load_profile", lambda: copy.deepcopy(PROFILE))
    job = _interview(db, "", status="Interview Completed")
    main.app.dependency_overrides[main.get_db] = lambda: db
    try:
        c = TestClient(main.app, client=("127.0.0.1", 50000))
        page = c.get("/stories").text
        assert "Tell me about a difficult problem you solved." in page and "After your interview" in page
        c.post("/stories", data={"key": "problem", "text": GOOD})
        assert stories.load()["stories"]["problem"]["text"] == GOOD
        c.post(f"/stories/debrief/{job.id}", data={"asked": "Walk me through a migration.", "well": "", "better": "", "next": ""})
        page = c.get("/stories").text
        assert "Walk me through a migration." in page and "asked at Acme" in page and "After your interview" not in page
    finally:
        main.app.dependency_overrides.clear()


def test_today_asks_for_the_interview_time_and_points_to_prep(db, monkeypatch):
    monkeypatch.setattr(main, "load_profile", lambda: copy.deepcopy(PROFILE))
    _interview(db, "", company="No Time Co")
    _interview(db, (date.today() + timedelta(days=1)).isoformat() + " 10:00", company="Soon Co")
    main.app.dependency_overrides[main.get_db] = lambda: db
    try:
        page = TestClient(main.app, client=("127.0.0.1", 50000)).get("/").text
        assert "When is the interview at No Time Co?" in page and "Prepare: interview at Soon Co" in page
    finally:
        main.app.dependency_overrides.clear()
