"""When the website (the main server) is back, the online copy on the owner's laptop steps back by itself:
it stops saving, gives Telegram and the hourly checks back, and won't start again (decision 120)."""
import asyncio
import os

import pytest

from tests.test_hosted import app  # noqa: F401  (sets up the throwaway online data folder first)
from app import online_here
from app.hosted import gateway, sync

WEBSITE = "https://elakku.example"


class Answer:
    def __init__(self, status, body):
        self.status_code, self.body = status, body

    def json(self):
        if isinstance(self.body, str):
            raise ValueError("not JSON")
        return self.body


@pytest.fixture
def laptop(monkeypatch):
    monkeypatch.setattr(sync, "HOLDER", "laptop")
    monkeypatch.setattr(sync, "SERVER_URL", WEBSITE)
    monkeypatch.setattr(sync, "_state", {"signature": None, "squashed": ""})
    return sync._state


def answers(*replies):
    asked = []

    def get(url, **kw):
        asked.append(url)
        reply = replies[min(len(asked), len(replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply
    return get, asked


def test_the_website_counts_as_back_only_when_it_answers_as_the_main_server(laptop):
    up = Answer(200, {"ok": True, "holder": "server"})
    get, asked = answers(up)
    assert sync.server_is_up(get=get) and asked == [WEBSITE + "/healthz"]
    assert sync.server_is_up(get=answers(Answer(200, {"ok": True}))[0])  # a version from before "holder"
    assert not sync.server_is_up(get=answers(Answer(200, {"ok": True, "holder": "laptop"}))[0])  # another laptop copy
    assert not sync.server_is_up(get=answers(Answer(503, "<title>Service Suspended</title>"))[0])  # Render today
    assert not sync.server_is_up(get=answers(Answer(404, "Netlify's page"))[0])
    assert not sync.server_is_up(get=answers(OSError("no internet"))[0])


def test_the_main_server_and_a_copy_without_an_address_never_ask(laptop, monkeypatch):
    get, asked = answers(Answer(200, {"ok": True}))
    monkeypatch.setattr(sync, "SERVER_URL", "")
    assert not sync.server_is_up(get=get) and not sync.server_back(0, get=get)
    monkeypatch.setattr(sync, "SERVER_URL", WEBSITE)
    monkeypatch.setattr(sync, "HOLDER", sync.MAIN)
    assert not sync.server_is_up(get=get) and not sync.server_back(0, get=get)
    assert asked == []


def test_the_laptop_copy_steps_back_once_the_website_answers(laptop):
    laptop["handed_over"] = 1.0  # even while it waited for GitHub's search
    get, asked = answers(Answer(503, "suspended"), Answer(200, {"ok": True, "holder": "server"}))
    assert not sync.server_back(get=get) and sync.blocked() == ""
    assert not sync.server_back(get=get) and len(asked) == 1  # asked at most every 10 minutes
    assert sync.server_back(0, get=get) and len(asked) == 2
    assert sync.blocked() == sync.MAIN and not sync.paused()
    assert sync.server_back(get=get) and len(asked) == 2  # known now: not asked again
    assert not gateway.acts_here()  # no more replies checks or Telegram cards from here
    assert "the website is back" in gateway.taken_over_notice()
    assert sync.save() is None  # and nothing saved over the website's data


def test_the_laptop_copy_acts_while_nobody_else_writes(laptop):
    assert gateway.acts_here()
    laptop["blocked"] = "github"
    assert not gateway.acts_here()


def run_telegram(monkeypatch, updates_error):
    called = []

    async def tg(method, **kw):
        called.append(method)
        if method == "getUpdates":
            if updates_error:
                raise ValueError(updates_error)
            return []
        return {"username": "elakku_test_bot"}
    monkeypatch.setattr(gateway, "tg", tg)
    monkeypatch.delenv("ELAKKU_TAKE_BOT", raising=False)

    async def go():
        await asyncio.wait_for(gateway.telegram_loop(), 5)
    asyncio.run(go())
    return called


def test_telegram_is_left_to_the_website_once_it_is_back(laptop, monkeypatch):
    laptop["blocked"] = sync.MAIN
    assert run_telegram(monkeypatch, None) == []  # not even one getUpdates


def test_the_website_setting_its_webhook_makes_the_laptop_copy_stop_asking(laptop, monkeypatch):
    """Render sets its webhook when it starts; the laptop copy's next getUpdates is refused. It asks the website
    straight away and, once it answers, stops (instead of trying every 30 seconds for ever)."""
    monkeypatch.setattr(sync, "server_is_up", lambda **kw: True)
    called = run_telegram(monkeypatch, "Conflict: can't use getUpdates method while webhook is active; "
                                       "use deleteWebhook to delete the webhook first")
    assert called.count("getUpdates") == 1 and sync.blocked() == sync.MAIN


def test_the_laptop_copy_wont_start_while_the_website_is_back(monkeypatch, tmp_path):
    monkeypatch.setattr(os, "environ", os.environ.copy())  # prepare() sets the copy's settings in the environment
    monkeypatch.setattr(sync, "SERVER_URL", "")
    monkeypatch.setattr(online_here, "HOME", tmp_path / "here")
    monkeypatch.setattr(online_here, "_running", lambda: False)
    monkeypatch.setattr(online_here, "_settings", lambda: ({}, False))
    monkeypatch.setenv("ELAKKU_SERVER_URL", WEBSITE)
    monkeypatch.setattr(sync, "remote", lambda: object())
    monkeypatch.setattr(sync, "held_by_other", lambda r=None: "")  # its lease ran out while it slept
    monkeypatch.setattr(sync, "server_is_up", lambda **kw: True)
    with pytest.raises(SystemExit) as stop:
        online_here.prepare()
    assert "The website is back (https://elakku.example)" in str(stop.value.code)
    assert not (tmp_path / "here").exists()  # nothing moved or restored
    assert sync.SERVER_URL == WEBSITE and os.environ["ELAKKU_SERVER_URL"] == WEBSITE  # the copy's server sees it too


def test_the_website_address_comes_from_the_setting_then_the_helper_then_the_public_address(monkeypatch):
    from app import worker
    monkeypatch.delenv("ELAKKU_SERVER_URL", raising=False)
    monkeypatch.setenv("ELAKKU_PUBLIC_URL", "https://front.example/")
    monkeypatch.setattr(worker, "load", lambda: {"url": "https://elakku.onrender.example"})
    assert online_here.server_url() == "https://elakku.onrender.example"
    monkeypatch.setattr(worker, "load", lambda: {})
    assert online_here.server_url() == "https://front.example"
    monkeypatch.setenv("ELAKKU_PUBLIC_URL", "http://127.0.0.1:8090")  # the laptop's own address is no website
    assert online_here.server_url() == ""
    monkeypatch.setenv("ELAKKU_SERVER_URL", "https://set.example")
    assert online_here.server_url() == "https://set.example"
