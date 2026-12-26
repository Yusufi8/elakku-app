"""WhatsApp as a copy of Telegram, for the online Elakku: the same messages, buttons and steps (app/tgui.py), sent
through the server's WhatsApp number (app/hosted/whatsapp.py).

WhatsApp lets Elakku write for free only within a day of your last message. So what comes while that window is
closed waits here, in an outbox, and arrives the next time you write (any message: "hi" is enough), after a line
saying how many updates waited. Telegram gets everything at once either way.

A Telegram message becomes:
    text with <b>, <i>, links    WhatsApp's *bold*, _italic_ and "label: address" lines
    1 to 3 buttons               reply buttons (titles cut to 20 characters)
    4 to 10 buttons              a list ("Choose")
    a link button                a line with the address under the text
    a question ("ask")           the text, and the next thing you type is taken as the answer
    a picture or a file          the picture or file, then its buttons

And back: a CV you send as a file (PDF or DOCX) is fetched by the server and read into a profile draft, as on Telegram.
"""
import base64
import html
import json
import os
import re
import time

import httpx

from .config import DATA_DIR, GATEWAY_SECRET, log

STATE = DATA_DIR / "whatsapp.json"
OUTBOX_MAX = 20  # messages kept while the window is closed: the newest
ASK_HOURS = 2  # an answer typed this long after a question still counts as its answer
BODY = 1024  # characters WhatsApp shows above buttons
TEXT = 4096
LOCAL = re.compile(r"https?://(127\.|localhost|0\.0\.0\.0|\[::1\])")
HELLO = ("hi", "hello", "hey", "menu", "help", "start", "hai", "vanakkam")
MIME = {".pdf": "application/pdf", ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def linked() -> bool:
    return os.environ.get("ELAKKU_WHATSAPP") == "1" and bool(os.environ.get("ELAKKU_GATEWAY_URL"))


def _state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def _save(s: dict) -> None:
    STATE.write_text(json.dumps(s, ensure_ascii=False))


# --- Telegram's message, WhatsApp's way -------------------------------------------------------------------------

def plain(text: str, rich: bool) -> str:
    """Telegram HTML as WhatsApp text: *bold*, _italic_, "label (address)" for links."""
    if not rich:
        return text
    t = re.sub(r'<a\s+href="([^"]+)"[^>]*>(.*?)</a>', lambda m: m.group(2) if LOCAL.match(m.group(1))
               else f"{m.group(2)} ({m.group(1)})", text, flags=re.S)
    t = re.sub(r"</?(b|strong)>", "*", t)
    t = re.sub(r"</?(i|em)>", "_", t)
    t = re.sub(r"</?(code|pre)>", "```", t)
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(t)


def _title(label: str, n: int) -> str:
    label = " ".join(label.split())
    return label if len(label) <= n else label[:n - 1].rstrip() + "…"


def render(m: dict) -> list[dict]:
    """One Telegram-style message as WhatsApp messages (one, or two when a file comes with buttons)."""
    text = plain(m.get("text") or "", bool(m.get("html"))).strip()
    taps, links = [], []
    for row in m.get("buttons") or []:
        for label, code in row:
            if not code:
                continue
            if code.startswith("http"):
                if not LOCAL.match(code):
                    links.append(f"🔗 {label}: {code}")
            else:
                taps.append((label, code))
    if links:
        text = (text + "\n\n" + "\n".join(links)).strip()
    if m.get("ask"):
        text += "\n\n✍️ Type your answer and send it."
    out = []
    f = m.get("photo") or m.get("document")
    if f:
        kind = "image" if m.get("photo") else "document"
        mime = MIME.get(os.path.splitext(f["name"])[1].lower(), "application/octet-stream")
        out.append({"type": kind, kind: {"caption": text[:BODY]},
                    "media": {"name": f["name"], "mime": mime, "data": base64.b64encode(f["data"]).decode()}})
        text = "What next?" if taps else ""
    if taps and len(text) > BODY:  # too long to sit above buttons: the text, then the buttons
        out.append({"type": "text", "text": {"body": text[:TEXT], "preview_url": False}})
        text = "What next?"
    if not taps:
        if text:
            out.append({"type": "text", "text": {"body": text[:TEXT], "preview_url": False}})
        return out
    taps = taps[:10]
    if len(taps) <= 3:
        action = {"buttons": [{"type": "reply", "reply": {"id": code[:256], "title": _title(label, 20)}} for label, code in taps]}
        out.append({"type": "interactive", "interactive": {"type": "button", "body": {"text": text or "Choose:"}, "action": action}})
    else:
        rows = [{"id": code[:200], "title": _title(label, 24)} for label, code in taps]
        out.append({"type": "interactive", "interactive": {"type": "list", "body": {"text": text or "Choose:"},
                                                            "action": {"button": "Choose", "sections": [{"title": "Options", "rows": rows}]}}})
    return out


# --- sending through the gateway --------------------------------------------------------------------------------

def _gateway(payloads: list[dict]) -> dict:
    try:
        r = httpx.post(os.environ["ELAKKU_GATEWAY_URL"] + "/internal/whatsapp/send", timeout=120,
                       headers={"x-elakku-gateway": GATEWAY_SECRET},
                       json={"uid": int(os.environ.get("ELAKKU_UID") or 0), "messages": payloads})
        return r.json() if r.status_code == 200 else {"sent": 0, "held": f"HTTP {r.status_code}"}
    except (httpx.HTTPError, ValueError, KeyError) as e:
        log.warning("WhatsApp: the server didn't take the message (%s)", e)
        return {"sent": 0, "held": "unreachable"}


def _hold(payloads: list[dict]) -> None:
    s = _state()
    s["outbox"] = (s.get("outbox") or []) + payloads
    s["outbox"] = s["outbox"][-OUTBOX_MAX:]
    _save(s)


def _remember_ask(messages: list[dict]) -> None:
    asked = [m["text"] for m in messages if m.get("ask")]
    if asked:
        s = _state()
        s["asked"], s["asked_at"] = asked[-1], time.time()
        _save(s)


def send(messages: list[dict]) -> None:
    """Send now while the window is open; otherwise (or for whatever the gateway couldn't send) keep it for later."""
    if not linked() or not messages:
        return
    _remember_ask(messages)
    payloads = [p for m in messages for p in render(m)]
    if not payloads:
        return
    r = _gateway(payloads)
    rest = payloads[int(r.get("sent") or 0):]
    if rest:
        _hold(rest)


def flush() -> int:
    """After you wrote: what waited, with a line first. Returns how many were sent."""
    s = _state()
    box = s.get("outbox") or []
    if not box:
        return 0
    s["outbox"] = []
    _save(s)
    head = {"type": "text", "text": {"body": f"📬 {len(box)} update{'s' if len(box) != 1 else ''} waited for you:", "preview_url": False}}
    r = _gateway([head] + box)
    sent = max(0, int(r.get("sent") or 0) - 1)
    if sent < len(box):
        _hold(box[sent:])
    return sent


# --- what you write ---------------------------------------------------------------------------------------------

def handle(body: dict) -> None:
    """A message or a tap from your WhatsApp, passed on by the gateway: answered with Telegram's own steps."""
    from . import tgui
    token = tgui.VIA.set("whatsapp")
    try:
        waited = flush()
        tap, text = (body.get("tap") or "").strip(), (body.get("text") or "").strip()
        f = body.get("file")
        if f:  # a file you sent, e.g. your CV (PDF or DOCX): read the same way as on Telegram
            if f.get("error") == "download":
                send([{"text": "I couldn't fetch that file from WhatsApp. Send it again in a minute."}])
                return
            data = base64.b64decode(f.get("data") or "") if not f.get("error") else b""
            tgui.handle({"message": {"document": {"file_name": f.get("name") or "", "mime_type": f.get("mime") or "",
                                                  "file_size": tgui.CV_MAX + 1 if f.get("error") == "too big" else len(data),
                                                  "data": data}}})
            return
        if body.get("other"):
            send([{"text": "I can read text, and your CV sent as a PDF or DOCX file. Type what you need."}])
            return
        if tap:
            tgui.handle({"callback_query": {"id": "", "data": tap, "message": {}}})
            return
        s = _state()
        if s.get("asked") and time.time() - (s.get("asked_at") or 0) < ASK_HOURS * 3600 and text and not text.startswith("/"):
            asked = s.pop("asked")
            s.pop("asked_at", None)
            _save(s)
            tgui.handle({"message": {"text": text, "reply_to_message": {"text": asked}}})
            return
        if text.lower().strip(" .!") in HELLO:
            if not waited:
                tgui.handle({"message": {"text": "/help"}})
            return
        tgui.handle({"message": {"text": text}})
    finally:
        tgui.VIA.reset(token)
