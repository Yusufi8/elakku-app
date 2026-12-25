"""Forgot password, online: the server has no mail, so a one-time link goes to the person's own linked Telegram chat.
The page answers the same for every address, the link works once for 30 minutes, and only its hash is kept."""
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from tests.test_hosted import PASSWORD, app, signup  # noqa: F401  (the online version's test server)

from app import auth  # noqa: E402
from app.hosted import gateway, store  # noqa: E402

TOKEN = "123456789:" + "A" * 35
NEW = "a brand new password"


@pytest.fixture
def bot(monkeypatch):
    """The server's bot, with Telegram faked: what it sent, to which chat."""
    sent = []

    async def tg(method, wait=20, token="", **params):
        sent.append((method, params))
        return True
    monkeypatch.setattr(gateway, "tg", tg)
    monkeypatch.setitem(gateway.BOT, "token", TOKEN)
    monkeypatch.setattr(auth, "_failures", {})
    return sent


def account(email: str, chat: str = "") -> TestClient:
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), email)
    if chat:
        store.set_telegram_chat(store.by_email(email)["id"], chat)
    return c


def link_in(sent) -> str:
    method, params = sent[-1]
    assert method == "sendMessage"
    return params["text"].split("http://testserver")[1].split()[0]


def test_the_link_goes_only_to_the_linked_chat_and_signs_you_in(app, bot):  # noqa: F811
    me, laptop = account("reset@example.com", chat="4242"), TestClient(gateway.app)
    laptop.post("/login", data={"email": "reset@example.com", "password": PASSWORD}, follow_redirects=False)
    account("notg@example.com")
    c = TestClient(gateway.app)
    assert 'href="/forgot"' in c.get("/login").text
    assert '<form method="post" action="/forgot">' in c.get("/forgot").text
    asked = c.post("/forgot", data={"email": "Reset@Example.com"})
    assert asked.status_code == 200 and "If that account has Telegram linked, a link is on its way" in asked.text
    assert len(bot) == 1 and bot[0][1]["chat_id"] == "4242" and bot[0][1]["disable_web_page_preview"]
    path = link_in(bot)
    token = path.split("token=")[1]
    for other in ("notg@example.com", "nobody@example.com"):  # no Telegram, no account: the same answer, nothing sent
        assert c.post("/forgot", data={"email": other}).text == asked.text
    assert len(bot) == 1
    assert "write to" in asked.text.lower()  # accounts without Telegram still see who to write to
    with closing(sqlite3.connect(gateway.store.STORE_PATH)) as con:
        kept = [r[0] for r in con.execute("SELECT digest FROM resets")]
    assert kept and token not in kept  # only its hash

    assert 'name="token"' in c.get(path).text  # opening it changes nothing
    short = c.post("/reset", data={"token": token, "password": "short", "confirm": "short"})
    assert short.status_code == 400 and f"at least {gateway.MIN_PASSWORD}" in short.text
    assert "two passwords" in c.post("/reset", data={"token": token, "password": NEW, "confirm": NEW + "x"}).text
    done = c.post("/reset", data={"token": token, "password": NEW, "confirm": NEW}, follow_redirects=False)
    assert done.status_code == 303 and gateway.COOKIE in done.headers.get("set-cookie", "")
    assert c.get("/account").status_code == 200  # signed in here
    assert laptop.get("/account", follow_redirects=False).headers["location"].startswith("/login")  # signed out elsewhere
    assert me.get("/account", follow_redirects=False).status_code == 303
    login = TestClient(gateway.app)
    assert login.post("/login", data={"email": "reset@example.com", "password": PASSWORD}).status_code == 401
    assert login.post("/login", data={"email": "reset@example.com", "password": NEW}, follow_redirects=False).status_code == 303
    again = TestClient(gateway.app).post("/reset", data={"token": token, "password": "another one again", "confirm": "another one again"})
    assert again.status_code == 400 and "expired or was already used" in again.text  # works once


def test_links_expire_after_30_minutes_and_asking_again_doesnt_flood_the_chat(app, bot):  # noqa: F811
    account("late@example.com", chat="5151")
    c = TestClient(gateway.app)
    c.post("/forgot", data={"email": "late@example.com"})
    c.post("/forgot", data={"email": "late@example.com"})
    assert len(bot) == 1  # a second link within a minute isn't sent
    token = link_in(bot).split("token=")[1]
    with closing(sqlite3.connect(gateway.store.STORE_PATH)) as con, con:
        con.execute("UPDATE resets SET created = created - ?", (store.RESET_MINUTES * 60 + 1,))
    assert "expired or was already used" in c.get(f"/reset?token={token}").text
    r = c.post("/reset", data={"token": token, "password": NEW, "confirm": NEW})
    assert r.status_code == 400 and "expired" in r.text
    assert TestClient(gateway.app).post("/login", data={"email": "late@example.com", "password": PASSWORD},
                                        follow_redirects=False).status_code == 303  # the password stayed
    assert "expired" in c.get("/reset?token=made-up").text


def test_asking_is_limited_per_address_and_per_account(app, bot, monkeypatch):  # noqa: F811
    account("busy@example.com", chat="6161")
    addresses = iter(f"10.1.0.{i}" for i in range(200))
    monkeypatch.setattr(gateway, "client_ip", lambda request: next(addresses))  # a new address for every try
    c = TestClient(gateway.app)
    for _ in range(auth.MAX_FAILURES):
        assert c.post("/forgot", data={"email": "busy@example.com"}).status_code == 200
    assert c.post("/forgot", data={"email": "BUSY@example.com"}).status_code == 429
    monkeypatch.setattr(gateway, "client_ip", lambda request: "10.2.0.1")  # one address, many emails
    for i in range(auth.MAX_FAILURES):
        assert c.post("/forgot", data={"email": f"x{i}@example.com"}).status_code == 200
    r = c.post("/forgot", data={"email": "y@example.com"})
    assert r.status_code == 429 and "Too many requests" in r.text
    monkeypatch.setattr(gateway, "client_ip", lambda request: "10.3.0.1")
    assert c.post("/forgot", data={"email": "fresh@example.com"}).status_code == 200  # others aren't blocked


def test_without_a_bot_forgot_means_writing_to_the_operator(app, monkeypatch):  # noqa: F811
    monkeypatch.setitem(gateway.BOT, "token", "")
    page = TestClient(gateway.app).get("/forgot").text
    assert 'action="/forgot"' not in page and "Write to" in page
    assert "Write to" in TestClient(gateway.app).post("/forgot", data={"email": "a@example.com"}).text


# --- on the server's own machine (or the laptop copy): `reset-password`, no Telegram needed ---------------------

def test_the_operator_command_makes_a_link_that_sets_a_new_password(app, monkeypatch):  # noqa: F811
    from app.hosted.__main__ import reset_link
    monkeypatch.setattr(auth, "_failures", {})
    account("cli-reset@example.com")
    link, problem = reset_link("CLI-Reset@example.com", "http://127.0.0.1:8090/")
    assert not problem and "for cli-reset@example.com" in link and "http://127.0.0.1:8090/reset?token=" in link
    again, _ = reset_link("cli-reset@example.com", "http://127.0.0.1:8090")  # no one-minute wait for the operator
    first, second = (l.split("token=")[1].split()[0] for l in (link, again))
    assert store.reset_user(first) is None and store.reset_user(second)["email"] == "cli-reset@example.com"
    c = TestClient(gateway.app)
    r = c.post("/reset", data={"token": second, "password": NEW, "confirm": NEW}, follow_redirects=False)
    assert r.status_code == 303
    assert store.check_login("cli-reset@example.com", NEW)


def test_the_operator_command_says_which_accounts_there_are(app):  # noqa: F811
    from app.hosted.__main__ import reset_link
    account("cli-two@example.com")
    link, problem = reset_link("", "http://x")  # several accounts here: it asks which, and lists them
    assert not link and "Which account?" in problem and "cli-two@example.com" in problem
    link, problem = reset_link("nobody@example.com", "http://x")
    assert not link and "No account with email nobody@example.com" in problem


def test_the_laptop_copy_says_to_start_first(monkeypatch, capsys):
    from app import online_here
    monkeypatch.setattr(online_here, "_running", lambda: False)
    assert online_here.main(["--reset-password"]) == 1
    assert "Start Elakku first" in capsys.readouterr().out


def test_the_forgot_page_on_the_laptop_copy_tells_the_command(app, monkeypatch):  # noqa: F811
    monkeypatch.setenv("ELAKKU_SYNC_HOLDER", "laptop")
    assert "start.py reset-password" in TestClient(gateway.app).get("/forgot").text
    monkeypatch.delenv("ELAKKU_SYNC_HOLDER")
    assert "start.py reset-password" not in TestClient(gateway.app).get("/forgot").text


def test_the_laptop_copy_opens_its_own_link(monkeypatch, capsys, tmp_path):
    import os
    from app import online_here
    opened = []
    for name in ("ELAKKU_HOSTED_ROOT", "ELAKKU_RUN_DIR"):  # put back afterwards
        monkeypatch.setenv(name, os.environ.get(name, ""))
    monkeypatch.setattr(online_here, "_running", lambda: True)
    monkeypatch.setattr(online_here, "HOME", tmp_path)
    monkeypatch.setattr("app.hosted.__main__.reset_link", lambda email, base: (f"Open:\n\n  {base}/reset?token=abc\n", ""))
    monkeypatch.setattr("webbrowser.open", opened.append)
    assert online_here.main(["--reset-password", "x@example.com"]) == 0
    assert opened == ["http://127.0.0.1:8090/reset?token=abc"] and "not on the website's address" in capsys.readouterr().out


def test_a_laptop_copy_says_on_every_page_once_the_website_is_back(app, monkeypatch):  # noqa: F811
    from app.hosted import sync
    c = account("banner@example.com")
    assert "This copy no longer saves" not in c.get("/jobs").text
    monkeypatch.setattr(sync, "HOLDER", "laptop")
    monkeypatch.setitem(sync._state, "blocked", sync.MAIN)
    page = c.get("/jobs").text
    assert "This copy no longer saves: the website is back" in page and "use the website" in page
    monkeypatch.setitem(sync._state, "blocked", "github")
    assert "github saved newer data" in c.get("/jobs").text
    monkeypatch.setattr(sync, "HOLDER", sync.MAIN)  # the server itself never shows it
    assert "This copy no longer saves" not in c.get("/jobs").text
