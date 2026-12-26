"""Sprint 10: the welcome wizard, the one-line install, and the private link for the phone (app/share.py).
No real request leaves a test; no tunnel is opened."""
import copy
import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import ai, auth, main, settings, share
from tests.test_resume import PROFILE

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(ai, "_ollama_status", lambda: {"available": False, "model": ai.OLLAMA_MODEL, "message": "No AI yet."})
    return TestClient(main.app, client=("127.0.0.1", 50000))


def test_each_step_of_the_wizard_opens_and_progress_is_kept(web):
    titles = {1: "Welcome to", 2: "Your CV", 3: "The jobs you want", 4: "The AI", 5: "Your phone and your email", 6: "You're ready"}
    for step, title in titles.items():
        page = web.get(f"/welcome?step={step}")
        assert page.status_code == 200 and title in page.text and f"Step {step} of 6" in page.text
    assert settings.load()["onboarding_step"] == 6
    assert "You're ready" in web.get("/welcome").text  # coming back resumes where you were
    r = web.post("/welcome/done", follow_redirects=False)
    assert r.status_code == 303 and settings.load()["onboarding_step"] == 7
    assert "Welcome to" in web.get("/welcome").text  # done: the guide starts from the top when opened again


def test_a_fresh_install_opens_the_wizard(web, monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool
    from app.db import Base
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    empty = sessionmaker(bind=engine)

    def no_jobs():
        db = empty()
        try:
            yield db
        finally:
            db.close()
    monkeypatch.setitem(main.app.dependency_overrides, main.get_db, no_jobs)  # a brand-new install: no jobs at all
    monkeypatch.setattr(main, "load_profile", lambda: {"name": "Your Name"})
    monkeypatch.setattr(main.cvimport, "load_draft", lambda: None)
    r = web.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/welcome"


def test_the_search_step_saves_the_field_and_moves_on(web, monkeypatch, tmp_path):
    saved, asked = {}, {}
    monkeypatch.setattr(main, "load_profile", lambda: copy.deepcopy(PROFILE))
    monkeypatch.setattr(main, "save_profile", lambda p: saved.update(p))
    import app.firstrun as firstrun
    monkeypatch.setattr(firstrun, "save", lambda db, **kw: asked.update(kw) or True)
    r = web.post("/setup/search", data={"roles": "Data Analyst", "places": "Dubai", "countries": "India",
                                        "fields": ["data", "nonsense"], "next": "/welcome?step=4"}, follow_redirects=False)
    assert r.headers["location"].startswith("/welcome?step=4&msg=Looking")
    assert saved["preferences"]["fields"] == ["data"] and asked["roles"] == "Data Analyst"


def test_messages_only_ever_lead_back_to_this_site(web):
    r = web.post("/connections/ai", data={"provider": "local", "next": "https://evil.example/x"}, follow_redirects=False)
    assert r.headers["location"].startswith("/?") or r.headers["location"].startswith("/msg") or \
        r.headers["location"].split("?")[0] == "/"
    r = web.post("/connections/ai", data={"provider": "local", "next": "/welcome?step=4"}, follow_redirects=False)
    assert r.headers["location"].startswith("/welcome?step=4&msg=")


def test_after_the_cv_draft_is_saved_the_wizard_goes_on(web, monkeypatch, tmp_path):
    from app import cvimport
    monkeypatch.setattr(cvimport, "DRAFT_PATH", tmp_path / "draft.json")
    monkeypatch.setattr(main, "_save_and_rescore", lambda profile, db: None)
    monkeypatch.setattr(main, "apply_profile_form", lambda profile, form: profile)
    cvimport.save_draft(copy.deepcopy(PROFILE), [])
    settings.save(onboarding_step=2)
    r = web.post("/profile", data={"from_draft": "1"}, follow_redirects=False)
    assert r.headers["location"].startswith("/welcome?step=3")


def test_the_local_model_downloads_with_progress(web, monkeypatch, tmp_path):
    monkeypatch.setattr(ai, "AI_SETTINGS", tmp_path / "ai.json")
    lines = [json.dumps({"status": "pulling", "completed": 50, "total": 100}), json.dumps({"status": "success"})]

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def iter_lines(self):
            return iter(lines)
    monkeypatch.setattr(main.httpx, "stream", lambda *a, **k: Stream())
    main.PULL.update(state="", done=0, total=0, error="")
    assert web.post("/welcome/ai/pull").json() == {"ok": True}
    import time
    for _ in range(50):
        if main.PULL["state"] != "downloading":
            break
        time.sleep(0.05)
    state = web.get("/welcome/ai/pull").json()
    assert state["state"] == "ready" and state["total"] == 100 and ai.ai_settings()["provider"] == "local"


def test_the_install_command_fits_the_computer(monkeypatch):
    import sys
    monkeypatch.setattr(main.os, "name", "posix")
    monkeypatch.setattr(sys, "platform", "linux")
    assert main.ollama_install_command().startswith("curl -fsSL https://ollama.com/install.sh")
    monkeypatch.setattr(sys, "platform", "darwin")
    assert main.ollama_install_command().startswith("brew install ollama")


def test_qr_codes_are_pictures():
    svg = main.qr_svg("https://t.me/my_elakku_bot?start=abc")
    assert svg.startswith("<svg") and "path" in svg


# --- the private link (app/share.py) ----------------------------------------------------------------------------

def test_cloudflared_is_chosen_for_this_computer(monkeypatch):
    import platform
    import sys
    monkeypatch.setattr(share.os, "name", "posix")
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(platform, "machine", lambda: "x86_64")
    assert share.asset() == "cloudflared-linux-amd64"
    monkeypatch.setattr(platform, "machine", lambda: "aarch64")
    assert share.asset() == "cloudflared-linux-arm64"
    monkeypatch.setattr(sys, "platform", "darwin")
    assert share.asset() == "cloudflared-darwin-arm64.tgz"


class FakeTunnel:
    def __init__(self, cmd, **kw):
        self.cmd, self.stderr, self.done = cmd, iter(["INF Starting\n", "INF |  https://quiet-river-123.trycloudflare.com  |\n"]), None

    def poll(self):
        return self.done

    def terminate(self):
        self.done = 0

    def wait(self, timeout=None):
        return 0


def test_sharing_gives_a_link_lets_it_in_and_stops(monkeypatch, tmp_path):
    told = []
    monkeypatch.setattr(share, "download", lambda: tmp_path / "cloudflared")
    monkeypatch.setattr(share.subprocess, "Popen", FakeTunnel)
    share.stop()
    assert share.host() == "" and not auth.allowed_host("quiet-river-123.trycloudflare.com")
    share.start(8000, notify=lambda title, body: told.append(body))
    import time
    for _ in range(100):
        if share.status()["url"] and told:
            break
        time.sleep(0.02)
    st = share.status()
    assert st["on"] and st["url"] == "https://quiet-river-123.trycloudflare.com"
    assert share._state["proc"].cmd[-1] == "http://127.0.0.1:8000" and told and "sign in" in told[0]
    assert auth.allowed_host("quiet-river-123.trycloudflare.com")  # only while it's on
    share.stop()
    assert share.status()["url"] == "" and not auth.allowed_host("quiet-river-123.trycloudflare.com")


def test_a_browser_through_the_link_is_never_this_computer():
    from types import SimpleNamespace
    req = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"), headers={"cf-connecting-ip": "203.0.113.9"})
    assert not auth.is_local(req)


def test_sharing_needs_a_password_first(web, monkeypatch):
    monkeypatch.setattr(auth, "has_password", lambda: False)
    started = []
    monkeypatch.setattr(share, "start", lambda *a, **k: started.append(a))
    r = web.post("/share", data={"action": "start", "next": "/welcome?step=6"}, follow_redirects=False)
    assert "error=Set%20a%20password" in r.headers["location"] and not started


# --- the one-line install ---------------------------------------------------------------------------------------

def test_the_install_scripts_are_valid_and_get_the_newest_release():
    sh = (ROOT / "install" / "install.sh").read_text()
    assert subprocess.run(["bash", "-n", str(ROOT / "install" / "install.sh")]).returncode == 0
    assert "releases/latest" in sh and "Elakku-Linux.sh" in sh and "ELAKKU_NO_SHORTCUT" in sh
    ps = (ROOT / "install" / "install.ps1").read_text()
    assert "releases/latest" in ps and "Elakku-Windows.cmd" in ps and "Unblock-File" in ps
    # The newest version from the release page's redirect first, not GitHub's API (60 an hour per address: it
    # refused GitHub's own machines on 26 Dec); the API only as the fallback.
    for text in (sh, ps):
        assert text.index("github.com/$") < text.index("api.github.com")
    readme = (ROOT / "README.md").read_text()
    assert "install/install.ps1" in readme and "iex" in readme and "install/install.sh" in readme
