"""WhatsApp for the online Elakku: one WhatsApp number for the server (like its Telegram bot); each person links their
own number from Account and privacy, then gets the same messages and buttons as in Telegram.

Through WhatsApp's official Cloud API (Meta). Free by design: replies inside the 24 hours after the person's last
message are free "service messages" (up to 1,000 a month per number), while a message started outside that window
would need a paid template. So Elakku writes on WhatsApp only while the window is open, and never past the free
monthly count (stopping a little before it); what comes while it's closed waits in the person's workspace and
arrives the next time they write (app/whatsapp.py). Telegram keeps getting everything at once.

The server's settings (Render → Environment), from the Meta app's WhatsApp → API Setup page:
    ELAKKU_WHATSAPP_TOKEN       a permanent access token (a system user's), with whatsapp_business_messaging
    ELAKKU_WHATSAPP_PHONE_ID    the number's "Phone number ID"
    ELAKKU_WHATSAPP_APP_SECRET  the app's secret (App settings → Basic): proves each webhook call is Meta's
    ELAKKU_WHATSAPP_VERIFY      any long random text, typed again as the webhook's "Verify token"
    ELAKKU_WHATSAPP_NUMBER      the number people write to, digits only with the country code (for wa.me links)
Webhook (WhatsApp → Configuration): Callback URL https://<your address>/whatsapp/hook, subscribed to "messages".
"""
import base64
import hashlib
import hmac
import os
import re
import time
from datetime import datetime

import httpx

from ..config import log
from . import store

API = "https://graph.facebook.com/" + os.environ.get("ELAKKU_WHATSAPP_API_VERSION", "v23.0")
WINDOW = 24 * 3600 - 10 * 60  # seconds: the free window, minus a margin so a slow send never lands outside it
MONTHLY = 950  # messages a month at most: WhatsApp's free 1,000, minus a margin
LINK = re.compile(r"^\s*link\s+([a-z0-9]{4,12})\s*$", re.I)


def settings() -> dict:
    return {k: os.environ.get("ELAKKU_WHATSAPP_" + k.upper(), "").strip()
            for k in ("token", "phone_id", "app_secret", "verify", "number")}


def configured() -> bool:
    s = settings()
    return all(s[k] for k in ("token", "phone_id", "app_secret", "verify"))


def number() -> str:
    return re.sub(r"\D", "", settings()["number"])


def link_url(code: str) -> str:
    """wa.me with "link CODE" already typed: the person only presses Send."""
    return f"https://wa.me/{number()}?text=link%20{code}" if number() else ""


# --- what Meta sends ----------------------------------------------------------------------------------------------

def verify(params) -> str | None:
    """Meta's check when the webhook is saved: the challenge back when the verify token matches."""
    s = settings()
    if params.get("hub.mode") == "subscribe" and s["verify"] and hmac.compare_digest(params.get("hub.verify_token", ""), s["verify"]):
        return params.get("hub.challenge", "")
    return None


def signed(body: bytes, header: str) -> bool:
    """Is this webhook call really from Meta? (X-Hub-Signature-256: sha256=HMAC of the body with the app secret.)"""
    secret = settings()["app_secret"]
    if not secret or not header.startswith("sha256="):
        return False
    good = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header[7:], good)


def incoming(payload: dict) -> list[dict]:
    """The messages in one webhook call: [{"from", "text", "tap"}]. Delivery receipts and the like are skipped."""
    out = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            for m in (change.get("value") or {}).get("messages") or []:
                kind, who = m.get("type"), re.sub(r"\D", "", str(m.get("from") or ""))
                if not who:
                    continue
                if kind == "text":
                    out.append({"from": who, "text": (m.get("text") or {}).get("body", ""), "tap": ""})
                elif kind == "interactive":
                    i = m.get("interactive") or {}
                    picked = i.get("button_reply") or i.get("list_reply") or {}
                    out.append({"from": who, "text": "", "tap": str(picked.get("id") or "")})
                elif kind == "button":  # a template's quick reply
                    out.append({"from": who, "text": "", "tap": str((m.get("button") or {}).get("payload") or "")})
                elif kind == "document":  # a file, e.g. your CV: fetched from Meta, then read like Telegram's
                    d = m.get("document") or {}
                    out.append({"from": who, "text": "", "tap": "", "document": {
                        "id": str(d.get("id") or ""), "name": str(d.get("filename") or "file"),
                        "mime": str(d.get("mime_type") or "")}})
                else:  # a photo, a voice note, a sticker: nothing Elakku reads here
                    out.append({"from": who, "text": "", "tap": "", "other": kind or "message"})
    return out


async def download(media_id: str, limit: int) -> bytes:
    """A file someone sent: Meta gives its address first, then the file (both need the token). ValueError when it's
    bigger than `limit` bytes."""
    auth = {"Authorization": f"Bearer {settings()['token']}"}
    async with httpx.AsyncClient(timeout=60) as client:
        r = await client.get(f"{API}/{media_id}", headers=auth)
        r.raise_for_status()
        info = r.json()
        if int(info.get("file_size") or 0) > limit:
            raise ValueError("too big")
        f = await client.get(info["url"], headers=auth)
        f.raise_for_status()
        if len(f.content) > limit:
            raise ValueError("too big")
        return f.content


# --- sending ------------------------------------------------------------------------------------------------------

def window_open(user) -> bool:
    return bool(user["wa_number"]) and time.time() - (user["wa_last_in"] or 0) < WINDOW


def _month() -> str:
    return datetime.now().strftime("%Y-%m")


async def _post(client: httpx.AsyncClient, path: str, **kw) -> dict:
    r = await client.post(f"{API}/{settings()['phone_id']}/{path}",
                          headers={"Authorization": f"Bearer {settings()['token']}"}, **kw)
    data = r.json() if r.content else {}
    if r.status_code >= 400:
        raise ValueError((data.get("error") or {}).get("message") or f"HTTP {r.status_code}")
    return data


async def _send_one(client: httpx.AsyncClient, to: str, payload: dict) -> None:
    media = payload.pop("media", None)
    if media:  # a picture or the CV: uploaded first, then sent by its id
        up = await _post(client, "media", data={"messaging_product": "whatsapp", "type": media["mime"]},
                         files={"file": (media["name"], base64.b64decode(media["data"]), media["mime"])})
        kind = payload["type"]
        payload[kind] = {**payload.get(kind, {}), "id": up["id"],
                         **({"filename": media["name"]} if kind == "document" else {})}
    await _post(client, "messages", json={"messaging_product": "whatsapp", "recipient_type": "individual", "to": to,
                                          **payload})


async def send_for(uid: int, payloads: list[dict]) -> dict:
    """Send a workspace's messages to its person: {"sent": n} or {"held": why} (the workspace keeps them)."""
    user = store.get(uid)
    if not configured() or not user or not user["wa_number"]:
        return {"held": "not linked"}
    if not window_open(user):
        return {"held": "window closed"}
    month, sent = _month(), 0
    async with httpx.AsyncClient(timeout=60) as client:
        for p in payloads:
            if store.whatsapp_sent(month) >= MONTHLY:
                log.warning("WhatsApp: this month's free messages are used up; the rest wait")
                return {"sent": sent, "held": "monthly limit"}
            try:
                await _send_one(client, user["wa_number"], dict(p))
            except (httpx.HTTPError, ValueError, KeyError) as e:
                log.warning("WhatsApp message failed: %s", e)
                return {"sent": sent, "held": "failed"}
            store.count_whatsapp(month)
            sent += 1
    return {"sent": sent}


async def reply(to: str, text: str) -> None:
    """The gateway's own short answers (linking): always a reply to a message just received, so inside the window."""
    if not configured() or store.whatsapp_sent(_month()) >= MONTHLY:
        return
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            await _send_one(client, to, {"type": "text", "text": {"body": text[:4000], "preview_url": False}})
        store.count_whatsapp(_month())
    except (httpx.HTTPError, ValueError) as e:
        log.warning("WhatsApp reply failed: %s", e)
