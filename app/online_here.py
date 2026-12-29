"""Run the online Elakku on this laptop, from its locked copy in your Hugging Face dataset: your account, jobs, CVs
and Telegram, at http://127.0.0.1:8090, for when the server is down (or to look at things without waking it).

    ./online-here.sh            bring back the newest copy and open it here (Ctrl+C to stop; it saves first)
    ./online-here.sh --take     even if another copy (GitHub's daily run) is writing the data right now
    ./online-here.sh --forget   remove the three settings this laptop remembered
    ./online-here.sh --reset-password [EMAIL]   while it runs: a one-time link to set a new password
    ./online-here.sh --autostart [on|off]       start by itself when you sign in to this computer
    (or the same with `python start.py`, `python start.py take`, `python start.py forget`, on Windows, macOS, Linux)

It needs the same three settings as the server (Render → elakku → Environment): ELAKKU_SYNC_REMOTE,
ELAKKU_SYNC_TOKEN and ELAKKU_SYNC_KEY. Taken from the environment if set, else from this laptop's system keyring,
else asked once (and remembered in the keyring if you say so). Only this laptop can open the page; no Tailscale.

While it runs it is the one copy that writes the data (app/hosted/sync.py, the lease): it saves every 30 minutes and
when you stop it, GitHub's daily run leaves the search to it (use "Search now" here), and the Telegram bot answers
here. When the server is back it takes over: this copy then stops saving, and you close it.
"""
import getpass
import os
import re
import shutil
import sys
from pathlib import Path

HOME = Path(os.environ.get("ELAKKU_HERE_DIR") or Path.home() / "elakku-online-here")
PORT = int(os.environ.get("ELAKKU_HERE_PORT", "8090"))
SETTINGS = {"ELAKKU_SYNC_REMOTE": ("online-sync-remote", "Dataset, as on Render (hf:<your name>/elakku-data)", False),
            "ELAKKU_SYNC_TOKEN": ("online-sync-token", "Hugging Face token (hidden)", True),
            "ELAKKU_SYNC_KEY": ("online-sync-key", "Lock key, ELAKKU_SYNC_KEY (hidden)", True)}


def _dataset(text: str) -> str:
    """hf:<name>/<dataset> from what was typed: also the web address, name/dataset, or the Hugging Face name alone
    (the dataset is then elakku-data, as the Render guide names it)."""
    text = text.strip()
    if re.fullmatch(r"[A-Za-z0-9][\w.-]*", text):
        return f"hf:{text}/elakku-data"
    return text


def _settings(ask=input, hidden=getpass.getpass) -> tuple[dict[str, str], bool]:
    """The three values, and whether to remember them (only once they have opened the data)."""
    from .connectors.secrets import get_secret
    found, asked = {}, False
    for env, (name, prompt, secret) in SETTINGS.items():
        value = os.environ.get(env) or get_secret(name) or ""
        if not value:
            value, asked = ((hidden if secret else ask)(prompt + ": ")).strip(), True
        if not value:
            sys.exit(f"{env} is needed (Render → elakku → Environment).")
        found[env] = _dataset(value) if env == "ELAKKU_SYNC_REMOTE" else value
    remember = asked and ask("Remember these on this laptop, in its system keyring? [Y/n] ").strip().lower() in ("", "y", "yes")
    return found, remember


def _remember(found: dict[str, str]) -> None:
    from .connectors.secrets import set_secret
    for env, (name, _, _) in SETTINGS.items():
        set_secret(name, found[env])


def _remembered() -> bool:
    from .connectors.secrets import get_secret
    return any(get_secret(name) for name, _, _ in SETTINGS.values())


def forget() -> None:
    from .connectors.secrets import delete_secret
    for name, _, _ in SETTINGS.values():
        delete_secret(name)
    print("Forgotten. The next start asks again.")


def server_url() -> str:
    """The website's own address, to see when it's back: ELAKKU_SERVER_URL, else the address this computer's helper
    connected to (Connections → Online), else an https public address; "" when none is known."""
    try:
        from . import worker
        paired = worker.load().get("url") or ""
    except Exception:
        paired = ""
    for url in (os.environ.get("ELAKKU_SERVER_URL", ""), paired, os.environ.get("ELAKKU_PUBLIC_URL", "")):
        if url.startswith("https://"):
            return url.rstrip("/")
    return ""


def prepare(take: bool = False) -> str:
    """Everything before serving: settings, the lease check, a fresh copy of the data. Returns what was restored."""
    if _running():  # moving the data folder away under a running copy would lose its work
        raise AlreadyRunning
    found, remember = _settings()
    os.environ.update(found)
    os.environ.update({"ELAKKU_HOSTED_ROOT": str(HOME / "data"), "ELAKKU_RUN_DIR": str(HOME / "run"),
                       "ELAKKU_SYNC_HOLDER": "laptop", "ELAKKU_TAKE_BOT": "1", "ELAKKU_TRUST_PROXY": "0",
                       "HF_HUB_DISABLE_PROGRESS_BARS": "1"})  # one line per CV otherwise
    os.environ["ELAKKU_SERVER_URL"] = server_url()  # before the line below: to see when the website is back
    os.environ.setdefault("ELAKKU_PUBLIC_URL", f"http://127.0.0.1:{PORT}")  # links in Telegram messages open here
    os.environ.pop("ELAKKU_HOSTED", None)
    from .hosted import sync  # reads the settings above
    sync.SERVER_URL = os.environ["ELAKKU_SERVER_URL"]
    r = sync.remote()
    try:
        other = sync.held_by_other(r)
    except Exception as e:  # the dataset or token is wrong: Hugging Face's own words, and nothing is remembered
        raise ValueError(f"Couldn't open the dataset ({str(e).splitlines()[0][:160]}). Copy the three values from "
                         "Render → elakku → Environment: the dataset starts with hf:, the token with hf_.")
    if other and not take:
        sys.exit(f"The data is being written by {other} right now (GitHub's daily run takes up to an hour). "
                 f"Try again later, or start with --take.")
    if not take and sync.server_is_up():  # its lease runs out while it sleeps: ask the website itself (decision 120)
        sys.exit(f"The website is back ({sync.SERVER_URL}): use it there. This copy isn't needed any more, and "
                 f"starting it would take Telegram away from the website. To run it anyway: start with --take.")
    # Always from the storage: GitHub's daily run may have saved newer data since this laptop last had it.
    data = HOME / "data"
    if data.exists():
        old = HOME / "data.previous"
        shutil.rmtree(old, ignore_errors=True)
        data.rename(old)
    data.mkdir(parents=True)
    (HOME / "run").mkdir(parents=True, exist_ok=True)
    os.chmod(HOME, 0o700)
    message = sync.restore()
    sync.take_lease(r)
    if remember:
        _remember(found)  # they worked
    return message


class AlreadyRunning(Exception):
    pass


UNIT = "elakku-online.service"


def _autostart_files() -> dict[Path, str]:
    """What makes it start at sign-in on this kind of computer: path → contents."""
    here, py = Path(__file__).resolve().parent.parent, Path(sys.executable)
    if os.name == "nt":
        startup = Path(os.environ.get("APPDATA", Path.home())) / "Microsoft/Windows/Start Menu/Programs/Startup"
        return {startup / "Elakku.cmd": f'@echo off\r\ncd /d "{here}"\r\nstart "Elakku" /min "{py}" -m app.online_here\r\n'}
    if sys.platform == "darwin":
        plist = Path.home() / "Library/LaunchAgents/com.elakku.online.plist"
        return {plist: f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>com.elakku.online</string>
  <key>ProgramArguments</key><array><string>{py}</string><string>-m</string><string>app.online_here</string></array>
  <key>WorkingDirectory</key><string>{here}</string>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>{HOME}/elakku-online.log</string>
  <key>StandardErrorPath</key><string>{HOME}/elakku-online.log</string>
</dict></plist>
"""}
    unit = Path.home() / ".config/systemd/user" / UNIT
    return {unit: f"""# The online Elakku on this computer (python start.py), started when you sign in.
# Off: python start.py autostart off    Logs: journalctl --user -u {UNIT.removesuffix('.service')}
[Unit]
Description=Elakku online copy on this computer (http://127.0.0.1:{PORT})
# After the desktop session, so the password store with the three settings is unlocked.
After=graphical-session.target network-online.target
PartOf=graphical-session.target

[Service]
WorkingDirectory={here}
ExecStart={py} -m app.online_here
# Exit 1 is on purpose (another copy is writing the data, e.g. the website is back): don't start again.
Restart=on-failure
RestartPreventExitStatus=1
RestartSec=30
# Stopping saves first (up to a minute or two on a slow connection).
TimeoutStopSec=180

[Install]
WantedBy=graphical-session.target
"""}


def autostart(on: bool) -> int:
    """Start (or stop starting) at sign-in: a systemd user service on Linux, a LaunchAgent on macOS, a Startup-folder
    file on Windows. Needs the settings remembered (a first `python start.py`), since nobody is there to type them."""
    import subprocess
    if on and not _remembered():
        print("Run python start.py once first, so this computer remembers the three settings.")
        return 1
    files = _autostart_files()
    linux = os.name != "nt" and sys.platform != "darwin"
    if not on:
        if linux:
            subprocess.call(["systemctl", "--user", "disable", UNIT], stderr=subprocess.DEVNULL)
        for path in files:
            path.unlink(missing_ok=True)
        if linux:
            subprocess.call(["systemctl", "--user", "daemon-reload"])
        print("Elakku won't start by itself any more. One that's running now keeps running until you stop it.")
        return 0
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    if linux:
        subprocess.check_call(["systemctl", "--user", "daemon-reload"])
        subprocess.check_call(["systemctl", "--user", "enable", UNIT])
        print(f"Elakku now starts by itself when you sign in. Start it now without signing in again: "
              f"systemctl --user start {UNIT.removesuffix('.service')}  (stop a copy open in a terminal first)")
    else:
        print("Elakku now starts by itself when you sign in to this computer.")
    return 0


def _running() -> bool:
    import httpx
    try:
        return httpx.get(f"http://127.0.0.1:{PORT}/healthz", timeout=3).json().get("holder") == "laptop"
    except (httpx.HTTPError, ValueError):
        return False


def reset_password(email: str) -> int:
    """A one-time link to set a new password, made in the running copy's own data (no Telegram or email needed: only
    someone at this computer can run it). Its data is replaced at the next start, so it must be running now."""
    if not _running():
        print(f"Start Elakku first (python start.py), wait for 'Open http://127.0.0.1:{PORT}', then run this again in a "
              "second terminal.")
        return 1
    os.environ.update({"ELAKKU_HOSTED_ROOT": str(HOME / "data"), "ELAKKU_RUN_DIR": str(HOME / "run")})
    os.environ.pop("ELAKKU_HOSTED", None)
    from .hosted.__main__ import reset_link
    link, problem = reset_link(email, f"http://127.0.0.1:{PORT}")
    if problem:
        print(problem)
        return 1
    print(link + f"It opens in your browser now. Use it only at http://127.0.0.1:{PORT} (this computer), not on the "
                 "website's address. The new password is saved with your data (every 30 minutes, and when you stop "
                 "Elakku), so it also works on the website once that's back.")
    import webbrowser
    webbrowser.open(next(w for w in link.split() if "/reset?token=" in w))
    return 0


def main(argv: list[str]) -> int:
    if "--forget" in argv:
        forget()
        return 0
    if "--autostart" in argv:
        rest = argv[argv.index("--autostart") + 1:]
        return autostart((rest[0] if rest else "on") != "off")
    if "--reset-password" in argv:
        rest = argv[argv.index("--reset-password") + 1:]
        return reset_password(rest[0] if rest else "")
    try:
        print(prepare(take="--take" in argv), flush=True)
    except AlreadyRunning:
        print(f"Elakku is already running on this computer: open http://127.0.0.1:{PORT}")
        return 0
    except ValueError as e:  # a wrong key or dataset: the storage's own words
        print(e)
        print("Nothing was remembered. Run ./online-here.sh again to type them again."
              if not _remembered() else "If the remembered values are wrong: ./online-here.sh --forget, then start again.")
        return 1
    print(f"Open http://127.0.0.1:{PORT} and sign in as on the website. Ctrl+C stops it (it saves first).", flush=True)
    # A fresh process, so the gateway reads the server keys that were just restored (as `python -m app.hosted start`).
    serve = [sys.executable, "-m", "app.hosted", "serve", "--host", "127.0.0.1", "--port", str(PORT)]
    if os.name == "nt":  # Windows has no exec: run it and wait (Ctrl+C reaches both)
        import subprocess
        try:
            return subprocess.call(serve)
        except KeyboardInterrupt:
            return 0
    os.execv(sys.executable, serve)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
