"""Start Elakku on any computer: Windows, macOS, Linux, WSL, or from VS Code (Run ▷). Needs only Python 3.10 to 3.13.

    python start.py mine                   Elakku for one person on this computer, the simplest way to begin: opens
                                           your browser at http://127.0.0.1:8000 (or the next free port) on the
                                           welcome page; your data stays in the Elakku folder of your home folder
                                           (the double-click launchers in install/ use this)
    python start.py mine autostart [on|off]
                                           open that Elakku by itself, quietly, whenever you sign in to this computer
                                           (or stop that), so its daily search and the online Elakku's forms don't wait
    python start.py                        your online Elakku, from its Hugging Face copy, at http://127.0.0.1:8090
    python start.py reset-password [EMAIL] while it runs (in a second terminal): a one-time link to set a new password
    python start.py take                   start even while GitHub's daily run is writing the data
    python start.py forget                 forget the three settings this computer remembered
    python start.py autostart [on|off]     start by itself whenever you sign in to this computer (or stop that)
    python start.py fresh                  a brand-new, empty Elakku for someone else (no Hugging Face needed),
                                           at http://127.0.0.1:8091; the terminal shows the code for the first account
    python start.py update                 get the newest version (git pull), then start
    python start.py forms                  once: add the background browser that fills company application forms
                                           for you (about 200 MB; restart Elakku afterwards)

On Ubuntu, WSL and macOS type `python3` instead of `python`; on Windows type `py`. The first run makes a private Python folder (.venv) here and installs what
Elakku needs; later runs start at once.
"""
import hashlib
import os
import signal
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import venv
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENV = HERE / ".venv"
PY = VENV / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
STAMP = VENV / ".requirements-installed"


def _need_python() -> None:
    if not ((3, 10) <= sys.version_info[:2] <= (3, 13)):
        sys.exit(f"Elakku needs Python 3.10 to 3.13; this is {sys.version.split()[0]}. "
                 "Get 3.12 from https://www.python.org/downloads/ (Windows: tick 'Add python.exe to PATH').")


def _wanted() -> str:
    return hashlib.sha256((HERE / "requirements.txt").read_bytes()).hexdigest()


def install_needed() -> bool:
    """Whether the next start installs (the first time, or requirements.txt changed) or starts at once."""
    return not (PY.exists() and STAMP.exists() and STAMP.read_text().strip() == _wanted())


def _install() -> None:
    """The private Python folder and the packages, when they're missing or requirements.txt changed."""
    wanted = _wanted()
    if not install_needed():
        return
    if not PY.exists():
        print("First run: making a private Python folder (.venv) for Elakku...", flush=True)
        # A .venv left without its Python (the Elakku folder was moved, or the Python it was made from removed)
        # is made again from scratch.
        venv.create(VENV, with_pip=True, clear=VENV.exists())
    print("Installing what Elakku needs (a few minutes, once)...", flush=True)
    subprocess.check_call([str(PY), "-m", "pip", "install", "--quiet", "--upgrade", "pip"])
    subprocess.check_call([str(PY), "-m", "pip", "install", "--quiet", "-r", str(HERE / "requirements.txt")])
    STAMP.write_text(wanted)


def _fresh() -> int:
    """An empty online version on this computer, for trying Elakku or for someone without the owner's data."""
    root = Path(os.environ.get("ELAKKU_FRESH_DIR") or Path.home() / "elakku-fresh")
    port = os.environ.get("ELAKKU_FRESH_PORT", "8091")
    env = {**os.environ, "ELAKKU_HOSTED_ROOT": str(root / "data"), "ELAKKU_RUN_DIR": str(root / "run"),
           "ELAKKU_PUBLIC_URL": f"http://127.0.0.1:{port}", "ELAKKU_TRUST_PROXY": "0"}
    for name in ("ELAKKU_SYNC_REMOTE", "ELAKKU_SYNC_TOKEN", "ELAKKU_SYNC_KEY", "ELAKKU_HOSTED", "ELAKKU_TELEGRAM_TOKEN"):
        env.pop(name, None)  # never the owner's storage or bot
    (root / "data").mkdir(parents=True, exist_ok=True)
    print(f"Open http://127.0.0.1:{port}/signup. The first account needs the setup code in the line below that "
          "starts 'No accounts yet' (shown once, until that account is made). Ctrl+C stops it.", flush=True)
    return _run([str(PY), "-m", "app.hosted", "serve", "--host", "127.0.0.1", "--port", port], env)


def _forms() -> int:
    """The background browser (Playwright's Chromium) that fills company application forms: optional, so the first
    install stays small. On Linux it may also need system libraries: the message says which command adds them."""
    print("Adding the background browser that fills application forms (about 200 MB, once)...", flush=True)
    subprocess.check_call([str(PY), "-m", "pip", "install", "--quiet", "playwright"])
    code = subprocess.call([str(PY), "-m", "playwright", "install", "chromium"])
    if code:
        print("The browser didn't install. On Ubuntu or WSL run this once, then try again:\n"
              f"  sudo {PY} -m playwright install-deps chromium", flush=True)
        return code
    print("Done. Restart Elakku: company forms are now filled on this computer, and you approve each one in Telegram "
          "or on the job's page before it's sent.", flush=True)
    return 0


# ---- `python start.py mine`: one person's Elakku on this computer (what the double-click launchers start) ----------

MINE_PORT = 8000  # the single-user app's usual address; the next free one when something else has it
# Settings of the owner's own copies (online storage, the server's bot, the online gateway) that must never reach
# a newcomer's Elakku, even on a computer where they are set.
NOT_FOR_MINE = ("ELAKKU_SYNC_REMOTE", "ELAKKU_SYNC_TOKEN", "ELAKKU_SYNC_KEY", "ELAKKU_SYNC_HOLDER", "ELAKKU_HOSTED",
                "ELAKKU_TELEGRAM_TOKEN", "ELAKKU_TELEGRAM_CHAT", "ELAKKU_PUBLIC_URL", "ELAKKU_SHARED_DIR",
                "ELAKKU_GATEWAY_SECRET", "ELAKKU_HOSTED_ROOT", "ELAKKU_RUN_DIR")


def mine_home() -> Path:
    """Where this person's Elakku keeps everything: the Elakku folder in their home folder, so a new version (a new
    zip in a new folder) finds the same profile, jobs and CVs. ELAKKU_MINE_DIR chooses another folder."""
    return Path(os.environ.get("ELAKKU_MINE_DIR") or Path.home() / "Elakku").expanduser()


def mine_env(home: Path, port: int, base: dict | None = None) -> dict:
    """The environment the single-user app runs with: its data, CVs and logs under `home`, at `port`."""
    env = dict(os.environ if base is None else base)
    for name in NOT_FOR_MINE:
        env.pop(name, None)
        env.pop("JOBPILOT_" + name[len("ELAKKU_"):], None)  # the old names would bring them back
    env.update({"ELAKKU_DATA_DIR": str(home / "data"), "ELAKKU_OUTPUT_DIR": str(home / "output"),
                "ELAKKU_LOG_DIR": str(home / "logs"), "ELAKKU_PORT": str(port), "PYTHONUTF8": "1",
                "PYTHONUNBUFFERED": "1", "ELAKKU_MINE": "1"})  # ELAKKU_MINE: its daily search runs inside it (app/main.py)
    env.setdefault("PYTHONWARNINGS", "ignore::DeprecationWarning")  # notes for developers, not for this window
    return env


def port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name != "nt":  # as the server does, so a port Elakku itself just let go of counts as free (on Windows
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)  # this would let two programs share one)
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def pick_port(preferred: int, tries: int = 20, free=None) -> int | None:
    """The first free port from `preferred` on, or None when the next `tries` are all taken."""
    free = free or port_free
    return next((p for p in range(preferred, preferred + tries) if free(p)), None)


def answer(url: str, timeout: float = 3) -> str | None:
    """What the address answers (any HTTP answer, an error page too, counts), or None when nothing answers there."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return r.read(200_000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.read(200_000).decode("utf-8", "replace") if e.fp else ""
    except (OSError, ValueError):
        return None


def is_elakku(port: int, ask=None) -> bool:
    body = (ask or answer)(f"http://127.0.0.1:{port}/")
    return bool(body) and "Elakku" in body


def _quiet() -> bool:
    """No browser: the launchers' check (ELAKKU_LAUNCHER_CHECK=1, used in CI) or ELAKKU_NO_BROWSER=1."""
    return os.environ.get("ELAKKU_LAUNCHER_CHECK") == "1" or os.environ.get("ELAKKU_NO_BROWSER") == "1"


def app_browser(env=os.environ, exists=os.path.exists, which=None, system: str = "") -> str:
    """Chrome, Edge, Chromium or Brave, if installed: Elakku then opens in its own window like an app, with no tabs
    or address bar (`--app`). "" when there's none, or with ELAKKU_APP_WINDOW=0 (then the usual browser opens)."""
    import shutil
    which = which or shutil.which
    system = system or ("windows" if os.name == "nt" else "mac" if sys.platform == "darwin" else "linux")
    if env.get("ELAKKU_APP_WINDOW") == "0":
        return ""
    if system == "windows":
        roots = [env.get(k, "") for k in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
        found = [root.rstrip("\\") + "\\" + sub for root in roots if root for sub in (
            r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe",
            r"BraveSoftware\Brave-Browser\Application\brave.exe")]
    elif system == "mac":
        found = [f"/Applications/{a}.app/Contents/MacOS/{a}" for a in ("Google Chrome", "Microsoft Edge", "Chromium", "Brave Browser")]
    else:
        found = [which(n) or "" for n in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
                                          "microsoft-edge", "brave-browser")]
    return next((f for f in found if f and exists(f)), "")


def open_browser(url: str) -> bool:
    if _quiet():
        return False
    if sys.platform.startswith("linux") and not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False  # no desktop: a text browser would take over this window
    app = app_browser()
    if app:
        try:  # its own window, like an app; the browser keeps running if this window closes
            subprocess.Popen([app, f"--app={url}"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=os.name != "nt")
            return True
        except OSError:
            pass
    import webbrowser
    try:
        return webbrowser.open(url)
    except Exception:
        return False


def wait_until_up(url: str, proc, seconds: float = 300, ask=None, sleep=None) -> bool:
    """True once the address answers; False when the server stopped first or `seconds` went by."""
    ask, sleep = ask or answer, sleep or time.sleep
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if ask(url, 2) is not None:
            return True
        if proc.poll() is not None:
            return False
        sleep(0.5)
    return False


def _die_with_parent() -> None:
    """Linux: the server stops even when the launcher itself is killed outright (runs in the server's process)."""
    try:
        import ctypes
        ctypes.CDLL(None).prctl(1, signal.SIGTERM)  # PR_SET_PDEATHSIG
    except Exception:
        pass


def _interrupt(signum, frame):
    raise KeyboardInterrupt


def _stop(proc) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            proc.kill()


def pdf_ready() -> bool:
    """Whether this computer can make the CV PDFs: WeasyPrint with its system library, or the background browser."""
    probe = ("import importlib.util, sys\n"
             "try:\n    import weasyprint\n    sys.exit(0)\nexcept (OSError, ImportError):\n    pass\n"
             "sys.exit(0 if importlib.util.find_spec('playwright') else 1)")
    return subprocess.call([str(PY), "-c", probe], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) == 0


def _mine() -> int:
    check = os.environ.get("ELAKKU_LAUNCHER_CHECK") == "1"
    preferred = int(os.environ.get("ELAKKU_MINE_PORT") or MINE_PORT)
    if not check and not port_free(preferred) and is_elakku(preferred):
        url = f"http://127.0.0.1:{preferred}"
        print(f"Elakku is already running at {url} (in another window). Opening it; you can close this window.",
              flush=True)
        open_browser(url)
        return 0
    port = pick_port(preferred)
    if port is None:
        print(f"Ports {preferred} to {preferred + 19} are all in use by other programs. Close some programs or "
              "restart the computer, then start Elakku again.", flush=True)
        return 1
    home = mine_home()
    for sub in ("data", "output", "logs"):
        (home / sub).mkdir(parents=True, exist_ok=True)
    if not check and not pdf_ready():  # Windows and macOS have no Pango: CVs are printed by the browser instead
        print("Getting the PDF maker ready (the background browser, about 200 MB, once)...", flush=True)
        _forms()
    url = f"http://127.0.0.1:{port}"
    print(f"Starting Elakku (your data stays in {home})...", flush=True)
    if os.name != "nt":  # closing the window (SIGHUP) or a plain kill stops the server with this launcher
        for sig in (signal.SIGHUP, signal.SIGTERM):
            signal.signal(sig, _interrupt)
    proc = subprocess.Popen([str(PY), "-m", "app.main"], cwd=HERE, env=mine_env(home, port),
                            preexec_fn=_die_with_parent if sys.platform.startswith("linux") else None)
    try:
        if not wait_until_up(url + "/sw.js", proc):
            _stop(proc)
            print(f"Elakku didn't start. What went wrong is in the lines above and in {home / 'logs'}. "
                  "Start it again; if it keeps failing, ask for help with those lines.", flush=True)
            return 1
        if check:
            print(f"OK: Elakku answered at {url}", flush=True)
            _stop(proc)
            return 0
        print(f"\nElakku is running at {url}\nKeep this window open; close it (or press Ctrl+C) to stop Elakku.\n",
              flush=True)
        if not open_browser(url):
            print(f"Open {url} in your web browser.", flush=True)
        return proc.wait()
    except KeyboardInterrupt:  # Ctrl+C reaches the server too, which saves and stops
        _stop(proc)
        print("Elakku stopped.", flush=True)
        return 0


def _run(cmd: list[str], env: dict | None = None) -> int:
    """Becomes the server (so stopping this stops it); Windows has no such thing, so there it runs and waits."""
    if os.name != "nt":
        os.chdir(HERE)
        os.execve(cmd[0], cmd, env if env is not None else dict(os.environ))
    try:
        return subprocess.call(cmd, cwd=HERE, env=env)
    except KeyboardInterrupt:  # Ctrl+C reaches the server too, which saves and stops
        return 0


def main(argv: list[str]) -> int:
    _need_python()
    os.environ.setdefault("PYTHONUTF8", "1")  # Windows consoles otherwise can't print some of Elakku's messages
    what = argv[0] if argv else "start"
    if what in ("-h", "--help", "help"):
        print(__doc__)
        return 0
    if what == "update":
        subprocess.call(["git", "pull", "--ff-only"], cwd=HERE)
        what, argv = "start", argv[1:]
    if what == "mine" and argv[1:2] == ["autostart"]:  # open by itself at sign-in (app/autostart.py)
        _install()
        return _run([str(PY), "-m", "app.autostart", *argv[2:3]])
    if what == "mine":
        if install_needed():
            print("Getting Elakku ready the first time: about 3 minutes (it downloads about 200 MB). Later starts take "
                  "a few seconds.", flush=True)
        try:
            _install()
        except (subprocess.CalledProcessError, OSError) as e:
            print(f"\nGetting Elakku ready didn't finish ({e}). Check that this computer is online, then start Elakku "
                  "again: it carries on from where it stopped.", flush=True)
            return 1
        return _mine()
    _install()
    if what == "fresh":
        return _fresh()
    if what == "forms":
        return _forms()
    flags = {"start": [], "take": ["--take"], "forget": ["--forget"], "reset-password": ["--reset-password", *argv[1:2]],
             "autostart": ["--autostart", *argv[1:2]]}
    if what not in flags:
        print(__doc__)
        return 2
    return _run([str(PY), "-m", "app.online_here", *flags[what]])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
