"""Elakku in Discord: the same messages, buttons and steps as Telegram (app/tgui.py), in a private chat (DM) with your
own Discord bot. Laptop only, free: you make the bot in Discord's developer portal, paste its token under Connections,
and send the bot `link <code>` once. It answers only you; anyone else gets "This is a private Elakku bot."

How it works:
    Discord's gateway (a websocket kept open while Elakku runs) ─► a DM or a button tap ─► a Telegram-shaped update
    ─► tgui.handle(update) with tgui.VIA = "discord" ─► tgui.send(...) ─► send() here ─► Discord's REST API

A Telegram message becomes:
    text with <b>, <i>, <code>     Discord's **bold**, *italic*, `code` (split at 2,000 characters)
    buttons                        up to 5 rows of 5 buttons; a link becomes a link button
    a question ("ask")             the text and "(reply with your answer)": the next thing you type is the answer
    a picture or a file            an upload, with the text above it
"""
import asyncio
import html
import json
import os
import random
import re
import secrets
import threading
import time

import httpx

from .config import DATA_DIR, HOSTED, log
from .connectors.secrets import delete_secret, get_secret, set_secret

API = "https://discord.com/api/v10"
SECRET_NAME = "discord_token"
STATE = DATA_DIR / "discord.json"
INTENTS = (1 << 12) | (1 << 15)  # DIRECT_MESSAGES, MESSAGE_CONTENT
PERMISSIONS = 0  # a DM bot needs no permissions in any server
TEXT = 2000  # characters in one Discord message
ROWS, PER_ROW, LABEL, CUSTOM_ID = 5, 5, 80, 100
FILE_MAX = 10_000_000  # bytes: a CV sent to the bot
CV_SUFFIXES = (".pdf", ".docx")
ASK_NOTE = "(reply with your answer)"
PRIVATE = "This is a private Elakku bot."
LOCAL = re.compile(r"https?://(127\.|localhost|0\.0\.0\.0|\[::1\])")
LINK = re.compile(r"^\s*(?:/?link|/start)\s+(\S+)\s*$", re.I)
USER_AGENT = "DiscordBot (https://discord.com/developers, 1.0) Elakku"
TIMEOUT = 20


# --- settings ---------------------------------------------------------------------------------------------------

def load() -> dict:
    try:
        return json.loads(STATE.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def save(state: dict) -> None:
    STATE.write_text(json.dumps(state, indent=2))


def token() -> str:
    return "" if HOSTED else (get_secret(SECRET_NAME) or "")


def linked() -> bool:
    st = load()
    return bool(st.get("user_id") and st.get("channel_id") and token())


def _headers(tok: str) -> dict:
    return {"Authorization": f"Bot {tok}", "User-Agent": USER_AGENT}


def _api(method: str, path: str, tok: str | None = None, **kw) -> httpx.Response:
    """One REST request. Errors are logged by kind only: an address can hold an interaction's token."""
    return httpx.request(method, API + path, headers=_headers(tok or token()), timeout=kw.pop("timeout", TIMEOUT), **kw)


def invite_url(app_id: str) -> str:
    return f"https://discord.com/oauth2/authorize?client_id={app_id}&scope=bot&permissions={PERMISSIONS}"


def connect(bot_token: str) -> dict:
    """Check the token with Discord, keep it in the keyring, and make a one-time code to link your DM.
    Returns {"bot", "invite", "code", "steps"}; raises ValueError when Discord refuses the token."""
    tok = bot_token.strip()
    try:
        r = _api("GET", "/users/@me", tok)
    except httpx.HTTPError as e:
        raise ValueError(f"Couldn't reach Discord ({type(e).__name__}). Check your internet and try again.") from None
    if r.status_code == 401:
        raise ValueError("Discord didn't accept that token. In the developer portal, open your app → Bot → Reset Token, "
                         "and paste the new one.")
    if r.status_code != 200:
        raise ValueError(f"Discord refused the token (HTTP {r.status_code}).")
    me = r.json()
    app_id = str(me.get("id") or "")
    try:  # the application's id; for a bot made in the portal it's the same as the bot's own id
        a = _api("GET", "/oauth2/applications/@me", tok)
        if a.status_code == 200 and a.json().get("id"):
            app_id = str(a.json()["id"])
    except (httpx.HTTPError, ValueError):
        pass
    set_secret(SECRET_NAME, tok)
    code = secrets.token_urlsafe(9)
    save({"bot": me.get("username") or "", "app_id": app_id, "user_id": "", "channel_id": "", "code": code})
    invite = invite_url(app_id)
    return {"bot": me.get("username") or "", "invite": invite, "code": code,
            "steps": (f"1. Open {invite} and add the bot to a server of yours (make one with the + button if you have none).\n"
                      f"2. In that server, click the bot's name → Message.\n3. Send it: link {code}")}


def disconnect() -> None:
    delete_secret(SECRET_NAME)
    STATE.unlink(missing_ok=True)
    _stop.set()


# --- Telegram's message, Discord's way ----------------------------------------------------------------------------

_TAG = re.compile(r"<(/?)([a-zA-Z]+)((?:\s[^>]*)?)>")
_URL = re.compile(r"https?://\S+")
_MD = re.compile(r"([\\*_~`|>])")
_MARK = {"b": "**", "strong": "**", "i": "*", "em": "*", "u": "__", "s": "~~", "code": "`", "pre": "```"}


def _escape(text: str) -> str:
    """Markdown characters shown as they are, except inside web addresses (a backslash would break the link)."""
    out, at = [], 0
    for m in _URL.finditer(text):
        out.append(_MD.sub(r"\\\1", text[at:m.start()]))
        out.append(m.group(0))
        at = m.end()
    out.append(_MD.sub(r"\\\1", text[at:]))
    return "".join(out)


def markdown(text: str, rich: bool) -> str:
    """Telegram text as Discord text: <b> → **bold**, <i> → *italic*, <code> → `code`, links as "label (address)",
    other tags dropped, &amp; and friends unescaped, markdown characters in the words themselves escaped."""
    if not rich:
        return _escape(text or "")
    out, at, code, href = [], 0, 0, []
    for m in _TAG.finditer(text or ""):
        chunk = html.unescape(text[at:m.start()])
        out.append(chunk if code else _escape(chunk))
        at = m.end()
        closing, tag = m.group(1) == "/", m.group(2).lower()
        if tag in _MARK:
            if tag in ("code", "pre"):
                code += -1 if closing else 1
            out.append(_MARK[tag])
        elif tag == "a":
            if closing:
                url = href.pop() if href else ""
                if url and not LOCAL.match(url):
                    out.append(f" ({url})")
            else:
                h = re.search(r'href\s*=\s*"([^"]*)"', m.group(3) or "")
                href.append(html.unescape(h.group(1)) if h else "")
        elif tag == "br":
            out.append("\n")
    chunk = html.unescape((text or "")[at:])
    out.append(chunk if code else _escape(chunk))
    return "".join(out)


def split(text: str, n: int = TEXT) -> list[str]:
    """Pieces of at most n characters, cut at a blank line, a line end or a space when there is one."""
    parts, text = [], text.strip()
    while len(text) > n:
        cut = max(text.rfind("\n\n", 0, n), -1)
        if cut < n // 2:
            cut = text.rfind("\n", 0, n)
        if cut < n // 2:
            cut = text.rfind(" ", 0, n)
        if cut <= 0:
            cut = n
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        parts.append(text)
    return parts


def _style(label: str, first: bool) -> int:
    if label.startswith(("✅", "🚀")):
        return 3  # green
    if label.startswith("❌"):
        return 4  # red
    return 1 if first else 2  # the first choice blue, the rest grey


def components(buttons: list) -> list[dict]:
    """Telegram's button rows as Discord action rows: at most 5 rows of 5, labels up to 80 characters, each tap code
    as the button's custom_id (made unique within the message with "#2", taken off again when tapped)."""
    rows, seen, first = [], set(), True
    for row in buttons or []:
        out = []
        for label, code in row:
            if not code or (code.startswith("http") and LOCAL.match(code)):
                continue  # links to this computer don't open on a phone (Telegram drops them too)
            label = " ".join(str(label).split())[:LABEL] or code[:LABEL]
            if code.startswith("http"):
                out.append({"type": 2, "style": 5, "label": label, "url": code})
                continue
            cid, k = code, 2
            while cid in seen:
                cid, k = f"{code}#{k}", k + 1
            if len(cid) > CUSTOM_ID:
                log.warning("Discord: a button's code is too long (%d characters); left out", len(cid))
                continue
            seen.add(cid)
            out.append({"type": 2, "style": _style(label, first), "label": label, "custom_id": cid})
            first = False
        for i in range(0, len(out), PER_ROW):
            rows.append({"type": 1, "components": out[i:i + PER_ROW]})
    if len(rows) > ROWS:
        log.info("Discord: %d button rows, showing the first %d", len(rows), ROWS)
    return rows[:ROWS]


def tap_code(custom_id: str) -> str:
    """The tap code a button carries, without the "#2" that kept it unique in its message."""
    return re.sub(r"#\d+$", "", custom_id or "")


def render(m: dict) -> list[dict]:
    """One Telegram-style message (see tgui.send) as Discord messages: [{"content", "components", "file"}].
    Long text is split; a file rides on the first piece; the buttons sit under the last."""
    text = markdown(m.get("text") or "", bool(m.get("html"))).strip()
    if m.get("ask"):
        text = (text + "\n\n" + ASK_NOTE).strip()
    f = m.get("photo") or m.get("document")
    pieces = split(text) or [""]
    out = [{"content": p, "components": [], "file": None} for p in pieces]
    if f:
        out[0]["file"] = (f["name"], f["data"])
    rows = components(m.get("buttons") or [])
    if rows:
        out[-1]["components"] = rows
        if not out[-1]["content"] and not out[-1]["file"]:
            out[-1]["content"] = "Choose:"
    return [p for p in out if p["content"] or p["file"] or p["components"]]


# --- sending ----------------------------------------------------------------------------------------------------

def _post(channel: str, p: dict, tok: str, tries: int = 3) -> bool:
    body = {"content": p["content"], "allowed_mentions": {"parse": []}}
    if p.get("components"):
        body["components"] = p["components"]
    for _ in range(tries):
        if p.get("file"):
            name, data = p["file"]
            body["attachments"] = [{"id": 0, "filename": name}]
            r = _api("POST", f"/channels/{channel}/messages", tok, timeout=60,
                     data={"payload_json": json.dumps(body)}, files={"files[0]": (name, data)})
        else:
            r = _api("POST", f"/channels/{channel}/messages", tok, json=body)
        if r.status_code == 429:  # too fast: Discord says how long to wait
            try:
                wait = float(r.json().get("retry_after") or 1)
            except ValueError:
                wait = 1.0
            time.sleep(min(wait, 30))
            continue
        if r.status_code >= 400:
            log.warning("Discord message failed (HTTP %s): %s", r.status_code, r.text[:200])
            return False
        return True
    log.warning("Discord message failed: still rate-limited")
    return False


def send(messages: list[dict], channel: str = "") -> int:
    """Send tgui-style messages to your DM (or to `channel`). Returns how many Discord messages went."""
    channel, tok = channel or str(load().get("channel_id") or ""), token()
    if not channel or not tok or not messages:
        return 0
    sent = 0
    for m in messages:
        for p in render(m):
            try:
                sent += _post(channel, p, tok)
            except httpx.HTTPError as e:
                log.warning("Discord message failed: %s", type(e).__name__)
    return sent


def notify(title: str, body: str) -> bool:
    """One of Elakku's alerts to your DM, if Discord is linked."""
    if not linked():
        return False
    return send([{"text": f"{title}\n{body}".strip()}]) > 0


# --- what you send the bot --------------------------------------------------------------------------------------

def _with_via(fn, *args):
    from . import tgui
    t = tgui.VIA.set("discord")
    try:
        return fn(*args)
    finally:
        tgui.VIA.reset(t)


def _user(d: dict) -> dict:
    return d.get("author") or d.get("user") or (d.get("member") or {}).get("user") or {}


def on_message(d: dict) -> None:
    """A MESSAGE_CREATE event. Only DMs count; your linked DM goes to tgui, `link <code>` links it, anyone else is told
    it's private."""
    from . import tgui
    author = _user(d)
    if author.get("bot") or d.get("guild_id"):
        return  # our own messages, other bots, and server channels
    user, channel, text = str(author.get("id") or ""), str(d.get("channel_id") or ""), (d.get("content") or "").strip()
    if not user or not channel:
        return
    st = load()
    if st.get("user_id") and user == st["user_id"]:
        if channel != st.get("channel_id"):
            save({**st, "channel_id": channel})
        cv = next((a for a in d.get("attachments") or [] if (a.get("filename") or "").lower().endswith(CV_SUFFIXES)), None)
        if cv:
            _with_via(lambda: tgui.send(on_attachment(cv)))
            return
        if d.get("attachments") and not text:
            _with_via(lambda: tgui.send([{"text": "I can read a CV sent as a PDF or DOCX file. Save it as one of those "
                                                  "and send it again."}]))
            return
        _with_via(tgui.handle, {"message": {"chat": {"id": channel}, "text": text}})
        return
    m = LINK.match(text)
    if not st.get("user_id") and st.get("code") and m and secrets.compare_digest(m.group(1), st["code"]):
        save({**st, "user_id": user, "channel_id": channel, "code": ""})
        send([{"text": "Linked. Elakku will answer you here and send its alerts.\n\n" + tgui.HELP, "html": True}])
        return
    send([{"text": PRIVATE}], channel=channel)


def download(url: str, limit: int = FILE_MAX) -> bytes:
    """An attachment from Discord's file server (no token sent there). Stops after `limit` bytes."""
    data = b""
    with httpx.stream("GET", url, timeout=60, headers={"User-Agent": USER_AGENT}) as r:
        if r.status_code != 200:
            raise ValueError(f"Discord couldn't send the file (HTTP {r.status_code})")
        for chunk in r.iter_bytes():
            data += chunk
            if len(data) > limit:
                break
    return data


def on_attachment(att: dict) -> list[dict]:
    """A CV sent as a file: downloaded and read into a profile draft, as tgui.on_document does for Telegram (after its
    Telegram download). Returns the messages to send back."""
    from pathlib import Path
    from . import chat, firstrun, tgui
    suffix = Path(att.get("filename") or "").suffix.lower()
    if suffix not in CV_SUFFIXES:
        return [{"text": "I can read a CV sent as a PDF or DOCX file. Save it as one of those and send it again."}]
    too_big = [{"text": "That file is over 10 MB, too big for me. Save the CV again without pictures, or as a DOCX, "
                        "and send that."}]
    if (att.get("size") or 0) > FILE_MAX:
        return too_big
    tgui.send([{"text": "📥 Got it. Reading your CV… this takes up to a minute."}])
    try:
        data = download(att["url"])
    except (httpx.HTTPError, ValueError, KeyError) as e:
        log.warning("Discord file download failed: %s", type(e).__name__)
        return [{"text": "I couldn't fetch that file from Discord. Send it again in a minute."}]
    if len(data) > FILE_MAX:
        return too_big
    try:
        profile, notes = firstrun.import_cv(data, suffix)
    except ValueError as e:
        return [{"text": f"😕 {e}"}]
    except Exception as e:  # a damaged file
        log.warning("CV from Discord couldn't be read: %s", type(e).__name__)
        return [{"text": "😕 I couldn't open that file. Is it a CV saved as PDF or DOCX? Try saving it again."}]
    return [tgui.draft_message(profile, notes)] + chat.after_cv()


def ack_interaction(d: dict) -> bool:
    """Tell Discord the tap arrived (it must hear within 3 seconds): DEFERRED_UPDATE_MESSAGE, nothing shown. A stranger's
    tap is answered with a private note only they see."""
    st = load()
    mine = bool(st.get("user_id")) and str(_user(d).get("id") or "") == st["user_id"]
    body = {"type": 6} if mine else {"type": 4, "data": {"content": PRIVATE, "flags": 64}}
    try:
        r = _api("POST", f"/interactions/{d['id']}/{d['token']}/callback", json=body, timeout=5)
        if r.status_code >= 400:
            log.warning("Discord: the tap couldn't be acknowledged (HTTP %s)", r.status_code)
    except (httpx.HTTPError, KeyError) as e:
        log.warning("Discord: the tap couldn't be acknowledged (%s)", type(e).__name__)
    return mine


def handle_interaction(d: dict) -> None:
    """After the ACK: take that message's buttons away (one tap per button, as in Telegram), then pass the tap to tgui."""
    from . import tgui
    channel = str(d.get("channel_id") or (d.get("channel") or {}).get("id") or "")
    msg_id = str((d.get("message") or {}).get("id") or "")
    if channel and msg_id:
        try:
            _api("PATCH", f"/channels/{channel}/messages/{msg_id}", json={"components": []})
        except httpx.HTTPError as e:
            log.info("Discord: buttons not removed (%s)", type(e).__name__)
    code = tap_code((d.get("data") or {}).get("custom_id") or "")
    _with_via(tgui.handle, {"callback_query": {"id": str(d.get("id") or ""), "data": code,
                                               "message": {"chat": {"id": channel}, "message_id": msg_id}}})


def on_interaction(d: dict) -> None:
    """An INTERACTION_CREATE event: only button taps (type 3) from you are handled."""
    if d.get("type") != 3:
        return
    if ack_interaction(d):
        handle_interaction(d)


# --- the gateway: pure parts --------------------------------------------------------------------------------------

def gateway_url(base: str) -> str:
    return base.rstrip("/") + "/?v=10&encoding=json"


def identify_payload(tok: str) -> dict:
    return {"op": 2, "d": {"token": tok, "intents": INTENTS,
                           "properties": {"os": os.name, "browser": "elakku", "device": "elakku"}}}


def resume_payload(tok: str, session_id: str, seq) -> dict:
    return {"op": 6, "d": {"token": tok, "session_id": session_id, "seq": seq}}


def heartbeat_payload(seq) -> dict:
    return {"op": 1, "d": seq}


def first_beat(interval_ms: int, rand=random.random) -> float:
    """Seconds before the first heartbeat: the interval times a random jitter, as Discord asks."""
    return interval_ms / 1000 * rand()


def new_session() -> dict:
    return {"seq": None, "session_id": None, "resume_url": None, "interval": None, "acked": True}


def react(state: dict, p: dict, tok: str) -> tuple[list[dict], tuple | None, str]:
    """One gateway payload: updates `state`, and says what to send back, the event to handle (name, data) if any, and
    whether to reconnect ("resume", "fresh") or carry on ("")."""
    op, d = p.get("op"), p.get("d")
    if p.get("s") is not None:
        state["seq"] = p["s"]
    if op == 10:  # HELLO
        state["interval"], state["acked"] = d["heartbeat_interval"], True
        if state.get("session_id") and state.get("seq") is not None:
            return [resume_payload(tok, state["session_id"], state["seq"])], None, ""
        return [identify_payload(tok)], None, ""
    if op == 11:  # HEARTBEAT_ACK
        state["acked"] = True
        return [], None, ""
    if op == 1:  # Discord asks for a heartbeat now
        return [heartbeat_payload(state.get("seq"))], None, ""
    if op == 7:  # RECONNECT
        return [], None, "resume"
    if op == 9:  # INVALID_SESSION: d says whether it can be resumed
        if not d:
            state.update(seq=None, session_id=None, resume_url=None)
        return [], None, "resume" if d else "fresh"
    if op == 0:
        t = p.get("t")
        if t == "READY":
            state["session_id"], state["resume_url"] = d.get("session_id"), d.get("resume_gateway_url")
            state["bot_id"] = str((d.get("user") or {}).get("id") or "")
        if t in ("MESSAGE_CREATE", "INTERACTION_CREATE"):
            return [], (t, d), ""
    return [], None, ""


FATAL = {4004: "Discord refused the bot's token: connect Discord again with a new token.",
         4010: "Discord refused the connection (invalid shard).", 4011: "Discord needs sharding for this bot.",
         4012: "Discord refused the gateway version.", 4013: "Discord refused the intents.",
         4014: "Turn on MESSAGE CONTENT INTENT in Discord's developer portal (your app → Bot → Privileged Gateway Intents), "
               "then restart Elakku."}
FRESH = {4007, 4009}  # the session can't be resumed: identify again


def after_close(state: dict, code: int | None) -> str:
    """What a closed connection means: "stop" (it won't work until you fix something), "fresh" or "resume"."""
    if code in FATAL:
        return "stop"
    if code in FRESH:
        state.update(seq=None, session_id=None, resume_url=None)
        return "fresh"
    return "resume"


# --- the gateway: the connection ----------------------------------------------------------------------------------

_started = False
_thread = None
_stop = threading.Event()
_locks: dict = {}


def _only_copy(tok: str) -> bool:
    """Whether this is the only Elakku on this computer answering this bot (two would both answer every message)."""
    import hashlib
    import tempfile
    from pathlib import Path
    key = hashlib.sha256(tok.encode()).hexdigest()[:12]
    if key in _locks:
        return True
    f = open(Path(tempfile.gettempdir()) / f"elakku-discord-{key}.lock", "w")
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)  # held while this process runs
    except OSError:
        f.close()
        return False
    _locks[key] = f
    return True


def _gateway_base(tok: str) -> str:
    r = _api("GET", "/gateway/bot", tok)
    if r.status_code == 401:
        raise PermissionError(FATAL[4004])
    r.raise_for_status()
    return r.json()["url"]


async def _session(ws, state: dict, tok: str, handle) -> str:
    """One open connection, until it closes. Returns "resume", "fresh" or "stop"."""
    async def beat():
        await asyncio.sleep(first_beat(state["interval"]))
        while True:
            if not state["acked"]:  # no answer to the last heartbeat: the connection is dead
                await ws.close(4000, "no heartbeat ack")
                return
            state["acked"] = False
            await ws.send(json.dumps(heartbeat_payload(state.get("seq"))))
            await asyncio.sleep(state["interval"] / 1000)

    async def watch_stop():
        while not _stop.is_set():
            await asyncio.sleep(1)
        await ws.close(1000, "disconnected")

    tasks = [asyncio.create_task(watch_stop())]
    try:
        async for raw in ws:
            p = json.loads(raw)
            replies, event, then = react(state, p, tok)
            for r in replies:
                await ws.send(json.dumps(r))
            if p.get("op") == 10:
                tasks.append(asyncio.create_task(beat()))
            if event:
                handle(*event)
            if then:
                if then == "fresh":
                    await asyncio.sleep(1 + random.random() * 4)
                await ws.close(4000 if then == "resume" else 1000, "reconnecting")
                return then
    finally:
        for t in tasks:
            t.cancel()
    return "resume"


async def _run(tok: str) -> None:
    from concurrent.futures import ThreadPoolExecutor
    from websockets.asyncio.client import connect as ws_connect
    from websockets.exceptions import ConnectionClosed, InvalidHandshake
    loop = asyncio.get_running_loop()
    pool = ThreadPoolExecutor(1, thread_name_prefix="discord-events")  # one at a time, in the order they came

    def handle(t: str, d: dict) -> None:
        if t == "INTERACTION_CREATE" and d.get("type") == 3:
            async def tap():  # the ACK right away (3-second limit), then the tap waits its turn
                if await loop.run_in_executor(None, ack_interaction, d):
                    loop.run_in_executor(pool, _safe, handle_interaction, d)
            asyncio.ensure_future(tap())
        elif t == "MESSAGE_CREATE":
            loop.run_in_executor(pool, _safe, on_message, d)

    state, backoff = new_session(), 1.0
    while not _stop.is_set():
        try:
            base = state["resume_url"] if state.get("session_id") and state.get("resume_url") else \
                await loop.run_in_executor(None, _gateway_base, tok)
            async with ws_connect(gateway_url(base), open_timeout=20, ping_interval=None, max_size=2 ** 23,
                                  user_agent_header=USER_AGENT) as ws:
                then = await _session(ws, state, tok, handle)
            backoff = 1.0
            if then == "stop":
                return
        except ConnectionClosed as e:
            code = e.rcvd.code if e.rcvd else None
            if after_close(state, code) == "stop":
                log.warning("Discord: %s", FATAL[code])
                return
            log.info("Discord: connection closed (%s); reconnecting", code)
        except PermissionError as e:
            log.warning("Discord: %s", e)
            return
        except (OSError, InvalidHandshake, httpx.HTTPError, asyncio.TimeoutError, ValueError, KeyError) as e:
            log.warning("Discord: %s; trying again in %.0f s", type(e).__name__, backoff)
            await asyncio.sleep(backoff + random.random())
            backoff = min(backoff * 2, 60)
            continue
        await asyncio.sleep(0.5 + random.random())


def _safe(fn, d: dict) -> None:
    try:
        fn(d)
    except Exception as e:  # one bad message mustn't stop the bot
        log.warning("Discord: handling a message failed: %s", e)


def start() -> bool:
    """Keep the gateway open while Elakku runs (laptop only; one per process, one process per bot). Call it at start-up
    and again after connect(). Returns whether a connection was started."""
    global _started, _thread
    tok = token()
    if _thread and _thread.is_alive() and _stop.is_set():  # disconnected a moment ago: let that connection close
        _thread.join(timeout=5)
    if _started or HOSTED or not tok:
        return False
    if not _only_copy(tok):
        log.info("Discord: another Elakku on this computer answers this bot; this one only sends alerts")
        return False
    _started = True
    _stop.clear()

    def run():
        global _started
        try:
            asyncio.run(_run(tok))
        except Exception as e:
            log.warning("Discord stopped: %s", type(e).__name__)
        finally:
            _started = False

    _thread = threading.Thread(target=run, name="discord", daemon=True)
    _thread.start()
    return True
