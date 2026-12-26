"""Every test run gets its own empty data, output and log folders, so tests never read or change your real
Elakku data, and run the same on a fresh checkout (e.g. GitHub Actions) as on your laptop."""
import os
import shutil
import tempfile

_TMP = tempfile.mkdtemp(prefix="jp-tests-")
for name in ("DATA_DIR", "OUTPUT_DIR", "LOG_DIR"):
    os.environ[f"ELAKKU_{name}"] = os.path.join(_TMP, name.split("_")[0].lower())
os.environ.pop("ELAKKU_DATABASE_URL", None)
os.environ["ELAKKU_DAILY_LOOP"] = "0"  # the in-app daily search (app/main.py) never starts a real search in tests
os.environ.pop("ELAKKU_MINE", None)
os.environ.pop("ELAKKU_HOSTED", None)
# Your own .env (e.g. a Tailscale address in ELAKKU_PUBLIC_URL) must not leak into the tests. An empty value set
# here wins, because .env values only fill settings that aren't set yet.
for prefix in ("JOBPILOT_", "ELAKKU_"):
    os.environ[prefix + "PUBLIC_URL"] = ""

from app.db import init_db  # noqa: E402  (after the folders are set)

init_db()


import pytest  # noqa: E402


@pytest.fixture(autouse=True)
def _no_model_downloads(monkeypatch):
    """The translation model (app/mt.py) is never downloaded in tests: a test that wants it fakes it."""
    from app import mt
    monkeypatch.setattr(mt, "available", lambda: False)


@pytest.fixture(autouse=True)
def _no_register_downloads(monkeypatch):
    """The sponsor registers (app/sponsors.py) are never downloaded in tests: a test that wants one fakes it."""
    from app import sponsors

    def refuse(url):
        raise RuntimeError(f"no downloads in tests: {url}")
    monkeypatch.setattr(sponsors, "_fetch", refuse)


def pytest_sessionfinish(session, exitstatus):
    shutil.rmtree(_TMP, ignore_errors=True)


@pytest.fixture(autouse=True)
def _fresh_sign_in_limits():
    """Each test starts with no failed sign-ins counted: they all come from the same test address, so another
    file's failures could otherwise block a sign-up here (the result then depended on the order files ran in)."""
    from app import auth
    auth._failures.clear()
    yield


@pytest.fixture(autouse=True)
def _fresh_ai_cache(tmp_path, monkeypatch):
    """Each test starts with an empty AI answer cache (app/ai.py), so one test's faked answer never reaches another."""
    from app import ai
    monkeypatch.setattr(ai, "CACHE", tmp_path / "ai_cache.json")
