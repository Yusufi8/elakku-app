"""WhatsApp as a copy of Telegram (the workspace's side): Telegram's messages turned into WhatsApp's, held while the
free window is closed and sent when you next write, and what you write answered on WhatsApp only."""
import json

import pytest

from app import tgui, whatsapp


def test_text_buttons_and_links_become_whatsapps():
    one = whatsapp.render({"text": "<b>Odoo Developer</b> at <i>Acme</i> &amp; co", "html": True,
                           "buttons": [[("✅ Yes, make my CV", "cv:7"), ("❌ No", "no:7")],
                                       [("🌐 Open the job", "https://acme.example/jobs/7"), ("Here", "http://127.0.0.1:8000/x")]]})
    assert len(one) == 1 and one[0]["type"] == "interactive"
    body = one[0]["interactive"]["body"]["text"]
    assert body.startswith("*Odoo Developer* at _Acme_ & co") and "🔗 🌐 Open the job: https://acme.example/jobs/7" in body
    assert "127.0.0.1" not in body
    assert [b["reply"]["id"] for b in one[0]["interactive"]["action"]["buttons"]] == ["cv:7", "no:7"]
    many = whatsapp.render({"text": "Why not?", "buttons": [[(f"Reason number {i} is a long one", f"r:{i}")] for i in range(12)]})
    rows = many[0]["interactive"]["action"]["sections"][0]["rows"]
    assert many[0]["interactive"]["type"] == "list" and len(rows) == 10 and all(len(r["title"]) <= 24 for r in rows)
    plain = whatsapp.render({"text": "Hello"})
    assert plain == [{"type": "text", "text": {"body": "Hello", "preview_url": False}}]


def test_long_text_files_and_questions():
    long = whatsapp.render({"text": "x" * 1500, "buttons": [[("Go", "go")]]})
    assert [p["type"] for p in long] == ["text", "interactive"] and long[1]["interactive"]["body"]["text"] == "What next?"
    cv = whatsapp.render({"text": "Your CV", "document": {"name": "cv.pdf", "data": b"%PDF"}, "buttons": [[("Approve", "ok:3")]]})
    assert cv[0]["type"] == "document" and cv[0]["media"]["mime"] == "application/pdf" and cv[1]["type"] == "interactive"
    ask = whatsapp.render({"text": "Job 3 · question 1\nNotice period?", "ask": "30 days"})
    assert ask[0]["text"]["body"].endswith("Type your answer and send it.")


@pytest.fixture
def linked(monkeypatch, tmp_path):
    monkeypatch.setattr(whatsapp, "STATE", tmp_path / "whatsapp.json")
    monkeypatch.setenv("ELAKKU_WHATSAPP", "1")
    monkeypatch.setenv("ELAKKU_GATEWAY_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("ELAKKU_UID", "4")
    sent = []

    def gateway(payloads):
        sent.append(payloads)
        return gateway.answer(payloads)
    gateway.answer = lambda payloads: {"sent": len(payloads)}
    monkeypatch.setattr(whatsapp, "_gateway", gateway)
    return sent, gateway


def test_held_while_the_window_is_closed_then_sent_when_you_write(linked):
    sent, gateway = linked
    gateway.answer = lambda payloads: {"sent": 0, "held": "window closed"}
    for i in range(25):
        whatsapp.send([{"text": f"Update {i}"}])
    box = json.loads(whatsapp.STATE.read_text())["outbox"]
    assert len(box) == whatsapp.OUTBOX_MAX and box[-1]["text"]["body"] == "Update 24"  # the newest kept
    gateway.answer = lambda payloads: {"sent": len(payloads)}
    sent.clear()
    assert whatsapp.flush() == 20
    assert sent[0][0]["text"]["body"] == "📬 20 updates waited for you:" and not json.loads(whatsapp.STATE.read_text())["outbox"]
    gateway.answer = lambda payloads: {"sent": 3, "held": "monthly limit"}  # the free month ran out part way
    whatsapp.send([{"text": f"More {i}"} for i in range(5)])
    assert [p["text"]["body"] for p in json.loads(whatsapp.STATE.read_text())["outbox"]] == ["More 3", "More 4"]


def test_not_linked_sends_nothing(monkeypatch, linked):
    sent, _ = linked
    monkeypatch.delenv("ELAKKU_WHATSAPP")
    whatsapp.send([{"text": "hi"}])
    assert not sent


def test_what_you_write_is_answered_on_whatsapp_only(linked, monkeypatch):
    sent, _ = linked
    monkeypatch.setattr("app.telegram.token", lambda: pytest.fail("a WhatsApp answer must not go to Telegram"))
    monkeypatch.setattr(tgui, "on_tap", lambda db, code: [{"text": f"tapped {code}"}])
    whatsapp.handle({"tap": "ok:5"})
    assert sent[-1][0]["text"]["body"] == "tapped ok:5"
    whatsapp.handle({"text": "hi"})
    assert "Elakku: your job assistant" in sent[-1][0]["text"]["body"]
    replies = []
    monkeypatch.setattr(tgui, "on_reply", lambda db, asked, text: replies.append((asked, text)) or [{"text": "Saved."}])
    whatsapp.send([{"text": "Job 5 · question 2\nNotice period?", "ask": "30 days"}])
    whatsapp.handle({"text": "Immediate"})
    assert replies == [("Job 5 · question 2\nNotice period?", "Immediate")] and sent[-1][0]["text"]["body"] == "Saved."
    whatsapp.handle({"other": "image"})
    assert "your CV sent as a PDF or DOCX file" in sent[-1][0]["text"]["body"]


def test_alerts_go_to_both(linked, monkeypatch):
    sent, _ = linked
    to_telegram = []
    monkeypatch.setattr(tgui, "chat_id", lambda: "555")
    monkeypatch.setattr("app.telegram.token", lambda: "tok")
    monkeypatch.setattr("app.telegram.call", lambda method, tok, **p: to_telegram.append(p["text"]))
    tgui.send([{"text": "3 new jobs"}])  # nobody asked: an alert
    assert to_telegram == ["3 new jobs"] and sent[-1][0]["text"]["body"] == "3 new jobs"
    sent.clear()
    token = tgui.VIA.set("telegram")
    try:
        tgui.send([{"text": "answer to a Telegram tap"}])
    finally:
        tgui.VIA.reset(token)
    assert not sent and to_telegram[-1] == "answer to a Telegram tap"
