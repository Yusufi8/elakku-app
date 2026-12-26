"""WhatsApp: your CV sent as a file (PDF or DOCX) is read into a profile draft, as on Telegram (the open item "receive
the CV as a file", done 26 Dec). The server fetches the file from Meta (only it has the token); your workspace reads it."""
import asyncio
import base64

import httpx
import pytest

from app import tgui, whatsapp
from app.hosted import whatsapp as wa


def test_a_document_in_metas_webhook_is_kept_with_its_id_and_name():
    payload = {"entry": [{"changes": [{"value": {"messages": [
        {"from": "+91 98765 43210", "type": "document",
         "document": {"id": "MEDIA1", "filename": "My CV.pdf", "mime_type": "application/pdf"}},
        {"from": "919876543210", "type": "sticker"}]}}]}]}
    doc, sticker = wa.incoming(payload)
    assert doc == {"from": "919876543210", "text": "", "tap": "",
                   "document": {"id": "MEDIA1", "name": "My CV.pdf", "mime": "application/pdf"}}
    assert sticker["other"] == "sticker"


def test_the_server_fetches_the_file_from_meta_with_its_token(monkeypatch):
    monkeypatch.setenv("ELAKKU_WHATSAPP_TOKEN", "t0ken")
    seen = []

    def answer(request):
        seen.append((str(request.url), request.headers.get("authorization")))
        if request.url.path.endswith("/MEDIA1"):
            return httpx.Response(200, json={"url": "https://lookaside.example/file", "file_size": 5})
        return httpx.Response(200, content=b"%PDF-")
    real = httpx.AsyncClient
    monkeypatch.setattr(wa.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    assert asyncio.run(wa.download("MEDIA1", 10)) == b"%PDF-"
    assert all(auth == "Bearer t0ken" for _, auth in seen) and seen[1][0] == "https://lookaside.example/file"
    with pytest.raises(ValueError):
        asyncio.run(wa.download("MEDIA1", 4))  # Meta says 5 bytes: over the limit, not fetched


@pytest.fixture
def chat(monkeypatch):
    sent, handled = [], []
    monkeypatch.setattr(whatsapp, "send", lambda messages: sent.extend(messages))
    monkeypatch.setattr(whatsapp, "flush", lambda: 0)
    monkeypatch.setattr(tgui, "handle", lambda update: handled.append(update))
    return sent, handled


def test_the_workspace_reads_the_cv_it_was_sent(chat):
    sent, handled = chat
    whatsapp.handle({"text": "", "tap": "", "file": {"name": "My CV.pdf", "mime": "application/pdf",
                                                    "data": base64.b64encode(b"%PDF-1.7 cv").decode()}})
    (update,) = handled
    doc = update["message"]["document"]
    assert doc["file_name"] == "My CV.pdf" and doc["data"] == b"%PDF-1.7 cv" and doc["file_size"] == 11


def test_too_big_or_not_fetched_is_said_plainly(chat):
    sent, handled = chat
    whatsapp.handle({"file": {"name": "huge.pdf", "mime": "application/pdf", "error": "too big"}})
    assert handled[0]["message"]["document"]["file_size"] > tgui.CV_MAX  # on_document's own "over 10 MB" answer
    whatsapp.handle({"file": {"name": "cv.pdf", "mime": "application/pdf", "error": "download"}})
    assert "couldn't fetch that file from WhatsApp" in sent[-1]["text"]
    whatsapp.handle({"other": "sticker"})
    assert "your CV sent as a PDF or DOCX file" in sent[-1]["text"]


def test_on_document_uses_a_file_already_fetched(monkeypatch):
    monkeypatch.setattr(tgui, "send", lambda m: None)
    monkeypatch.setattr("app.telegram.download", lambda *a: pytest.fail("not fetched from Telegram again"))
    monkeypatch.setattr("app.firstrun.import_cv", lambda data, suffix: ({"name": "A. Person", "employment": []}, []))
    monkeypatch.setattr("app.chat.after_cv", lambda: [])
    (msg,) = tgui.on_document(None, {"file_name": "cv.pdf", "mime_type": "application/pdf", "file_size": 11, "data": b"%PDF"})
    assert "Read from your CV" in msg["text"] and "A. Person" in msg["text"]


def test_the_setup_list_offers_whatsapp_when_the_server_has_it(monkeypatch):
    from app import main
    monkeypatch.setattr(main, "HOSTED", True)
    monkeypatch.setenv("ELAKKU_WHATSAPP_OFFERED", "1")
    monkeypatch.setattr(main, "telegram_linked", lambda: False)
    item = next(i for i in main.setup_checklist({}, [], False) if "approve CVs" in i["label"])
    assert item["label"].endswith("in Telegram or WhatsApp") and not item["done"]
    monkeypatch.delenv("ELAKKU_WHATSAPP_OFFERED")
    item = next(i for i in main.setup_checklist({}, [], False) if "approve CVs" in i["label"])
    assert item["label"].endswith("in Telegram")
