"""Sprint 14 on a real Windows, macOS or Linux machine (the "Runs anywhere" workflow, after a launcher installed
Elakku). Run with the Python inside .venv:

    .venv/bin/python scripts/check_autostart.py        (Windows: .venv\\Scripts\\python.exe scripts\\check_autostart.py)

1. `python start.py mine autostart on` writes what opens Elakku at sign-in (Startup folder, LaunchAgent or systemd
   user service), and `off` removes it again.
2. The double-click Elakku starts its daily search itself (no crontab needed: decision 109).
3. The desktop notification command runs (a toast on Windows); a machine with no desktop session may not show it,
   so that is reported, not failed.
Changes nothing it doesn't undo; meant for throwaway CI machines."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
os.chdir(HERE)


def switch(state: str) -> str:
    out = subprocess.run([sys.executable, "start.py", "mine", "autostart", state], capture_output=True, text=True,
                         timeout=300)
    print(f"start.py mine autostart {state}: exit {out.returncode}: {out.stdout.strip()} {out.stderr.strip()[-400:]}")
    if out.returncode != 0:
        sys.exit(f"autostart {state} failed")
    return out.stdout


def main() -> int:
    from app import autostart
    path, = autostart.files()
    said = switch("on")
    if not path.exists() or "opens by itself" not in said:
        sys.exit(f"Nothing was written at {path}")
    text = path.read_text()
    if "start.py" not in text or "mine" not in text or "ELAKKU_NO_BROWSER" not in text:
        sys.exit(f"{path} doesn't start Elakku quietly:\n{text}")
    print(f"On: {path}")
    switch("off")
    if path.exists():
        sys.exit(f"{path} is still there after off")
    print("Off: removed")

    os.environ["ELAKKU_MINE"] = "1"
    for name in ("DATA_DIR", "OUTPUT_DIR", "LOG_DIR"):
        os.environ[f"ELAKKU_{name}"] = tempfile.mkdtemp(prefix=f"elakku-{name.lower()}-")
    from app import main as app
    if not app.daily_in_app():
        sys.exit("The double-click Elakku doesn't start its own daily search")
    print("The daily search runs inside Elakku: yes" + (" (no crontab on this computer)" if os.name == "nt" else ""))

    from app.discover import desktop_notify
    shown = desktop_notify("Elakku: a check", "A test notification from the Runs anywhere workflow.")
    print("Desktop notification:", "shown" if shown else "not shown (this machine may have no desktop session)")
    print("OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
