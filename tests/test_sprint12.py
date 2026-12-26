"""Sprint 12 (docs/plan-2027-01-sprint12.md): fixes found in the logs, the Android app's server side, the phone page
and the Render button."""
from pathlib import Path

import httpx
import pytest

from app import worker


def _status(code: int) -> httpx.HTTPStatusError:
    req = httpx.Request("GET", "https://your-elakku.onrender.com/api/worker/next")
    return httpx.HTTPStatusError("Server error", request=req, response=httpx.Response(code, request=req))


@pytest.mark.parametrize("code,words", [(503, "isn't answering"), (502, "starting or busy"), (401, "refused this laptop's key"),
                                        (404, "doesn't answer like an Elakku"), (500, "answered 500")])
def test_online_errors_in_plain_words(code, words):
    text = worker.plain_error(_status(code))
    assert words in text and "mozilla" not in text.lower()


def test_no_internet_and_slow_answers_in_plain_words():
    assert "couldn't reach" in worker.plain_error(httpx.ConnectError("boom"))
    assert "too long" in worker.plain_error(httpx.ReadTimeout("slow"))


def test_the_keyring_trouble_is_said_once(caplog):
    from app.connectors import secrets

    class Broken:
        def get_password(self, *a):
            raise RuntimeError("no keyring")

    secrets._told.clear()
    with caplog.at_level("WARNING"):
        secrets._keyring_trouble(RuntimeError())
        secrets._keyring_trouble(RuntimeError())
    assert sum("keyring" in r.message for r in caplog.records) == 1


def test_the_app_starts_without_the_deprecated_startup_hook(recwarn):
    import warnings
    from app import main
    assert main.app.router.on_startup == []  # lifespan instead (no DeprecationWarning in the log)
    assert not [w for w in recwarn.list if "on_event" in str(w.message)]


# --- the Android app's server side (app/android.py) -----------------------------------------------------------

from fastapi.testclient import TestClient  # noqa: E402

from app import ai, android, main, settings  # noqa: E402

PRINT = ":".join(["AB"] * 32)
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(ai, "_ollama_status", lambda: {"available": False, "model": ai.OLLAMA_MODEL, "message": "No AI yet."})
    return TestClient(main.app, client=("127.0.0.1", 50000))


def test_assetlinks_is_empty_until_a_signing_key_is_known(monkeypatch):
    monkeypatch.delenv("ELAKKU_ANDROID_FINGERPRINTS", raising=False)
    monkeypatch.setattr(android, "OFFICIAL", [])
    assert android.asset_links() == []
    monkeypatch.setenv("ELAKKU_ANDROID_FINGERPRINTS", f"{PRINT.lower()}, not-a-fingerprint, {PRINT}")
    (stmt,) = android.asset_links()
    assert stmt["target"] == {"namespace": "android_app", "package_name": "app.elakku.android", "sha256_cert_fingerprints": [PRINT]}
    assert stmt["relation"] == ["delegate_permission/common.handle_all_urls"]


def test_every_elakku_vouches_for_the_official_app(monkeypatch):
    """The releases are signed with one stable key, so any Elakku opens the official app full screen, no setting needed."""
    monkeypatch.delenv("ELAKKU_ANDROID_FINGERPRINTS", raising=False)
    (official,) = android.OFFICIAL
    assert android.FINGERPRINT.fullmatch(official)
    (stmt,) = android.asset_links()
    assert stmt["target"]["sha256_cert_fingerprints"] == [official]
    monkeypatch.setenv("ELAKKU_ANDROID_FINGERPRINTS", f"{official.lower()}, {PRINT}")  # your own build's key as well
    (stmt,) = android.asset_links()
    assert stmt["target"]["sha256_cert_fingerprints"] == [official, PRINT]


def test_the_build_says_whether_it_used_the_official_key():
    sign = (ROOT / ".github/workflows/android.yml").read_text()
    assert "app/android.py" in sign and "::warning::" in sign


def test_assetlinks_is_public_on_the_app_and_the_server(monkeypatch):
    monkeypatch.setenv("ELAKKU_ANDROID_FINGERPRINTS", PRINT)
    phone = TestClient(main.app, client=("192.168.1.20", 40000))  # another device, not signed in
    r = phone.get("/.well-known/assetlinks.json", headers={"host": "127.0.0.1:8000"})
    assert r.status_code == 200 and r.json()[0]["target"]["sha256_cert_fingerprints"] == android.OFFICIAL + [PRINT]
    from app.hosted import gateway
    r = TestClient(gateway.app).get("/.well-known/assetlinks.json")
    assert r.status_code == 200 and r.json()[0]["target"]["package_name"] == android.PACKAGE


def test_links_for_the_app_and_renders_deploy_button():
    assert android.download_url().endswith("/releases/latest/download/Elakku-Android.apk")
    assert android.open_link("https://your-elakku.onrender.com/") == "elakku://open?url=https%3A%2F%2Fyour-elakku.onrender.com"
    assert android.render_deploy_url() == "https://render.com/deploy?repo=" + main.PROJECT_URL.rstrip("/")


def test_the_phone_step_and_connections_offer_the_app_and_your_own_online_copy(web):
    for url in ("/welcome?step=6", "/connections"):
        text = web.get(url).text
        assert android.download_url() in text and "data-app-open" in text, url
        assert android.render_deploy_url() in text and "Deploy to Render" in text, url
        assert text.count("<svg") >= 1  # the app's QR code


def test_render_yaml_suits_a_stranger():
    """The Deploy to Render button reads render.yaml: free plan, the health check, and the secrets asked, not built in."""
    import yaml
    spec = yaml.safe_load((ROOT / "render.yaml").read_text())
    (svc,) = spec["services"]
    assert svc["plan"] == "free" and svc["healthCheckPath"] == "/healthz"
    env = {e["key"]: e for e in svc["envVars"]}
    for secret in ("ELAKKU_SYNC_REMOTE", "ELAKKU_SYNC_TOKEN", "ELAKKU_PUBLIC_URL"):
        assert env[secret].get("sync") is False and "value" not in env[secret]  # asked at deploy time
    assert env["ELAKKU_SYNC_KEY"].get("generateValue") is True
    assert "onrender.com" not in str(spec).replace("your-elakku.onrender.com", "")


def test_the_laptops_checks_every_minute_dont_fill_the_log():
    import logging
    from app.hosted.gateway import QuietChecks
    f = QuietChecks()
    rec = lambda path, status: logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d',
                                                 ("127.0.0.1:5000", "GET", path, "1.1", status), None)
    assert not f.filter(rec("/healthz", 200)) and not f.filter(rec("/api/worker/next", 200))
    assert f.filter(rec("/api/worker/next", 503))  # trouble is still logged
    assert f.filter(rec("/jobs", 200)) and f.filter(rec("/login", 303))
