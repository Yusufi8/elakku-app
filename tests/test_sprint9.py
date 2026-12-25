"""Sprint 9: the always-on relay (set up in your Cloudflare account, the bot's feed with failover), the free plan's meter,
the laptop copy following newer data, the quick start in Telegram, the swipe deck, the board, the free AI chain's
cache and recommendation, and Discord as another chat app. No real request leaves a test."""
import json
from datetime import date, timedelta
from types import SimpleNamespace

import httpx
import pytest

from app import relay


@pytest.fixture
def cfg_path(tmp_path, monkeypatch):
    monkeypatch.setattr(relay, "CONFIG", tmp_path / "relay.json")
    return tmp_path / "relay.json"


CFG = {"url": "https://elakku-relay.me.workers.dev", "key": "k" * 20, "tg_secret": "s" * 20, "on": True}


# --- the relay client -------------------------------------------------------------------------------------------

class FakeHTTP:
    """Answers for the relay and Telegram by URL; records every call."""

    def __init__(self):
        self.calls, self.relay_up, self.queue = [], True, []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append(("GET", url, params, headers))
        if not self.relay_up:
            raise httpx.ConnectError("down")
        if url.endswith("/health"):
            return httpx.Response(200, json={"ok": True, "version": 1})
        if url.endswith("/pull"):
            assert headers["Authorization"] == "Bearer " + CFG["key"]
            got, self.queue = self.queue, []
            return httpx.Response(200, json={"updates": got, "now": 1}, request=httpx.Request("GET", url))
        raise AssertionError(url)

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append(("POST", url, json, headers))
        if "api.telegram.org" in url:
            method = url.rsplit("/", 1)[1]
            result = [{"update_id": 7, "message": {"text": "hi"}}] if method == "getUpdates" else True
            return httpx.Response(200, json={"ok": True, "result": result})
        if not self.relay_up:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"ok": True}, request=httpx.Request("POST", url))

    def put(self, url, json=None, headers=None, timeout=None):
        self.calls.append(("PUT", url, json, headers))
        return httpx.Response(200, json={"ok": True}, request=httpx.Request("PUT", url))

    def methods(self):
        return [c[1].rsplit("/", 1)[1] for c in self.calls if "api.telegram.org" in c[1]]


@pytest.fixture
def http(monkeypatch):
    fake = FakeHTTP()
    for name in ("get", "post", "put"):
        monkeypatch.setattr(relay.httpx, name, getattr(fake, name))
    return fake


def test_settings_are_kept_private_and_never_shown(cfg_path, http):
    relay.save(CFG)
    assert relay.configured() and oct(cfg_path.stat().st_mode)[-3:] == "600"
    st = relay.status()
    assert st == {"on": True, "url": CFG["url"], "at": "", "ok": True} and "key" not in st
    relay.forget()
    assert not relay.configured() and relay.app_url() == ""


def test_the_feed_pulls_from_the_relay_and_acknowledges(cfg_path, http):
    http.queue = [{"update_id": 5, "message": {"text": "/review"}},
                  {"update_id": -17, "elakku_swipe": {"job_id": 12, "action": "yes", "chat_id": 99}}]
    feed = relay.Feed("TOKEN", CFG)
    got = feed.updates()
    assert got[0]["message"]["text"] == "/review"
    assert got[1]["callback_query"]["data"] == "cv:12" and got[1]["callback_query"]["message"]["chat"]["id"] == 99
    feed.done(got)
    ack = [c for c in http.calls if c[1].endswith("/ack")][0]
    assert ack[2] == {"ids": [5, -17]}
    assert feed.wait() == 2  # just busy: ask again soon


def test_a_swipe_becomes_the_tap_it_stands_for():
    sw = lambda a, j=3: relay.swipe_update({"update_id": -1, "elakku_swipe": {"job_id": j, "action": a, "chat_id": 1}})
    assert [sw(a)["callback_query"]["data"] for a in ("yes", "later", "no")] == ["cv:3", "lt:3", "no:3"]
    assert sw("maybe") == {} and sw("yes", "x") == {}


def test_when_the_relay_is_down_the_bot_is_asked_directly_and_handed_back_later(cfg_path, http):
    now = [1000.0]
    feed = relay.Feed("TOKEN", CFG, clock=lambda: now[0])
    http.relay_up = False
    assert feed.updates() == [] and feed.mode == "relay"  # a blip: keep waiting
    now[0] += relay.DOWN_AFTER
    feed.updates()
    assert feed.mode == "poll" and "deleteWebhook" in http.methods()
    assert feed.updates() == [{"update_id": 7, "message": {"text": "hi"}}] and feed.offset == 8  # Telegram itself
    http.relay_up = True
    now[0] += relay.RETRY_EVERY
    feed.updates()
    assert feed.mode == "relay" and http.methods()[-1] == "setWebhook"
    hook = [c for c in http.calls if c[1].endswith("/setWebhook")][-1][2]
    assert hook["url"] == CFG["url"] + "/tg" and hook["secret_token"] == CFG["tg_secret"]


def test_the_deck_goes_to_the_relay_only_when_set_up(cfg_path, http):
    assert relay.push_deck([{"id": 1}]) is False
    relay.save(CFG)
    assert relay.push_deck([{"id": 1, "title": "Odoo Developer"}])
    put = [c for c in http.calls if c[0] == "PUT"][0]
    assert put[1] == CFG["url"] + "/deck" and put[2]["cards"][0]["title"] == "Odoo Developer"


class FakeCloudflare:
    def __init__(self, sub="me"):
        self.calls, self.sub = [], sub

    def __call__(self, method, url, headers=None, timeout=None, **kw):
        path = url.split("/client/v4")[1]
        self.calls.append((method, path, kw))
        assert headers["Authorization"] == "Bearer CFTOKEN"
        ok = lambda result: httpx.Response(200, json={"success": True, "result": result})
        if path == "/accounts":
            return ok([{"id": "acc1"}])
        if path.endswith("/d1/database") and method == "GET":
            return ok([])
        if path.endswith("/d1/database") and method == "POST":
            return ok({"uuid": "db-1"})
        if path.endswith("/workers/subdomain") and method == "GET":
            return ok({"subdomain": self.sub} if self.sub else {})
        if path.endswith("/workers/subdomain") and method == "PUT":
            return ok({"subdomain": kw["json"]["subdomain"]})
        return ok({})


def test_deploy_creates_the_database_and_worker_and_points_the_bot(cfg_path, http, monkeypatch):
    cf = FakeCloudflare()
    monkeypatch.setattr(relay.httpx, "request", cf)
    cfg = relay.deploy("CFTOKEN", "BOT", "4242")
    assert cfg["url"] == "https://elakku-relay.me.workers.dev" and json.loads(cfg_path.read_text())["db"] == "db-1"
    upload = next(c for c in cf.calls if c[0] == "PUT" and c[1].endswith("/scripts/elakku-relay"))
    files = upload[2]["files"]
    assert set(files) == {"metadata", "worker.js", "core.js", "miniapp.html"}
    meta = json.loads(files["metadata"][1])
    names = {b["name"]: b for b in meta["bindings"]}
    assert names["DB"]["id"] == "db-1" and names["BOT_TOKEN"]["text"] == "BOT" and names["OWNER_ID"]["text"] == "4242"
    assert names["RELAY_KEY"]["type"] == "secret_text" and meta["main_module"] == "worker.js"
    assert any(c[1].endswith("/schedules") for c in cf.calls)
    assert "setWebhook" in http.methods()
    first_key = cfg["key"]
    assert relay.deploy("CFTOKEN", "BOT", "4242")["key"] == first_key  # a second setup keeps the same key


def test_deploy_explains_a_token_without_the_right_permissions(cfg_path, monkeypatch):
    monkeypatch.setattr(relay.httpx, "request", lambda *a, **k: httpx.Response(
        403, json={"success": False, "errors": [{"message": "Authentication error"}]}))
    with pytest.raises(ValueError, match="D1: Edit"):
        relay.deploy("CFTOKEN", "BOT")


def test_a_new_cloudflare_account_gets_a_workers_dev_name(cfg_path, http, monkeypatch):
    cf = FakeCloudflare(sub="")
    monkeypatch.setattr(relay.httpx, "request", cf)
    assert relay.deploy("CFTOKEN", "BOT")["url"].startswith("https://elakku-relay.elakku-")


# --- the free plan's meter --------------------------------------------------------------------------------------

def test_the_meter_counts_slows_and_warns_once(tmp_path, monkeypatch):
    from app.hosted import budget
    monkeypatch.setattr(budget, "PATH", tmp_path / "budget.json")
    monkeypatch.setattr(budget, "_mem", {})
    monkeypatch.setenv("ELAKKU_BUDGET", "1")
    budget.tick(60 * 100)
    assert budget.usage()["hours"] == 100 and not budget.slow() and budget.should_warn() == ""
    budget.sent(int(4.1e9))  # 82% of 5 GB
    assert budget.slow() and "82%" in budget.should_warn()
    assert budget.should_warn() == ""  # once a month
    budget.save()
    assert json.loads((tmp_path / "budget.json").read_text())["warned"] is True
    monkeypatch.delenv("ELAKKU_BUDGET")
    assert budget.level() == 0.0  # not on Render: not counted


# --- the laptop copy follows newer data -------------------------------------------------------------------------

def test_the_laptop_copy_follows_newer_data_only_when_nothing_is_unsaved(monkeypatch):
    from app.hosted import sync
    monkeypatch.setattr(sync, "HOLDER", "laptop")
    monkeypatch.setattr(sync, "enabled", lambda: True)
    monkeypatch.setattr(sync, "remote", lambda: object())
    monkeypatch.setattr(sync, "held_by_other", lambda r: "")
    monkeypatch.setattr(sync, "signature", lambda: ("same",))
    monkeypatch.setattr(sync, "_state", {"signature": ("same",), "blocked": "github"})
    assert sync.can_follow()
    sync._state["signature"] = ("older",)
    assert not sync.can_follow()  # changes here would be lost
    sync._state.update(signature=("same",), blocked=sync.MAIN)
    assert not sync.can_follow()  # the server is back: use the website
    sync._state["blocked"] = "github"
    monkeypatch.setattr(sync, "held_by_other", lambda r: "github")
    assert not sync.can_follow()  # still writing


# --- Telegram: quick start, swipe deck, board -------------------------------------------------------------------

def test_one_sentence_gives_the_jobs_and_the_places():
    from app.chat import parse_wish
    assert parse_wish("Odoo Developer or ERP Consultant in Chennai, or remote") == \
        {"roles": "Odoo Developer\nERP Consultant", "places": "Chennai\nRemote"}
    assert parse_wish("data analyst in Dubai and Germany") == {"roles": "Data analyst", "places": "Dubai\nGermany"}
    assert parse_wish("Research and Development engineer in Pune")["roles"] == "Research and Development engineer"
    assert parse_wish("Python developer") == {"roles": "Python developer"}


@pytest.fixture
def chat_state(tmp_path, monkeypatch):
    from app import tgui
    monkeypatch.setattr(tgui, "STATE", tmp_path / "state.json")


def test_the_quick_start_asks_for_the_cv_then_one_sentence(chat_state, monkeypatch):
    from app import chat
    saved = {}
    monkeypatch.setattr(chat, "_setup_finish", lambda db=None, stopped=False: saved.update(chat._state()["_setup_answers"]) or [{"text": "✅"}])
    first = chat.quick_start()
    assert "Send me your CV" in first[0]["text"]
    asked = chat.setup_answer("skip")
    assert "which job, and where" in asked[-1]["text"]
    assert "job title" in chat.setup_answer("Chennai")[0]["text"]  # a place alone isn't enough
    assert chat.setup_answer("Odoo Developer in Chennai") == [{"text": "✅"}]
    assert saved == {"roles": "Odoo Developer", "places": "Chennai"}


def job(**kw):
    base = dict(id=4, title="Odoo Developer", company="Acme", location="Chennai, India", salary_text="₹8–12 LPA",
                score=82, apply_url="https://acme.in/jobs/4", job_url="", repost_count=0, verify_state="active",
                posted_date=date.today(), score_json=json.dumps({"matching_skills": ["Python", "Odoo"],
                                                                 "missing_required": ["POS"],
                                                                 "extracted": {"required_skills": ["Python", "Odoo", "POS"]}}),
                cv_versions=[], follow_up_date=None)
    return SimpleNamespace(**{**base, **kw})


def test_flags_warn_about_reposted_closed_and_old_posts():
    from app.tgui import flags
    assert flags(job()) == []
    got = flags(job(repost_count=3, verify_state="expired", posted_date=date.today() - timedelta(days=45)))
    assert got[0].startswith("reposted 3×") and "may be closed" in got and "posted 45 days ago" in got


def test_the_deck_has_job_facts_and_the_fit(monkeypatch):
    from app import swipe, tgui
    monkeypatch.setattr(swipe, "deck", lambda jobs, profile, size=10: [{"job": job()}])
    monkeypatch.setattr(tgui, "_profile", lambda: {})
    import app.chat
    monkeypatch.setattr(app.chat, "hidden", lambda j: False)
    db = SimpleNamespace(query=lambda m: SimpleNamespace(all=lambda: []))
    (card,) = tgui.deck_cards(db)
    assert card == {"id": 4, "title": "Odoo Developer", "company": "Acme", "place": "Chennai", "pay": "₹8–12 LPA",
                    "score": 82, "fit": "You have 2 of the 3 skills they ask for; missing POS", "flags": [],
                    "url": "https://acme.in/jobs/4"}


def test_swipe_opens_the_deck_inside_telegram_when_the_relay_is_on(cfg_path, http, chat_state, monkeypatch):
    from app import tgui
    monkeypatch.setattr(tgui, "deck_cards", lambda db, size=10: [{"id": 4}])
    monkeypatch.setattr(tgui, "next_card", lambda db: [{"text": "one card"}])
    monkeypatch.setattr(tgui, "chat_id", lambda: "99")
    assert tgui.swipe_open(None) == [{"text": "one card"}]  # no relay: one at a time
    relay.save({**CFG, "owner_id": "99"})
    (m,) = tgui.swipe_open(None)
    assert m["buttons"][0][0][1] == "webapp:" + CFG["url"] + "/app"
    assert tgui._markup(m)["inline_keyboard"][0][0] == {"text": "🃏 Swipe today's jobs", "web_app": {"url": CFG["url"] + "/app"}}
    relay.save({**CFG, "owner_id": "12345"})
    assert tgui.swipe_open(None) == [{"text": "one card"}]  # another person's relay deck isn't touched


def test_the_board_counts_each_stage(monkeypatch):
    from app import display, tgui
    applied = job(title="Odoo Developer", follow_up_date=date(2027, 1, 5))
    monkeypatch.setattr(display, "board", lambda jobs: {
        "saved": {"label": "Saved", "jobs": []}, "applied": {"label": "Applied", "jobs": [applied]},
        "interview": {"label": "Interview", "jobs": []}, "offer": {"label": "Offer", "jobs": []},
        "closed": {"label": "Closed", "jobs": []}})
    db = SimpleNamespace(query=lambda m: SimpleNamespace(all=lambda: []))
    (m,) = tgui.board(db)
    assert "Applied 1" in m["text"] and "follow up 05 Jan" in m["text"]


# --- the free AI chain ------------------------------------------------------------------------------------------

def test_the_same_question_is_answered_from_the_cache(monkeypatch):
    from app import ai
    asked = []
    monkeypatch.setattr(ai, "_ask_chain", lambda s, u, t, m: asked.append(u) or {"answer": len(asked)})
    assert ai.ask_json("sys", "q1") == {"answer": 1}
    assert ai.ask_json("sys", "q1") == {"answer": 1} and asked == ["q1"]
    assert ai.ask_json("sys", "q2") == {"answer": 2}


def test_openrouter_uses_only_its_free_models():
    from app import ai
    names = ["openai/gpt-5", "meta-llama/llama-3.3-70b-instruct:free", "qwen/qwen3-32b:free", "meta-llama/llama-3.3-70b-instruct"]
    assert ai.pick_model("openrouter", names) == "meta-llama/llama-3.3-70b-instruct:free"
    with pytest.raises(ValueError):
        ai.pick_model("openrouter", ["openai/gpt-5"])
    assert ai.pick_model("groq", ["llama-3.3-70b-versatile", "whisper-large"]) == "llama-3.3-70b-versatile"


def test_the_recommendation_follows_the_computers_memory(monkeypatch):
    from app import ai
    monkeypatch.setattr(ai, "_ollama_status", lambda: {"available": False})
    monkeypatch.setattr(ai.os, "sysconf", lambda name: {"SC_PAGE_SIZE": 4096, "SC_PHYS_PAGES": 4 * 2**30 // 4096}[name])
    assert "free key" in ai.recommend()["advice"]
    monkeypatch.setattr(ai.os, "sysconf", lambda name: {"SC_PAGE_SIZE": 4096, "SC_PHYS_PAGES": 16 * 2**30 // 4096}[name])
    assert "local AI" in ai.recommend()["advice"] and ai.recommend()["memory_gb"] == 16


# --- Discord as another chat app ---------------------------------------------------------------------------------

def test_answers_in_discord_go_back_to_discord_only(monkeypatch):
    from app import discord_bot, telegram, tgui, whatsapp
    sent = []
    monkeypatch.setattr(discord_bot, "send", lambda m, channel="": sent.append(("discord", m)) or 1)
    monkeypatch.setattr(whatsapp, "send", lambda m: sent.append(("whatsapp", m)))
    monkeypatch.setattr(telegram, "call", lambda *a, **k: sent.append(("telegram", a)))
    token = tgui.VIA.set("discord")
    try:
        tgui.send([{"text": "hi"}])
    finally:
        tgui.VIA.reset(token)
    assert sent == [("discord", [{"text": "hi"}])]


# --- PDFs where Pango is missing (Windows, macOS) ----------------------------------------------------------------

def test_without_pango_the_cv_is_printed_by_the_browser(tmp_path, monkeypatch):
    from app import cvdoc
    printed = []
    monkeypatch.setattr(cvdoc, "_weasyprint", lambda: None)
    monkeypatch.setattr(cvdoc, "_chromium_pdf", lambda html, path: printed.append(html) or 2)
    monkeypatch.setattr(cvdoc, "render_html", lambda doc, pages, for_print=False: f"<html>{pages}</html>")
    assert cvdoc.write_pdf({}, 2, tmp_path / "cv.pdf") == 2 and printed == ["<html>2</html>"]
    assert cvdoc.page_count({}, 1) == 2


def test_without_the_browser_either_it_says_what_to_run(tmp_path, monkeypatch):
    import builtins
    from app import cvdoc
    real = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", lambda name, *a, **k: (_ for _ in ()).throw(ImportError())
                        if name.startswith("playwright") else real(name, *a, **k))
    with pytest.raises(RuntimeError, match="start.py forms"):
        cvdoc._chromium_pdf("<html></html>", tmp_path / "cv.pdf")
