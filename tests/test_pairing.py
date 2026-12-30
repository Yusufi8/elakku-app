"""Connecting the laptop to the online Elakku with no key to copy, and the laptop handing its Telegram bot over so
Telegram works when the laptop is off."""
import os

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.test_hosted import app, signup  # noqa: F401  (the online version's test server)

from app import telegram, worker  # noqa: E402
from app.hosted import gateway, store  # noqa: E402

TOKEN = "123456789:" + "A" * 35


def laptop_to(client, monkeypatch):
    """The laptop's requests go to the test server; its keyring is a dict."""
    kept = {}
    for mod in (worker, telegram):
        monkeypatch.setattr(mod, "set_secret", lambda k, v: kept.__setitem__(k, v), raising=False)
        monkeypatch.setattr(mod, "get_secret", lambda k: kept.get(k), raising=False)
        monkeypatch.setattr(mod, "delete_secret", lambda k: kept.pop(k, None), raising=False)
    path = lambda url: url.replace("https://online.test", "")

    def post(url, json=None, headers=None, timeout=None):
        return client.post(path(url), json=json, headers=headers or {})

    def get(url, headers=None, timeout=None):
        return client.get(path(url), headers=headers or {}, follow_redirects=False)
    monkeypatch.setattr(httpx, "post", post)
    monkeypatch.setattr(httpx, "get", get)
    monkeypatch.setattr(worker, "watch", lambda: None)
    monkeypatch.setattr(worker, "start", lambda: None)
    return kept


@pytest.fixture
def fake_telegram(monkeypatch):
    sent = []

    async def tg(method, wait=20, token="", **params):
        if (token or gateway.BOT["token"]) != TOKEN:
            raise ValueError("Unauthorized")
        sent.append((method, params))
        return {"username": "test_bot"} if method == "getMe" else True
    monkeypatch.setattr(gateway, "tg", tg)
    monkeypatch.setattr(gateway, "PUBLIC_URL", "https://online.test")  # the webhook, not a polling loop
    yield sent
    gateway.BOT.update(token="", username="")
    os.environ.pop("ELAKKU_TELEGRAM_TOKEN", None)
    gateway.TELEGRAM_FILE.unlink(missing_ok=True)


def test_a_laptop_connects_when_you_press_connect(app, monkeypatch):  # noqa: F811
    phone = TestClient(gateway.app)
    signup(phone, store.create_invite(), "pair@example.com")
    ext = phone.post("/account/extension-key", data={"action": "new"}).text.split('id="key">')[1].split("<")[0]
    kept = laptop_to(TestClient(gateway.app), monkeypatch)
    monkeypatch.setattr(worker, "SETTINGS", worker.DATA_DIR / "pair-test.json")
    page = worker.pair_start("https://online.test")
    code = page.split("code=")[1]
    assert worker.pair_claim() == "waiting"
    assert TestClient(gateway.app).get(f"/pair?code={code}", follow_redirects=False).status_code == 303  # sign in first
    back = "http://127.0.0.1:8000/connections/online/claim"
    r = phone.get(f"/pair?code={code}&back={back}")
    assert "Connect your laptop" in r.text and "pair@example.com" in r.text
    assert "evil.example" not in phone.get(f"/pair?code={code}&back=https://evil.example/x").text  # only your laptop
    r = phone.post("/pair", data={"code": code, "back": back})
    assert "Connected" in r.text and back in r.text
    monkeypatch.setattr(telegram, "token", lambda: "")  # this laptop has no bot
    assert worker.pair_claim() == "Connected to the online Elakku."
    key = kept[worker.SECRET]
    hdr = {"authorization": f"Bearer {key}", "x-elakku-extension": "1"}
    robot = TestClient(gateway.app)
    assert robot.get("/api/ping", headers=hdr).json()["ok"]
    assert robot.get("/api/ping", headers={**hdr, "authorization": f"Bearer {ext}"}).json()["ok"]  # the extension's key still works
    assert worker.load()["url"] == "https://online.test" and "pair" not in worker.load()
    assert TestClient(gateway.app).post("/pair/claim", json={"code": code, "secret": "x"}).status_code == 404  # used once
    assert "expired" in phone.get(f"/pair?code={code}").text
    phone.post("/account/extension-key", data={"action": "laptop-remove"})
    assert robot.get("/api/ping", headers=hdr, follow_redirects=False).status_code == 303


def test_a_connection_request_needs_its_own_secret(app):  # noqa: F811
    code, secret = store.new_pair()
    uid = store.by_email("pair@example.com")["id"] if store.by_email("pair@example.com") else 1
    assert store.approve_pair(code, uid)
    assert not store.approve_pair(code, uid)  # once
    assert store.claim_pair(code, "wrong") is None
    assert store.claim_pair(code, secret).startswith("jp_")


def test_the_laptop_hands_its_bot_to_the_online_elakku(app, monkeypatch, fake_telegram):  # noqa: F811
    owner = next(u for u in store.users() if store.is_owner(u))
    owner_key = "jp_" + "o" * 30
    import sqlite3
    with sqlite3.connect(store.STORE_PATH) as con:
        con.execute("UPDATE users SET device_key = ? WHERE id = ?", (store._digest(owner_key), owner["id"]))
    other = TestClient(gateway.app)
    signup(other, store.create_invite(), "notowner@example.com")
    other_key = other.post("/account/extension-key", data={"action": "new"}).text.split('id="key">')[1].split("<")[0]
    robot = TestClient(gateway.app)
    adopt = lambda key, token=TOKEN, chat="4242": robot.post("/api/telegram/adopt", json={"token": token, "chat": chat},
                                                             headers={"authorization": f"Bearer {key}"})
    assert adopt(other_key).status_code == 403  # only whoever runs the server gives it a bot
    assert adopt(owner_key, token="999999:" + "B" * 35).status_code == 400  # Telegram refuses it
    r = adopt(owner_key)
    assert r.status_code == 200 and r.json()["bot"] == "test_bot"
    assert gateway.BOT["token"] == TOKEN and gateway.TELEGRAM_FILE.read_text() == TOKEN
    assert os.environ["ELAKKU_TELEGRAM_TOKEN"] == TOKEN  # workspaces started from now on can send
    assert store.by_telegram_chat("4242")["id"] == owner["id"]
    methods = [m for m, _ in fake_telegram]
    assert {"getMe", "setWebhook", "sendMessage"} <= set(methods)
    assert adopt(other_key, token="888888:" + "C" * 35).status_code in (400, 409)  # never replaces the server's bot
    assert gateway.BOT["token"] == TOKEN
    assert adopt(owner_key, chat="not-a-chat").status_code == 400


def test_the_laptop_side_sends_its_bot_and_chat(monkeypatch, tmp_path):
    asked = {}

    class R:
        status_code = 200

        def json(self):
            return {"ok": True, "bot": "yk_bot"}
    monkeypatch.setattr(telegram, "SETTINGS", tmp_path / "connections.json")
    telegram.save({"bot": "yk_bot", "chat_id": "4242"})
    monkeypatch.setattr(telegram, "token", lambda: TOKEN)
    monkeypatch.setattr(httpx, "post", lambda url, **kw: asked.update(url=url, **kw) or R())
    assert telegram.hand_over("https://online.test", "jp_key") == "yk_bot"
    assert asked["url"] == "https://online.test/api/telegram/adopt" and asked["json"] == {"token": TOKEN, "chat": "4242"}
    assert telegram.load()["online"] == "https://online.test" and telegram.load()["chat_id"] == "4242"


def test_render_gives_the_public_address(monkeypatch):
    import importlib
    from app.hosted import config
    monkeypatch.delenv("ELAKKU_PUBLIC_URL", raising=False)
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://x.onrender.com/")
    try:
        assert importlib.reload(config).PUBLIC_URL == "https://x.onrender.com"
        assert os.environ["ELAKKU_PUBLIC_URL"] == "https://x.onrender.com"
    finally:
        monkeypatch.delenv("RENDER_EXTERNAL_URL")
        monkeypatch.setenv("ELAKKU_PUBLIC_URL", "")
        importlib.reload(config)


def test_only_one_copy_on_a_computer_answers_the_bot(monkeypatch):
    import fcntl
    import hashlib
    import tempfile
    from pathlib import Path
    tok = "555:" + "Z" * 35
    path = Path(tempfile.gettempdir()) / f"elakku-telegram-{hashlib.sha256(tok.encode()).hexdigest()[:12]}.lock"
    other = open(path, "w")
    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)  # another Elakku already answers this bot
    try:
        assert not telegram._only_copy(tok)
    finally:
        other.close()
    assert telegram._only_copy(tok)  # once it stops, this one takes over


def test_plain_http_only_to_this_computer():
    """Decision 132: https, or plain http to this computer itself (the laptop copy, the smoke test); never elsewhere."""
    for url in ("https://my-elakku.onrender.com", "http://127.0.0.1:8090", "http://localhost:8093", "http://[::1]:8090"):
        assert worker.address_ok(url), url
    for url in ("http://my-elakku.onrender.com", "http://127.0.0.1.evil.example", "http://127.0.0.1@evil.example/",
                "ftp://127.0.0.1", "127.0.0.1:8090"):
        assert not worker.address_ok(url), url
    with pytest.raises(ValueError, match="https://"):
        worker.pair_start("http://elakku.example")


def test_a_keyring_that_keeps_nothing_counts_as_none(monkeypatch, tmp_path):
    """Found 30 Dec by the smoke test: with the null keyring a "saved" key was silently lost; now the file is used."""
    import keyring
    from keyring.backends.null import Keyring as NullKeyring
    from app.connectors import secrets
    monkeypatch.setattr(secrets, "HOSTED", False)
    monkeypatch.setattr(secrets, "FALLBACK", tmp_path / "secrets.json")
    monkeypatch.setattr(keyring, "get_keyring", lambda: NullKeyring())
    secrets._CACHE.clear()
    secrets.set_secret("smoke_test_key", "kept")
    secrets._CACHE.clear()
    assert secrets.get_secret("smoke_test_key") == "kept" and (tmp_path / "secrets.json").exists()
    assert "file" in secrets.backend_name()
