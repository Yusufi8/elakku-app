"""The double-click launchers (install/) and `python start.py mine`, the single-user Elakku they start.
No real server, browser, download or autostart: every outside effect is replaced."""
import importlib.util
import os
import socket
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("start", ROOT / "start.py")
start = importlib.util.module_from_spec(spec)
spec.loader.exec_module(start)
INSTALL = ROOT / "install"


@pytest.fixture(autouse=True)
def _pdf_maker_ready(monkeypatch):
    """The PDF check (start.pdf_ready) runs a real Python; these tests don't need it."""
    monkeypatch.setattr(start, "pdf_ready", lambda: True)


class FakeServer:
    """Stands in for the app.main process."""
    def __init__(self, cmd, cwd=None, env=None, preexec_fn=None):
        self.cmd, self.env, self.stopped, self.code = cmd, env, False, None

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        self.code = 0 if self.code is None else self.code
        return self.code

    def terminate(self):
        self.stopped, self.code = True, -15

    def kill(self):
        self.terminate()


def _fake_world(monkeypatch, tmp_path, *, up=True, busy=(), elakku_at=()):
    """start.py with its outside world replaced; returns what happened."""
    seen = {"servers": [], "browser": [], "installed": 0}
    monkeypatch.setenv("ELAKKU_MINE_DIR", str(tmp_path / "home"))
    for name in ("ELAKKU_LAUNCHER_CHECK", "ELAKKU_NO_BROWSER", "ELAKKU_MINE_PORT"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(start, "_install", lambda: seen.__setitem__("installed", seen["installed"] + 1))
    monkeypatch.setattr(start, "install_needed", lambda: False)
    monkeypatch.setattr(start, "port_free", lambda p: p not in busy)
    monkeypatch.setattr(start, "answer", lambda url, timeout=3: ("<title>Elakku</title>" if any(f":{p}/" in url for p in elakku_at)
                                                              else ("" if up else None)))
    monkeypatch.setattr(start.time, "sleep", lambda s: None)
    monkeypatch.setattr(start.signal, "signal", lambda *a: None)  # never change pytest's own signal handling

    def popen(cmd, **kw):
        server = FakeServer(cmd, **kw)
        seen["servers"].append(server)
        return server
    monkeypatch.setattr(start.subprocess, "Popen", popen)
    monkeypatch.setattr("webbrowser.open", lambda url: seen["browser"].append(url) or True)
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("ELAKKU_APP_WINDOW", "0")  # the plain browser here; the app window has its own tests
    return seen


def test_mine_keeps_data_in_the_home_folder_never_the_app_folder(tmp_path):
    env = start.mine_env(tmp_path / "Elakku", 8000, base={"PATH": "/bin"})
    assert env["ELAKKU_DATA_DIR"] == str(tmp_path / "Elakku" / "data")
    assert env["ELAKKU_OUTPUT_DIR"] == str(tmp_path / "Elakku" / "output")
    assert env["ELAKKU_LOG_DIR"] == str(tmp_path / "Elakku" / "logs")
    assert env["ELAKKU_PORT"] == "8000" and env["PATH"] == "/bin"


def test_mine_never_gets_the_owners_storage_bot_or_online_settings(tmp_path):
    base = {name: "owner's" for name in start.NOT_FOR_MINE}
    base["JOBPILOT_TELEGRAM_TOKEN"] = "owner's, by its old name"
    env = start.mine_env(tmp_path, 8000, base=base)
    assert not any(name in env for name in start.NOT_FOR_MINE)
    assert "JOBPILOT_TELEGRAM_TOKEN" not in env


def test_the_home_folder_is_Elakku_in_the_users_home_unless_chosen(monkeypatch, tmp_path):
    monkeypatch.delenv("ELAKKU_MINE_DIR", raising=False)
    assert start.mine_home() == Path.home() / "Elakku"
    monkeypatch.setenv("ELAKKU_MINE_DIR", str(tmp_path))
    assert start.mine_home() == tmp_path


def test_the_next_free_port_when_the_usual_one_is_taken():
    assert start.pick_port(8000, free=lambda p: True) == 8000
    assert start.pick_port(8000, free=lambda p: p >= 8003) == 8003
    assert start.pick_port(8000, tries=5, free=lambda p: False) is None


def test_a_port_in_use_is_not_free():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        s.listen()
        assert not start.port_free(s.getsockname()[1])


def test_is_elakku_only_when_the_page_says_so():
    assert start.is_elakku(8000, ask=lambda url: "<title>Set up · Elakku</title>")
    assert not start.is_elakku(8000, ask=lambda url: "<title>Something else</title>")
    assert not start.is_elakku(8000, ask=lambda url: None)


def test_wait_until_up_stops_waiting_when_the_server_stopped():
    class Stopped:
        def poll(self):
            return 1
    assert not start.wait_until_up("http://x/", Stopped(), ask=lambda u, t: None, sleep=lambda s: None)
    assert start.wait_until_up("http://x/", Stopped(), ask=lambda u, t: "", sleep=lambda s: None)


def test_the_check_installs_starts_answers_and_stops_without_a_browser(monkeypatch, tmp_path, capsys):
    seen = _fake_world(monkeypatch, tmp_path)
    monkeypatch.setenv("ELAKKU_LAUNCHER_CHECK", "1")
    assert start.main(["mine"]) == 0
    server = seen["servers"][0]
    assert server.cmd[1:] == ["-m", "app.main"] and server.stopped
    assert server.env["ELAKKU_DATA_DIR"] == str(tmp_path / "home" / "data")
    assert seen["installed"] == 1 and seen["browser"] == []
    assert "OK: Elakku answered at http://127.0.0.1:8000" in capsys.readouterr().out
    assert (tmp_path / "home" / "data").is_dir()


def test_a_normal_start_opens_the_browser_and_says_how_to_stop(monkeypatch, tmp_path, capsys):
    seen = _fake_world(monkeypatch, tmp_path, busy={8000})
    assert start.main(["mine"]) == 0
    assert seen["browser"] == ["http://127.0.0.1:8001"]
    out = capsys.readouterr().out
    assert "Elakku is running at http://127.0.0.1:8001" in out and "Keep this window open" in out


def test_a_second_double_click_opens_the_running_elakku(monkeypatch, tmp_path, capsys):
    seen = _fake_world(monkeypatch, tmp_path, busy={8000}, elakku_at={8000})
    assert start.main(["mine"]) == 0
    assert seen["servers"] == [] and seen["browser"] == ["http://127.0.0.1:8000"]
    assert "already running" in capsys.readouterr().out


def test_a_server_that_never_answers_is_stopped_with_what_to_do(monkeypatch, tmp_path, capsys):
    seen = _fake_world(monkeypatch, tmp_path, up=False)
    monkeypatch.setattr(start, "wait_until_up", lambda url, proc, **kw: False)
    assert start.main(["mine"]) == 1
    assert seen["servers"][0].stopped and seen["browser"] == []
    assert "didn't start" in capsys.readouterr().out


def test_a_failed_install_says_to_get_online_and_try_again(monkeypatch, tmp_path, capsys):
    _fake_world(monkeypatch, tmp_path)

    def offline():
        raise start.subprocess.CalledProcessError(1, ["pip"])
    monkeypatch.setattr(start, "_install", offline)
    assert start.main(["mine"]) == 1
    assert "online" in capsys.readouterr().out


def test_the_first_start_says_it_takes_a_few_minutes(monkeypatch, tmp_path, capsys):
    _fake_world(monkeypatch, tmp_path)
    monkeypatch.setenv("ELAKKU_LAUNCHER_CHECK", "1")
    monkeypatch.setattr(start, "install_needed", lambda: True)
    start.main(["mine"])
    assert "Getting Elakku ready the first time" in capsys.readouterr().out


def test_install_needed_follows_the_requirements_stamp(monkeypatch, tmp_path):
    py, stamp = tmp_path / "python", tmp_path / ".stamp"
    monkeypatch.setattr(start, "PY", py)
    monkeypatch.setattr(start, "STAMP", stamp)
    assert start.install_needed()
    py.write_text("")
    stamp.write_text(start._wanted())
    assert not start.install_needed()
    stamp.write_text("an older requirements.txt")
    assert start.install_needed()


def test_no_browser_without_a_desktop_or_in_the_check(monkeypatch):
    opened = []
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    monkeypatch.setenv("ELAKKU_LAUNCHER_CHECK", "1")
    assert not start.open_browser("http://127.0.0.1:8000")
    monkeypatch.delenv("ELAKKU_LAUNCHER_CHECK")
    monkeypatch.setattr(start.sys, "platform", "linux")
    monkeypatch.delenv("DISPLAY", raising=False)
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    assert not start.open_browser("http://127.0.0.1:8000") and opened == []


def test_the_other_modes_still_run_as_before(monkeypatch):
    ran = []
    monkeypatch.setattr(start, "_install", lambda: None)
    monkeypatch.setattr(start, "_run", lambda cmd, env=None: ran.append(cmd[2:]) or 0)
    start.main([])
    start.main(["take"])
    assert ran == [["app.online_here"], ["app.online_here", "--take"]]


# ---- the launcher files themselves ----------------------------------------------------------------------------

def test_the_mac_and_linux_launchers_are_the_same_executable_script():
    sh, command = INSTALL / "Elakku-Linux.sh", INSTALL / "Elakku-macOS.command"
    assert sh.read_bytes() == command.read_bytes()
    assert sh.read_bytes().startswith(b"#!/usr/bin/env bash\n") and b"\r" not in sh.read_bytes()
    if os.name != "nt":
        assert os.access(sh, os.X_OK) and os.access(command, os.X_OK)


def test_every_launcher_starts_mine_and_knows_the_ci_switches():
    for name in ("Elakku-Linux.sh", "Elakku-Windows.cmd"):
        text = (INSTALL / name).read_text()
        assert "start.py mine" in text
        assert "ELAKKU_LAUNCHER_CHECK" in text and "ELAKKU_FORCE_UV" in text
        assert "astral.sh/uv/install" in text and "UV_UNMANAGED_INSTALL" in text  # uv stays in the Elakku folder
        assert "UV_PYTHON_INSTALL_BIN=0" in text  # and puts no python shortcut in the user's PATH
        assert "3.13" in text and "3.10" in text


def test_the_windows_launcher_has_windows_line_endings():
    data = (INSTALL / "Elakku-Windows.cmd").read_bytes()
    assert data.count(b"\n") == data.count(b"\r\n") > 10
    assert data.startswith(b"@echo off")


def test_the_install_guide_covers_the_warnings_and_stopping():
    text = (INSTALL / "README.md").read_text().lower()
    for words in ("releases", "open anyway", "more info", "run anyway", "how to stop", "how to update", "unblock"):
        assert words in text, words


def test_elakku_opens_in_its_own_window_when_chrome_or_edge_is_there():
    """Like an app: no tabs, no address bar (--app). Edge comes with every Windows."""
    win = {"PROGRAMFILES(X86)": "C:\\Program Files (x86)", "LOCALAPPDATA": "C:\\Users\\asha\\AppData\\Local"}
    edge = "C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe"
    assert start.app_browser(env=win, exists=lambda f: f == edge, system="windows") == edge
    assert start.app_browser(env={**win, "ELAKKU_APP_WINDOW": "0"}, exists=lambda f: True, system="windows") == ""
    chrome = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
    assert start.app_browser(env={}, exists=lambda f: f == chrome, system="mac") == chrome
    assert start.app_browser(env={}, exists=lambda f: True, system="linux",
                             which=lambda n: "/usr/bin/chromium" if n == "chromium" else None) == "/usr/bin/chromium"
    assert start.app_browser(env={}, exists=lambda f: True, which=lambda n: None, system="linux") == ""  # the usual browser


def test_the_app_window_is_started_and_the_usual_browser_is_the_fallback(monkeypatch):
    started, opened = [], []
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.delenv("ELAKKU_LAUNCHER_CHECK", raising=False)
    monkeypatch.delenv("ELAKKU_NO_BROWSER", raising=False)
    monkeypatch.setattr("webbrowser.open", lambda url: opened.append(url) or True)
    monkeypatch.setattr(start, "app_browser", lambda: "/usr/bin/chromium")
    monkeypatch.setattr(start.subprocess, "Popen", lambda cmd, **kw: started.append(cmd))
    assert start.open_browser("http://127.0.0.1:8000")
    assert started == [["/usr/bin/chromium", "--app=http://127.0.0.1:8000"]] and opened == []

    def broken(cmd, **kw):
        raise OSError("gone")
    monkeypatch.setattr(start.subprocess, "Popen", broken)
    assert start.open_browser("http://127.0.0.1:8000") and opened == ["http://127.0.0.1:8000"]
