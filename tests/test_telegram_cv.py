"""Setting up from Telegram: send your CV as a file (any time, or when /setup asks), check what was read, tap Use it,
then the web's first-run questions one at a time, saved by the same function as the web page (app/firstrun.py)."""
import asyncio
import copy

import pytest

from tests import test_hosted  # noqa: F401  (the online version's settings, for the gateway test)

from app import chat, cvimport, firstrun, main, telegram, tgui  # noqa: E402

NEW = {"name": "Your Name", "contact": {"location": "Chennai, Tamil Nadu, India"}, "preferences": {}}
READ = {"name": "Asha Kumar", "current_designation": "Odoo Developer", "contact": {"location": "Chennai, Tamil Nadu, India"},
        "employment": [{"company": "Browseinfo", "title": "Odoo Developer", "start": "2023-03", "end": None, "highlights": []},
                       {"company": "Acme", "title": "Python Developer", "start": "2021-06", "end": "2023-02", "highlights": []}],
        "skills": {"technical": ["Python", "Odoo", "PostgreSQL"], "functional": ["Accounting"], "tools": [], "partial": []},
        "preferences": {}}
PDF = {"file_id": "F1", "file_name": "Asha CV.pdf", "mime_type": "application/pdf", "file_size": 120_000}


@pytest.fixture
def bot(monkeypatch, tmp_path):
    """The chat as a list of messages, the profile as a dict, and Telegram's file download faked."""
    state = {"profile": copy.deepcopy(NEW), "sent": [], "downloads": [], "searches": []}
    monkeypatch.setattr(tgui, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(chat, "MEMORY", tmp_path / "memory.json")
    monkeypatch.setattr(cvimport, "DRAFT_PATH", tmp_path / "draft.json")
    monkeypatch.setattr("app.profile.load_profile", lambda: copy.deepcopy(state["profile"]))
    monkeypatch.setattr(main, "load_profile", lambda: copy.deepcopy(state["profile"]))
    monkeypatch.setattr(main, "_save_and_rescore", lambda profile, db: state.update(profile=copy.deepcopy(profile)))
    monkeypatch.setattr(main, "start_background", lambda trigger="manual": state["searches"].append(trigger) or True)
    monkeypatch.setattr("app.discovery.start_background", lambda trigger="manual": state["searches"].append(trigger) or True)
    monkeypatch.setattr("app.settings.save", lambda **k: state.update(goal=k))
    monkeypatch.setattr(tgui, "send", lambda messages, chat="": state["sent"].extend(messages))
    monkeypatch.setattr(telegram, "call", lambda *a, **k: True)  # answering a tap
    monkeypatch.setattr(telegram, "download", lambda file_id, limit: state["downloads"].append(file_id) or b"%PDF-1.4 cv")
    monkeypatch.setattr(cvimport, "extract_text", lambda path: "Asha Kumar, Odoo Developer. " * 10)
    monkeypatch.setattr(cvimport, "build_draft", lambda current, text: ({**copy.deepcopy(current), **copy.deepcopy(READ)},
                                                                         ["Check the dates of your first job."]))
    return state


def say(bot, text="", document=None) -> list[dict]:
    bot["sent"].clear()
    msg = {"chat": {"id": 5}, "message_id": 1, **({"text": text} if text else {}), **({"document": document} if document else {})}
    tgui.handle({"message": msg})
    return list(bot["sent"])


def tap(bot, code: str) -> list[dict]:
    bot["sent"].clear()
    tgui.handle({"callback_query": {"id": "q", "data": code, "message": {"chat": {"id": 5}, "message_id": 2}}})
    return list(bot["sent"])


def test_a_cv_sent_any_time_becomes_a_draft_and_use_it_saves_it(bot):
    out = say(bot, document=PDF)
    assert bot["downloads"] == ["F1"] and "Reading your CV" in out[0]["text"]
    read = out[1]
    for bit in ("Asha Kumar", "Odoo Developer", "2 jobs", "4 skills", "years of experience", "Check the dates"):
        assert bit in read["text"]
    assert read["buttons"][0] == [("✅ Use it", "dr:use")]
    assert read["buttons"][1][0][0] == "✏️ Check on the web" and read["buttons"][1][0][1].endswith("/profile")
    assert cvimport.load_draft()["profile"]["name"] == "Asha Kumar"  # a draft, as from the web's upload
    assert bot["profile"]["name"] == "Your Name"  # nothing saved before Use it
    assert "2 of 8" in out[2]["text"] and "job titles" in out[2]["text"]  # a new profile: on to the questions
    out = tap(bot, "dr:use")
    assert "Saved" in out[0]["text"] and bot["profile"]["name"] == "Asha Kumar"
    assert bot["profile"]["employment"] == READ["employment"] and cvimport.load_draft() is None
    assert "No CV is waiting" in tap(bot, "dr:use")[0]["text"]


def test_a_cv_after_setup_doesnt_start_the_questions_again(bot):
    bot["profile"] = {**copy.deepcopy(READ), "preferences": {"target_roles": ["Odoo Developer"]}}
    out = say(bot, document={**PDF, "file_name": "cv.docx", "mime_type": ""})
    assert "Read from your CV" in out[1]["text"] and "/setup" in out[2]["text"]
    assert chat._state().get("_setup") is None


def test_setup_asks_for_the_cv_then_the_web_questions_and_saves_them_together(bot, monkeypatch):
    calls = []
    real = firstrun.save
    monkeypatch.setattr(firstrun, "save", lambda db, **a: calls.append(a) or real(db, **a))
    out = say(bot, "/setup")
    assert "1 of 8" in out[1]["text"] and "CV" in out[1]["text"]
    assert "as a file" in say(bot, "here it is")[0]["text"]  # typed, not a file: asked again
    out = say(bot, document=PDF)
    assert "Read from your CV" in out[1]["text"] and "2 of 8" in out[2]["text"]
    tap(bot, "dr:use")
    assert "Now: <b>Odoo Developer, Python Developer</b>" in chat._setup_question(1)["text"]  # from the CV
    say(bot, "Odoo Functional Consultant, ERP Consultant")
    say(bot, "Chennai, Remote")
    out = say(bot, "India, UAE")
    assert "How do you want to work" in out[1]["text"] and ("Remote only", "su:remote") in [b for row in out[1]["buttons"] for b in row]
    out = tap(bot, "su:remote")
    assert "pay a year" in out[1]["text"] and "INR" in out[1]["text"]
    assert "couldn't read" in say(bot, "lots of money")[0]["text"]
    say(bot, "6 to 9")
    say(bot, "30 days")
    assert calls == [] and bot["profile"]["preferences"] == {}  # nothing saved until the end
    out = say(bot, "12")
    assert "All set" in out[0]["text"] and "first jobs" in out[0]["text"] and bot["searches"] == ["first"]
    assert len(calls) == 1 and "skip" not in calls[0]  # the companies you skip stay as they were
    p = bot["profile"]
    assert p["preferences"]["target_roles"] == ["Odoo Functional Consultant", "ERP Consultant"]
    assert p["locations"]["preferred"] == ["Chennai", "Remote"] and p["locations"]["remote_preference"] == "Remote only"
    assert p["application_facts"]["authorized_to_work_in"] == ["India", "UAE"]
    assert p["application_facts"]["notice_period"] == "30 days"
    assert (p["preferences"]["salary_currency"], p["preferences"]["salary_min_annual"], p["preferences"]["salary_target_annual"]) \
        == ("INR", 600_000, 900_000)
    assert bot["goal"] == {"weekly_applications": 12} and chat._state().get("_setup") is None


def test_answers_wait_with_a_cv_not_yet_used(bot):
    say(bot, "/setup")
    say(bot, document=PDF)
    for answer in ("Odoo Developer", "skip", "skip", "skip", "AED 120k to 150k", "skip", "skip"):
        out = say(bot, answer)
    assert "Use it" in out[0]["text"] and bot["profile"]["name"] == "Your Name" and bot["searches"] == []
    draft = cvimport.load_draft()["profile"]
    assert draft["preferences"]["target_roles"] == ["Odoo Developer"] and draft["preferences"]["salary_currency"] == "AED"
    out = tap(bot, "dr:use")
    assert bot["profile"]["preferences"]["salary_min_annual"] == 120_000 and bot["searches"] == ["first"]
    assert "first jobs" in out[1]["text"]


def test_files_that_arent_a_cv_or_are_too_big_are_refused_politely(bot, monkeypatch):
    assert "PDF or DOCX" in say(bot, document={**PDF, "file_name": "photo.jpg", "mime_type": "image/jpeg"})[0]["text"]
    assert "over 10 MB" in say(bot, document={**PDF, "file_size": 11_000_000})[0]["text"]
    assert bot["downloads"] == []  # neither was fetched
    monkeypatch.setattr(telegram, "download", lambda file_id, limit: b"x" * (limit + 1))  # Telegram said less than it sent
    assert "over 10 MB" in say(bot, document={**PDF, "file_size": 0})[-1]["text"]
    monkeypatch.setattr(telegram, "download", lambda file_id, limit: b"%PDF")
    monkeypatch.setattr(cvimport, "extract_text", lambda path: "")
    assert "scanned image" in say(bot, document=PDF)[-1]["text"] and cvimport.load_draft() is None


def test_the_file_is_fetched_from_where_getfile_says(monkeypatch):
    asked, got = [], []

    class Stream:
        status_code = 200

        def __init__(self, method, url, timeout):
            got.append(url)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def iter_bytes(self):
            yield from (b"a" * 6, b"b" * 6, b"c" * 6)
    monkeypatch.setattr(telegram, "token", lambda: "T0K")
    monkeypatch.setattr(telegram, "call", lambda method, tok=None, **p: asked.append((method, p)) or {"file_path": "documents/f.pdf"})
    monkeypatch.setattr(telegram.httpx, "stream", Stream)
    assert telegram.download("F1", 100) == b"a" * 6 + b"b" * 6 + b"c" * 6
    assert asked == [("getFile", {"file_id": "F1"})] and got == ["https://api.telegram.org/file/botT0K/documents/f.pdf"]
    assert len(telegram.download("F1", 8)) == 12  # stops reading once over the limit


def test_online_a_file_from_a_linked_chat_goes_to_that_persons_workspace(monkeypatch):
    from app.hosted import gateway, store
    posted = []

    class Workspace:
        async def post(self, path, json):
            posted.append((path, json))

    async def client(uid):
        return Workspace()
    monkeypatch.setattr(store, "by_telegram_chat", lambda chat: {"id": 7} if chat == "5" else None)
    monkeypatch.setattr(gateway.workspaces, "client", client)
    update = {"update_id": 1, "message": {"chat": {"id": 5}, "document": PDF}}
    asyncio.run(gateway.telegram_reply(update))
    assert posted == [("/telegram/update", {"update": update, "chat": "5"})]
