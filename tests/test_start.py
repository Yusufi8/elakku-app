"""start.py: one way to start Elakku on Windows, macOS and Linux."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("start", ROOT / "start.py")
start = importlib.util.module_from_spec(spec)
spec.loader.exec_module(start)


def test_each_word_runs_the_laptop_copy_with_its_flag(monkeypatch):
    ran = []
    monkeypatch.setattr(start, "_install", lambda: None)
    monkeypatch.setattr(start, "_run", lambda cmd, env=None: ran.append(cmd[2:]) or 0)
    for words in (["start"], [], ["take"], ["forget"], ["reset-password", "a@b.c"], ["reset-password"]):
        start.main(words)
    assert ran == [["app.online_here"], ["app.online_here"], ["app.online_here", "--take"],
                   ["app.online_here", "--forget"], ["app.online_here", "--reset-password", "a@b.c"],
                   ["app.online_here", "--reset-password"]]
    assert start.main(["nonsense"]) == 2


def test_fresh_never_uses_the_owners_storage_or_bot(monkeypatch, tmp_path):
    seen = {}
    monkeypatch.setattr(start, "_install", lambda: None)
    monkeypatch.setattr(start, "_run", lambda cmd, env=None: seen.update(env) or 0)
    monkeypatch.setenv("ELAKKU_FRESH_DIR", str(tmp_path))
    for name in ("ELAKKU_SYNC_REMOTE", "ELAKKU_SYNC_TOKEN", "ELAKKU_SYNC_KEY", "ELAKKU_TELEGRAM_TOKEN"):
        monkeypatch.setenv(name, "owner's")
    start.main(["fresh"])
    assert seen["ELAKKU_HOSTED_ROOT"] == str(tmp_path / "data")
    assert not any(k in seen for k in ("ELAKKU_SYNC_REMOTE", "ELAKKU_SYNC_TOKEN", "ELAKKU_SYNC_KEY", "ELAKKU_TELEGRAM_TOKEN"))


def test_the_python_folder_is_per_platform():
    assert start.PY.name in ("python", "python.exe") and start.VENV.name == ".venv"
