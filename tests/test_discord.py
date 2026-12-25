"""Discord as another chat app (app/discord_bot.py): Telegram's messages rendered for Discord, linking your DM with a
one-time code, gateway events turned into the updates tgui.handle already understands, and the gateway's own payloads.
Everything is faked: no network, no sockets."""
import json

import httpx
import pytest

from app import discord_bot as dc
from app import tgui

TOKEN = "fake-discord-token"


class Resp:
    def __init__(self, status=200, body=None):
        self.status_code, self._body = status, body if body is not None else {}
        self.text = json.dumps(self._body)

    def json(self):
        return self._body


@pytest.fixture
def discord(monkeypatch, tmp_path):
    """A keyring dict, a state file in tmp, and every Discord request recorded (answered by `routes`)."""
    kept = {}
    monkeypatch.setattr(dc, "set_secret", lambda k, v: kept.__setitem__(k, v))
    monkeypatch.setattr(dc, "get_secret", lambda k: kept.get(k))
    monkeypatch.setattr(dc, "delete_secret", lambda k: kept.pop(k, None))
    monkeypatch.setattr(dc, "STATE", tmp_path / "discord.json")
    calls, routes = [], {}

    def request(method, url, headers=None, timeout=None, **kw):
        calls.append({"method": method, "url": url, "headers": headers or {}, **kw})
        for (m, part), answer in routes.items():
            if m == method and part in url:
                return answer.pop(0) if isinstance(answer, list) else answer
        return Resp(200, {"id": "999"})
    monkeypatch.setattr(httpx, "request", request)
    monkeypatch.setattr(dc.time, "sleep", lambda s: calls.append({"slept": s}))
    return {"kept": kept, "calls": calls, "routes": routes}


def linked(discord, user="111", channel="222"):
    discord["kept"][dc.SECRET_NAME] = TOKEN
    dc.save({"bot": "elakku_bot", "app_id": "42", "user_id": user, "channel_id": channel, "code": ""})


@pytest.fixture
def fake_tgui(monkeypatch):
    seen = []
    monkeypatch.setattr(tgui, "handle", lambda u: seen.append(("handle", u, tgui.VIA.get())))
    monkeypatch.setattr(tgui, "send", lambda msgs, chat="": seen.append(("send", msgs, tgui.VIA.get())))
    return seen


# --- render ---------------------------------------------------------------------------------------------------

def test_bold_and_html_become_markdown():
    [p] = dc.render({"text": "📄 <b>Step 2 of 3</b>\nFor: <i>Dev</i> at R&amp;D &lt;Co&gt; <code>a_b</code>", "html": True})
    assert p["content"] == "📄 **Step 2 of 3**\nFor: *Dev* at R&D <Co\\> `a_b`"
    assert p["components"] == [] and p["file"] is None


def test_plain_text_is_escaped_but_links_are_left_alone():
    [p] = dc.render({"text": "Use *stars* and /approve_12 https://x.com/a_b*c"})
    assert p["content"] == "Use \\*stars\\* and /approve\\_12 https://x.com/a_b*c"


def test_links_in_html_and_unknown_tags():
    [p] = dc.render({"text": '<a href="https://jobs.test/1">Job</a> and <a href="http://127.0.0.1:8000/x">here</a><span>!</span>',
                     "html": True})
    assert p["content"] == "Job (https://jobs.test/1) and here!"


def test_long_text_is_split_and_buttons_go_under_the_last_piece():
    text = "\n\n".join(f"Paragraph {i} " + "x" * 300 for i in range(12))
    out = dc.render({"text": text, "buttons": [[("✅ Yes", "cv:1")]]})
    assert len(out) > 1 and all(len(p["content"]) <= 2000 for p in out)
    assert all(p["components"] == [] for p in out[:-1]) and out[-1]["components"]
    assert "".join(p["content"] for p in out).replace("\n", "") == text.replace("\n", "")
    assert all(p["content"].startswith("Paragraph") for p in out)  # cut at blank lines


def test_a_long_word_is_cut_hard():
    out = dc.split("y" * 4500)
    assert [len(p) for p in out] == [2000, 2000, 500]


def test_buttons_become_rows_with_link_buttons():
    [p] = dc.render({"text": "Card", "buttons": [[("✅ Yes, make my CV", "cv:7")],
                                                 [("⏰ Tomorrow", "lt:7"), ("❌ Not for me", "no:7")],
                                                 [("🔗 Read the job", "https://jobs.test/7")],
                                                 [("Local", "http://127.0.0.1:8000/jobs/7")], []]})
    rows = p["components"]
    assert [r["type"] for r in rows] == [1, 1, 1]
    assert rows[0]["components"] == [{"type": 2, "style": 3, "label": "✅ Yes, make my CV", "custom_id": "cv:7"}]
    assert [b["custom_id"] for b in rows[1]["components"]] == ["lt:7", "no:7"]
    assert rows[1]["components"][1]["style"] == 4
    assert rows[2]["components"] == [{"type": 2, "style": 5, "label": "🔗 Read the job", "url": "https://jobs.test/7"}]


def test_button_limits():
    many = [[(f"Button {r}-{c} " + "z" * 100, f"pk:{r * 10 + c}") for c in range(7)] for r in range(4)]
    rows = dc.components(many)
    assert len(rows) == 5 and all(len(r["components"]) <= 5 for r in rows)
    assert all(len(b["label"]) <= 80 for r in rows for b in r["components"])
    assert dc.components([[("Long", "x" * 101)]]) == []  # a code Discord can't carry is left out


def test_repeated_codes_are_made_unique_and_tapping_gives_the_code_back():
    rows = dc.components([[("⏭ Next CV", "rv")], [("⏭ Next CV", "rv")]])
    ids = [b["custom_id"] for r in rows for b in r["components"]]
    assert ids == ["rv", "rv#2"] and [dc.tap_code(i) for i in ids] == ["rv", "rv"]


def test_a_question_says_to_reply():
    [p] = dc.render({"text": "Which email?", "ask": "hr@company.com"})
    assert p["content"] == "Which email?\n\n(reply with your answer)"


def test_a_file_comes_with_its_caption_and_buttons():
    [p] = dc.render({"document": {"name": "cv.pdf", "data": b"%PDF"}, "text": "📄 Your <b>CV</b>", "html": True,
                     "buttons": [[("✅ Approve", "ok:3")]]})
    assert p["file"] == ("cv.pdf", b"%PDF") and p["content"] == "📄 Your **CV**"
    assert p["components"][0]["components"][0]["custom_id"] == "ok:3"
    [q] = dc.render({"photo": {"name": "form.jpg", "data": b"jpg"}, "text": ""})
    assert q == {"content": "", "components": [], "file": ("form.jpg", b"jpg")}


# --- connect and linking ----------------------------------------------------------------------------------------

def test_connect_checks_the_token_and_makes_a_code(discord):
    discord["routes"][("GET", "/users/@me")] = Resp(200, {"id": "42", "username": "elakku_bot"})
    discord["routes"][("GET", "/oauth2/applications/@me")] = Resp(200, {"id": "4242"})
    out = dc.connect(f"  {TOKEN} ")
    assert out["bot"] == "elakku_bot" and out["code"] and "client_id=4242" in out["invite"] and "scope=bot" in out["invite"]
    assert discord["kept"][dc.SECRET_NAME] == TOKEN
    assert discord["calls"][0]["headers"]["Authorization"] == f"Bot {TOKEN}"
    st = dc.load()
    assert st["code"] == out["code"] and st["app_id"] == "4242" and st["user_id"] == "" and st["channel_id"] == ""
    assert out["code"] in out["steps"]


def test_connect_refuses_a_bad_token(discord):
    discord["routes"][("GET", "/users/@me")] = Resp(401, {"message": "401: Unauthorized"})
    with pytest.raises(ValueError, match="didn't accept"):
        dc.connect("bad")
    assert dc.SECRET_NAME not in discord["kept"] and not dc.STATE.exists()


def dm(user, text, channel="555", **kw):
    return {"author": {"id": user}, "channel_id": channel, "content": text, **kw}


def sent_texts(discord):
    return [(c["url"].split("/channels/")[1].split("/")[0], c["json"]["content"]) for c in discord["calls"]
            if c.get("method") == "POST" and "/messages" in c["url"] and c.get("json")]


def test_the_right_code_links_once_and_strangers_are_refused(discord, fake_tgui):
    discord["kept"][dc.SECRET_NAME] = TOKEN
    dc.save({"bot": "b", "app_id": "1", "user_id": "", "channel_id": "", "code": "secret-code"})
    dc.on_message(dm("777", "link wrong-code", channel="900"))
    assert dc.load()["user_id"] == "" and sent_texts(discord) == [("900", dc.PRIVATE)]
    dc.on_message(dm("111", "link secret-code", channel="222"))
    st = dc.load()
    assert (st["user_id"], st["channel_id"], st["code"]) == ("111", "222", "")
    assert sent_texts(discord)[-1][0] == "222" and sent_texts(discord)[-1][1].startswith("Linked.")
    dc.on_message(dm("777", "/start secret-code", channel="900"))  # the code worked once
    assert dc.load()["user_id"] == "111" and sent_texts(discord)[-1] == ("900", dc.PRIVATE)
    assert fake_tgui == []  # strangers never reach Elakku


def test_bots_and_server_channels_are_ignored(discord, fake_tgui):
    linked(discord)
    dc.on_message({"author": {"id": "111", "bot": True}, "channel_id": "222", "content": "/swipe"})
    dc.on_message(dm("111", "/swipe", channel="333", guild_id="1"))
    assert fake_tgui == [] and sent_texts(discord) == []


def test_disconnect_forgets_everything(discord):
    linked(discord)
    dc.disconnect()
    assert dc.SECRET_NAME not in discord["kept"] and dc.load() == {} and not dc.linked()
    dc._stop.clear()


# --- events → tgui updates ------------------------------------------------------------------------------------------

def test_a_message_from_your_dm_goes_to_tgui_as_discord(discord, fake_tgui):
    linked(discord)
    dc.on_message(dm("111", " /swipe ", channel="222"))
    assert fake_tgui == [("handle", {"message": {"chat": {"id": "222"}, "text": "/swipe"}}, "discord")]
    assert tgui.VIA.get() is None


def test_a_button_tap_is_acknowledged_first_then_handled(discord, fake_tgui, monkeypatch):
    linked(discord)
    order = []
    monkeypatch.setattr(tgui, "handle", lambda u: order.append(("handle", u, tgui.VIA.get())))
    real = httpx.request

    def request(method, url, **kw):
        order.append((method, url.split("/api/v10")[1]))
        return real(method, url, **kw)
    monkeypatch.setattr(httpx, "request", request)
    dc.on_interaction({"id": "9001", "token": "itok", "type": 3, "channel_id": "222", "user": {"id": "111"},
                       "message": {"id": "333"}, "data": {"custom_id": "ok:5#2"}})
    assert order[0] == ("POST", "/interactions/9001/itok/callback")
    assert order[1] == ("PATCH", "/channels/222/messages/333")
    assert order[2] == ("handle", {"callback_query": {"id": "9001", "data": "ok:5",
                                                      "message": {"chat": {"id": "222"}, "message_id": "333"}}}, "discord")
    calls = [c for c in discord["calls"] if c.get("method")]
    assert calls[0]["json"] == {"type": 6} and calls[1]["json"] == {"components": []}


def test_a_strangers_tap_gets_a_private_note_only(discord, fake_tgui):
    linked(discord)
    dc.on_interaction({"id": "1", "token": "t", "type": 3, "channel_id": "9", "member": {"user": {"id": "777"}},
                       "message": {"id": "2"}, "data": {"custom_id": "ok:5"}})
    [ack] = [c for c in discord["calls"] if c.get("method")]
    assert ack["json"] == {"type": 4, "data": {"content": dc.PRIVATE, "flags": 64}}
    assert fake_tgui == []


def test_a_cv_sent_as_a_pdf_is_read(discord, fake_tgui, monkeypatch):
    linked(discord)
    from app import chat, firstrun
    got = {}
    monkeypatch.setattr(dc, "download", lambda url, limit=dc.FILE_MAX: got.setdefault("url", url) and b"%PDF-1.4")
    monkeypatch.setattr(firstrun, "import_cv", lambda data, suffix: got.update(data=data, suffix=suffix) or ({"name": "A"}, []))
    monkeypatch.setattr(tgui, "draft_message", lambda p, n: {"text": "draft " + p["name"]})
    monkeypatch.setattr(chat, "after_cv", lambda: [{"text": "next"}])
    dc.on_message(dm("111", "", channel="222", attachments=[{"filename": "My CV.PDF", "size": 1000,
                                                             "url": "https://cdn.discordapp.com/x.pdf"}]))
    assert got == {"url": "https://cdn.discordapp.com/x.pdf", "data": b"%PDF-1.4", "suffix": ".pdf"}
    assert [s[1] for s in fake_tgui] == [[{"text": "📥 Got it. Reading your CV… this takes up to a minute."}],
                                         [{"text": "draft A"}, {"text": "next"}]]
    assert all(s[0] == "send" and s[2] == "discord" for s in fake_tgui)


def test_a_cv_over_10_mb_is_refused_without_downloading(discord, fake_tgui, monkeypatch):
    linked(discord)
    monkeypatch.setattr(dc, "download", lambda *a, **k: pytest.fail("downloaded"))
    dc.on_message(dm("111", "", channel="222", attachments=[{"filename": "cv.pdf", "size": 11_000_000, "url": "u"}]))
    assert "over 10 MB" in fake_tgui[0][1][0]["text"]


# --- sending ----------------------------------------------------------------------------------------------------

def test_send_waits_when_rate_limited_and_tries_again(discord):
    linked(discord)
    discord["routes"][("POST", "/channels/222/messages")] = [Resp(429, {"retry_after": 1.5}), Resp(200, {"id": "1"})]
    assert dc.send([{"text": "hello"}]) == 1
    posts = [c for c in discord["calls"] if c.get("method") == "POST"]
    assert len(posts) == 2 and {"slept": 1.5} in discord["calls"]
    assert posts[1]["json"] == {"content": "hello", "allowed_mentions": {"parse": []}}
    assert posts[1]["headers"]["Authorization"] == f"Bot {TOKEN}"


def test_send_uploads_a_file_as_multipart(discord):
    linked(discord)
    dc.send([{"document": {"name": "cv.pdf", "data": b"%PDF"}, "text": "Your CV", "buttons": [[("✅ Approve", "ok:3")]]}])
    [post] = [c for c in discord["calls"] if c.get("method") == "POST"]
    body = json.loads(post["data"]["payload_json"])
    assert post["files"] == {"files[0]": ("cv.pdf", b"%PDF")}
    assert body["content"] == "Your CV" and body["attachments"] == [{"id": 0, "filename": "cv.pdf"}]
    assert body["components"][0]["components"][0]["custom_id"] == "ok:3"


def test_notify_only_when_linked(discord):
    assert dc.notify("Elakku: 3 new jobs", "Open /review") is False
    linked(discord)
    assert dc.notify("Elakku: 3 new jobs", "Open /review") is True
    assert sent_texts(discord) == [("222", "Elakku: 3 new jobs\nOpen /review")]


# --- the gateway's payloads -------------------------------------------------------------------------------------

def test_hello_identifies_and_heartbeats_have_jitter():
    state = dc.new_session()
    send, event, then = dc.react(state, {"op": 10, "d": {"heartbeat_interval": 41250}, "s": None, "t": None}, TOKEN)
    assert event is None and then == "" and state["interval"] == 41250
    assert send == [{"op": 2, "d": {"token": TOKEN, "intents": (1 << 12) | (1 << 15),
                                    "properties": {"os": send[0]["d"]["properties"]["os"], "browser": "elakku", "device": "elakku"}}}]
    assert dc.first_beat(41250, rand=lambda: 0.5) == pytest.approx(20.625)
    assert dc.heartbeat_payload(None) == {"op": 1, "d": None}


def test_ready_events_acks_and_resume():
    state = dc.new_session()
    dc.react(state, {"op": 0, "t": "READY", "s": 1, "d": {"session_id": "abc", "resume_gateway_url": "wss://resume.test",
                                                           "user": {"id": "42"}}}, TOKEN)
    assert (state["session_id"], state["resume_url"], state["seq"]) == ("abc", "wss://resume.test", 1)
    _, event, _ = dc.react(state, {"op": 0, "t": "MESSAGE_CREATE", "s": 2, "d": {"content": "hi"}}, TOKEN)
    assert event == ("MESSAGE_CREATE", {"content": "hi"}) and state["seq"] == 2
    state["acked"] = False
    dc.react(state, {"op": 11}, TOKEN)
    assert state["acked"] is True
    assert dc.react(state, {"op": 1, "d": None}, TOKEN)[0] == [{"op": 1, "d": 2}]
    assert dc.react(state, {"op": 7, "d": None}, TOKEN)[2] == "resume"
    send, _, _ = dc.react(state, {"op": 10, "d": {"heartbeat_interval": 1000}}, TOKEN)  # after reconnecting
    assert send == [{"op": 6, "d": {"token": TOKEN, "session_id": "abc", "seq": 2}}]
    assert dc.gateway_url("wss://gateway.discord.gg") == "wss://gateway.discord.gg/?v=10&encoding=json"


def test_invalid_session_and_close_codes():
    state = {**dc.new_session(), "session_id": "abc", "seq": 5, "resume_url": "wss://r"}
    assert dc.react(dict(state), {"op": 9, "d": True}, TOKEN)[2] == "resume"
    s = dict(state)
    assert dc.react(s, {"op": 9, "d": False}, TOKEN)[2] == "fresh" and s["session_id"] is None
    assert dc.react(s, {"op": 10, "d": {"heartbeat_interval": 1000}}, TOKEN)[0][0]["op"] == 2
    assert dc.after_close(dict(state), 4004) == "stop" and dc.after_close(dict(state), 4014) == "stop"
    s = dict(state)
    assert dc.after_close(s, 4009) == "fresh" and s["session_id"] is None
    assert dc.after_close(dict(state), 1006) == "resume" and dc.after_close(dict(state), None) == "resume"


def test_start_needs_a_token_and_not_online(discord, monkeypatch):
    monkeypatch.setattr(dc, "_started", False)
    assert dc.start() is False  # no token
    discord["kept"][dc.SECRET_NAME] = TOKEN
    monkeypatch.setattr(dc, "HOSTED", True)
    assert dc.start() is False
