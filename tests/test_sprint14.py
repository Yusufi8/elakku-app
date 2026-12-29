"""Sprint 14: Elakku on Windows, by itself (docs/plan-2027-01-sprint14.md). The daily search runs inside Elakku where
there is no crontab (Windows) and for the double-click Elakku; your own Elakku can open by itself at sign-in. The
tests never touch the real crontab, systemctl, Startup folder or LaunchAgents: every path is a scratch folder and
every command a fake."""
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import autostart, main, settings
from tests.test_display import client  # noqa: F401  (shared app + in-memory database)

import start

HERE = Path("/opt/My Apps/Elakku-app")
PY = HERE / ".venv/bin/python"


@pytest.fixture(autouse=True)
def _own_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")


# --- starting at sign-in (app/autostart.py) ---------------------------------------------------------------------

def test_windows_gets_a_startup_file_that_opens_elakku_minimised_without_a_browser(tmp_path):
    env = {"APPDATA": str(tmp_path / "Roaming"), "ELAKKU_MINE_DIR": r"D:\My Elakku"}
    (path, text), = autostart.files("windows", tmp_path, env, here=r"C:\Users\Asha\Elakku-app",
                                    python=r"C:\Users\Asha\Elakku-app\.venv\Scripts\python.exe").items()
    assert path == tmp_path / "Roaming/Microsoft/Windows/Start Menu/Programs/Startup/Elakku-mine.cmd"
    lines = text.split("\r\n")
    assert lines[0] == "@echo off" and 'cd /d "C:\\Users\\Asha\\Elakku-app"' in lines
    assert 'set "ELAKKU_NO_BROWSER=1"' in lines and 'set "ELAKKU_MINE_DIR=D:\\My Elakku"' in lines
    assert lines[-2] == 'start "Elakku" /min "C:\\Users\\Asha\\Elakku-app\\.venv\\Scripts\\python.exe" start.py mine'


def test_macos_gets_a_launch_agent_with_its_paths_escaped(tmp_path):
    (path, text), = autostart.files("mac", tmp_path, {}, here="/Users/asha/R&D/Elakku-app", python="/usr/bin/python3").items()
    assert path == tmp_path / "Library/LaunchAgents/com.elakku.mine.plist"
    assert "<string>/Users/asha/R&amp;D/Elakku-app</string>" in text and "R&D" not in text
    assert "<key>ELAKKU_NO_BROWSER</key><string>1</string>" in text and "<true/>" in text
    assert "<string>start.py</string><string>mine</string>" in text


def test_linux_gets_a_user_service_that_quotes_a_folder_with_spaces(tmp_path):
    (path, text), = autostart.files("linux", tmp_path, {"ELAKKU_MINE_PORT": "8100"}, here=HERE, python=PY).items()
    assert path == tmp_path / ".config/systemd/user/elakku-mine.service"
    assert f'ExecStart="{PY}" start.py mine' in text and f"WorkingDirectory={HERE}" in text
    assert 'Environment="ELAKKU_NO_BROWSER=1"' in text and 'Environment="ELAKKU_MINE_PORT=8100"' in text


def test_switching_on_and_off_on_linux_writes_the_service_and_tells_systemd(tmp_path):
    calls = []
    run = lambda args, **kw: calls.append(args[2:])  # noqa: E731
    assert not autostart.enabled("linux", tmp_path, {})
    said = autostart.switch(True, "linux", tmp_path, {}, run=run)
    assert autostart.enabled("linux", tmp_path, {}) and "opens by itself" in said
    assert calls == [["daemon-reload"], ["enable", "elakku-mine.service"]]
    calls.clear()
    said = autostart.switch(False, "linux", tmp_path, {}, run=run)
    assert not autostart.enabled("linux", tmp_path, {}) and "won't open by itself" in said
    assert calls == [["disable", "elakku-mine.service"], ["daemon-reload"]]


def test_switching_on_windows_keeps_its_line_endings_and_needs_no_systemd(tmp_path):
    env = {"APPDATA": str(tmp_path)}
    run = lambda *a, **kw: pytest.fail("no systemctl on Windows")  # noqa: E731
    said = autostart.switch(True, "windows", tmp_path, env, run=run)
    path, = autostart.files("windows", tmp_path, env)
    data = path.read_bytes()
    assert b"\r\n" in data and b"\r\r\n" not in data and "taskbar" in said
    autostart.switch(False, "windows", tmp_path, env, run=run)
    assert not path.exists()


def test_start_py_mine_autostart_runs_the_switch_with_elakkus_own_python(monkeypatch):
    ran = []
    monkeypatch.setattr(start, "_install", lambda: None)
    monkeypatch.setattr(start, "_run", lambda cmd, env=None: ran.append(cmd) or 0)
    monkeypatch.setattr(start, "_mine", lambda: pytest.fail("autostart doesn't start Elakku"))
    assert start.main(["mine", "autostart", "off"]) == 0 and start.main(["mine", "autostart"]) == 0
    assert ran == [[str(start.PY), "-m", "app.autostart", "off"], [str(start.PY), "-m", "app.autostart"]]
    assert "mine autostart" in start.__doc__


def test_the_double_click_elakku_is_marked_so_it_searches_by_itself(tmp_path):
    assert start.mine_env(tmp_path, 8000, base={})["ELAKKU_MINE"] == "1"


# --- the daily search inside Elakku ------------------------------------------------------------------------------

def test_the_daily_search_runs_inside_elakku_without_a_crontab_or_for_the_double_click_one(monkeypatch):
    monkeypatch.setattr(main, "MINE", False)
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/crontab")
    assert not main.daily_in_app()
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert main.daily_in_app()
    monkeypatch.setattr("shutil.which", lambda name: "/usr/bin/crontab")
    monkeypatch.setattr(main, "MINE", True)
    assert main.daily_in_app()
    monkeypatch.setattr(main, "HOSTED", True)
    assert not main.daily_in_app()  # online, the server has its own


def test_its_status_is_the_setting(monkeypatch):
    monkeypatch.setattr(main, "daily_in_app", lambda: True)
    monkeypatch.setattr(main.subprocess, "run", lambda *a, **kw: pytest.fail("no crontab asked"))
    assert main.schedule_status() == "not installed"
    settings.save(daily_in_app=5)  # kept to 0 or 1
    assert settings.load()["daily_in_app"] == 1 and main.schedule_status() == "installed"


def test_each_check_runs_what_the_crontab_ran_with_elakkus_own_folders(monkeypatch, tmp_path):
    from app import config, worker
    monkeypatch.setattr(main, "daily_in_app", lambda: True)
    monkeypatch.setattr(worker, "helper_only", lambda: False)
    monkeypatch.setattr(config, "LOG_DIR", tmp_path / "logs")
    calls = []

    def run(args, **kw):
        calls.append((args, kw))
        kw["stdout"].write("Search #7 done: 3 new job(s).\n")
        return SimpleNamespace(returncode=0)
    assert main.run_daily_here(run) is None and not calls  # switched off
    settings.save(daily_in_app=1)
    assert main.run_daily_here(run) == 0
    (args, kw), = calls
    assert args == [sys.executable, "-m", "app.discover", "--if-due"] and kw["cwd"] == main.ROOT
    assert kw["env"]["ELAKKU_DATA_DIR"] == main.os.environ["ELAKKU_DATA_DIR"] and kw["stderr"] == subprocess.STDOUT
    assert "Search #7" in (tmp_path / "logs/discovery-cron.log").read_text()


def test_no_search_here_while_this_laptop_helps_the_online_elakku(monkeypatch):
    from app import worker
    monkeypatch.setattr(main, "daily_in_app", lambda: True)
    monkeypatch.setattr(worker, "helper_only", lambda: True)
    settings.save(daily_in_app=1)
    assert main.run_daily_here(lambda *a, **kw: pytest.fail("the online Elakku searches")) is None


def test_a_search_that_cant_start_is_written_down_not_raised(monkeypatch, tmp_path):
    from app import config, worker
    monkeypatch.setattr(main, "daily_in_app", lambda: True)
    monkeypatch.setattr(worker, "helper_only", lambda: False)
    monkeypatch.setattr(config, "LOG_DIR", tmp_path)
    settings.save(daily_in_app=1)

    def broken(*a, **kw):
        raise OSError("no such file")
    assert main.run_daily_here(broken) is None
    assert "didn't start: no such file" in (tmp_path / "discovery-cron.log").read_text()


def test_the_loop_never_starts_in_tests(monkeypatch):
    monkeypatch.setattr(main, "daily_in_app", lambda: True)
    main.start_daily_loop()
    assert main._DAILY["started"] is False


def test_the_switch_turns_the_setting_on_and_off_without_schedule_sh(client, monkeypatch):  # noqa: F811
    c, _ = client
    monkeypatch.setattr(main, "daily_in_app", lambda: True)
    monkeypatch.setattr(main, "MINE", False)
    monkeypatch.setattr(main.subprocess, "run", lambda *a, **kw: pytest.fail("no schedule.sh"))
    r = c.post("/discovery/schedule", data={"action": "install", "back": "/"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/?msg=The%20daily%20search%20is%20on")
    assert settings.load()["daily_in_app"] == 1
    c.post("/discovery/schedule", data={"action": "remove"}, follow_redirects=False)
    assert settings.load()["daily_in_app"] == 0


def test_the_double_click_elakkus_old_crontab_line_is_removed_only_from_an_unused_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "MINE", True)
    monkeypatch.setattr(main, "ROOT", tmp_path)
    monkeypatch.setattr(main.os, "name", "posix")
    calls = []

    def run(args, **kw):
        calls.append(args[1])
        return SimpleNamespace(stdout="0 * * * * cd /x && … # elakku-discovery\n" if args[1] == "status" else "")
    main._clear_old_cron_line(run)
    assert calls == ["status", "remove"]
    calls.clear()
    (tmp_path / "data").mkdir()
    (tmp_path / "data/master_profile.json").write_text("{}")  # someone uses this folder's data: leave its schedule
    main._clear_old_cron_line(run)
    assert calls == []


# --- the pages ----------------------------------------------------------------------------------------------------

def test_job_search_says_it_runs_while_elakku_is_open_and_offers_to_open_by_itself(client, monkeypatch):  # noqa: F811
    c, _ = client
    monkeypatch.setattr(main, "daily_in_app", lambda: True)
    monkeypatch.setattr(main, "MINE", True)
    monkeypatch.setattr(autostart, "enabled", lambda *a, **kw: False)
    html = c.get("/discovery").text
    assert "as soon as Elakku is open after that" in html and "starts it itself" in html
    assert "Opens by itself when you sign in to this computer: <b>no</b>" in html and "<b>off</b>" in html
    assert "doesn’t wait for you to open it" in html
    assert 'value="on"' in html and "Open Elakku by itself when I sign in" in html


def test_the_offer_is_only_for_the_double_click_elakku_on_this_computer(client, monkeypatch):  # noqa: F811
    c, _ = client
    monkeypatch.setattr(main, "MINE", False)
    assert "Opens by itself" not in c.get("/discovery").text
    assert c.post("/autostart", data={"action": "on"}).status_code == 404
    monkeypatch.setattr(main, "MINE", True)
    monkeypatch.setattr(main.auth, "is_local", lambda request: False)  # a phone through a shared link
    assert c.post("/autostart", data={"action": "on"}).status_code in (401, 404)  # sign-in first, and even then no


def test_the_button_switches_it_and_comes_back_to_its_section(client, monkeypatch):  # noqa: F811
    c, _ = client
    monkeypatch.setattr(main, "MINE", True)
    switched = []
    monkeypatch.setattr(autostart, "switch", lambda on: switched.append(on) or "Elakku now opens by itself.")
    r = c.post("/autostart", data={"action": "on", "back": "/connections#online"}, follow_redirects=False)
    assert r.headers["location"] == "/connections?msg=Elakku%20now%20opens%20by%20itself.#online" and switched == [True]
    r = c.post("/autostart", data={"action": "off", "back": "https://evil.example/"}, follow_redirects=False)
    assert r.headers["location"].startswith("/?msg=") and switched == [True, False]
    assert c.post("/autostart", data={"action": "maybe"}).status_code == 404


def test_connections_names_the_forms_command_that_works_on_this_computer(client, monkeypatch):  # noqa: F811
    c, _ = client
    monkeypatch.setattr(main, "_worker_state", lambda: {"url": "https://elakku.example", "browser": False})
    html = c.get("/connections").text
    assert "<code>python3 start.py forms</code>" in html and "./setup.sh" not in html


# --- desktop notifications on every computer ---------------------------------------------------------------------

def _fake_run(calls, code=0):
    def run(cmd, **kw):
        calls.append((cmd, kw))
        return SimpleNamespace(returncode=code)
    return run


def test_windows_shows_a_toast_with_the_text_kept_out_of_the_command():
    from app.discover import TOAST, desktop_notify
    calls = []
    title, body = "Elakku: 3 new jobs", "Odoo Developer at Acme'; Remove-Item C:\\ -Recurse #" + "x" * 400
    assert desktop_notify(title, body, "windows", run=_fake_run(calls)) is True
    (cmd, kw), = calls
    assert cmd[0] == "powershell" and cmd[-1] == TOAST and title not in " ".join(cmd) and "Remove-Item" not in " ".join(cmd)
    assert kw["env"]["ELAKKU_TOAST_TITLE"] == title and kw["env"]["ELAKKU_TOAST_BODY"] == body[:300]
    assert "WindowsPowerShell" in TOAST and "$env:ELAKKU_TOAST_BODY" in TOAST


def test_macos_uses_notification_centre_with_the_text_as_arguments():
    from app.discover import desktop_notify
    calls = []
    assert desktop_notify("Elakku: new jobs", 'Say "hi"', "mac", run=_fake_run(calls))
    (cmd, _), = calls
    assert cmd[0] == "osascript" and cmd[-2:] == ["Elakku: new jobs", 'Say "hi"']


def test_linux_uses_notify_send_when_it_is_there_and_nothing_fails():
    from app.discover import desktop_notify
    calls = []
    assert desktop_notify("t", "b", "linux", run=_fake_run(calls), which=lambda n: None) is False and not calls
    assert desktop_notify("t", "b", "linux", run=_fake_run(calls), which=lambda n: "/usr/bin/notify-send")
    assert calls[0][0] == ["notify-send", "--app-name=Elakku", "t", "b"]
    assert desktop_notify("t", "b", "windows", run=_fake_run([], code=1)) is False  # no desktop session

    def broken(*a, **kw):
        raise OSError("powershell not found")
    assert desktop_notify("t", "b", "windows", run=broken) is False


def test_the_check_for_real_machines_is_in_the_runs_anywhere_workflow():
    flow = (Path(__file__).parent.parent / ".github/workflows/anywhere.yml").read_text()
    assert "scripts/check_autostart.py" in flow and "Opens by itself at sign-in" in flow


# --- waits that count a computer's sleep (29 Dec) ---------------------------------------------------------------

def test_the_daily_check_waits_by_the_wall_clock_so_it_runs_soon_after_waking():
    now = [1000.0]
    naps = []

    def nap(s):
        naps.append(s)
        now[0] += s if len(naps) != 2 else 10 * 3600  # the second nap: the laptop slept all night
    main.sleep_awake(1800, clock=lambda: now[0], nap=nap)
    assert naps[:2] == [60, 60] and len(naps) == 2  # woke, saw the half hour had passed, went on at once


def test_the_laptop_copys_hourly_check_does_too(monkeypatch):
    import asyncio
    from app.hosted import gateway
    now = [0.0]
    naps = []

    async def fake_sleep(s):
        naps.append(s)
        now[0] += s if len(naps) != 3 else 8 * 3600
    monkeypatch.setattr(gateway.time, "time", lambda: now[0])
    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    asyncio.run(gateway.sleep_awake(3600))
    assert naps == [60, 60, 60]


# --- the laptop copy listens to Telegram itself (29 Dec) ---------------------------------------------------------

def test_the_laptop_copy_asks_telegram_itself_even_with_an_https_address(monkeypatch):
    """29 Dec: an https address set for the laptop made its copy point the bot at that address (the suspended server),
    so taps and commands got 404 and were lost. A laptop copy (ELAKKU_TAKE_BOT=1) always asks Telegram itself."""
    import asyncio
    from app import relay
    from app.hosted import gateway
    called = []

    async def tg(method, **kw):
        called.append(method)
        return {"username": "elakku_test_bot"}
    monkeypatch.setattr(gateway, "tg", tg)
    monkeypatch.setattr(relay, "configured", lambda: False)
    monkeypatch.setattr(gateway, "PUBLIC_URL", "https://elakku.example")
    started = []

    async def loop():
        started.append("poll")
    monkeypatch.setattr(gateway, "telegram_loop", loop)

    async def go(take):
        if take:
            monkeypatch.setenv("ELAKKU_TAKE_BOT", "1")
        else:
            monkeypatch.delenv("ELAKKU_TAKE_BOT", raising=False)
        tasks = []
        await gateway.start_bot(tasks)
        await asyncio.gather(*tasks)
    asyncio.run(go(True))
    assert started == ["poll"] and "setWebhook" not in called
    called.clear(); started.clear()
    asyncio.run(go(False))  # the real server, with its https address, still has Telegram call it
    assert "setWebhook" in called and started == []
