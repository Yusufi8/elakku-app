"""Start your own Elakku (`python start.py mine`) by itself when you sign in to this computer, or stop that.

    python start.py mine autostart [on|off]     (or the tick box on Job search and Connections → Online)

Windows: a small file in the Startup folder (Elakku opens minimised in the taskbar; closing that window stops it until
you sign in again). macOS: a LaunchAgent. Linux: a systemd user service. No browser window opens: Elakku runs quietly,
so the daily search and the online Elakku's forms and AI reads don't wait for you to open it. It uses the same data
folder and port as when you start it yourself. (The online copy on this computer has its own: `python start.py
autostart`, app/online_here.py.) Standard library only, so start.py can use it before anything is installed."""
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
UNIT = "elakku-mine.service"
LABEL = "com.elakku.mine"
CMD = "Elakku-mine.cmd"
CARRIED = ("ELAKKU_MINE_DIR", "ELAKKU_MINE_PORT")  # chosen by the person: the started Elakku keeps them


def system() -> str:
    return "windows" if os.name == "nt" else "mac" if sys.platform == "darwin" else "linux"


def _python() -> Path:
    """The Python inside Elakku's .venv (the one start.py made), else the one running now."""
    venv = HERE / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    return venv if venv.exists() else Path(sys.executable)


def files(kind: str = "", home: Path | None = None, env: dict | None = None, here: Path | None = None,
          python: Path | str | None = None) -> dict[Path, str]:
    """What makes your own Elakku start at sign-in on this kind of computer: path → contents."""
    kind, env = kind or system(), os.environ if env is None else env
    here, py = Path(here or HERE), str(python or _python())
    home = Path(home or Path.home())
    carried = {k: env[k] for k in CARRIED if env.get(k)}
    if kind == "windows":
        startup = Path(env.get("APPDATA") or home / "AppData/Roaming") / "Microsoft/Windows/Start Menu/Programs/Startup"
        lines = ["@echo off", "rem Your own Elakku, started when you sign in. Stop this: py start.py mine autostart off",
                 f'cd /d "{here}"', 'set "ELAKKU_NO_BROWSER=1"', *[f'set "{k}={v}"' for k, v in carried.items()],
                 f'start "Elakku" /min "{py}" start.py mine']
        return {startup / CMD: "\r\n".join(lines) + "\r\n"}
    if kind == "mac":
        extra = "".join(f"<key>{k}</key><string>{_xml(v)}</string>" for k, v in carried.items())
        return {home / "Library/LaunchAgents" / f"{LABEL}.plist": f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>{LABEL}</string>
  <key>ProgramArguments</key><array><string>{_xml(py)}</string><string>start.py</string><string>mine</string></array>
  <key>WorkingDirectory</key><string>{_xml(str(here))}</string>
  <key>EnvironmentVariables</key><dict><key>ELAKKU_NO_BROWSER</key><string>1</string>{extra}</dict>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>{_xml(str(home / "Library/Logs/elakku-mine.log"))}</string>
  <key>StandardErrorPath</key><string>{_xml(str(home / "Library/Logs/elakku-mine.log"))}</string>
</dict></plist>
"""}
    envs = "".join(f'Environment="{k}={v}"\n' for k, v in carried.items())
    return {home / ".config/systemd/user" / UNIT: f"""# Your own Elakku (python start.py mine), started when you sign in.
# Off: python3 start.py mine autostart off    Logs: journalctl --user -u {UNIT.removesuffix('.service')}
[Unit]
Description=Elakku, your own (python start.py mine)
After=graphical-session.target network-online.target
PartOf=graphical-session.target

[Service]
WorkingDirectory={here}
Environment="ELAKKU_NO_BROWSER=1"
{envs}ExecStart="{py}" start.py mine
Restart=on-failure
RestartSec=30
TimeoutStopSec=60

[Install]
WantedBy=graphical-session.target
"""}


def _xml(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def enabled(kind: str = "", home: Path | None = None, env: dict | None = None) -> bool:
    return any(p.exists() for p in files(kind, home, env))


def switch(on: bool, kind: str = "", home: Path | None = None, env: dict | None = None, run=subprocess.call) -> str:
    """Turn it on or off; returns what to tell the person. `run` is how systemctl is called (tests pass a fake)."""
    kind = kind or system()
    made = files(kind, home, env)
    if kind == "linux" and not on:
        run(["systemctl", "--user", "disable", UNIT], stderr=subprocess.DEVNULL)
    for path, text in made.items():
        if on:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, newline="") if kind == "windows" else path.write_text(text)
        else:
            path.unlink(missing_ok=True)
    if kind == "linux":
        run(["systemctl", "--user", "daemon-reload"], stderr=subprocess.DEVNULL)
        if on:
            run(["systemctl", "--user", "enable", UNIT], stderr=subprocess.DEVNULL)
    if not on:
        return "Elakku won't open by itself any more. One that's open now keeps running until you close it."
    where = (" It sits minimised in the taskbar; closing that window stops it until you sign in again."
             if kind == "windows" else "")
    return "Elakku now opens by itself, quietly, when you sign in to this computer." + where


def main(argv: list[str]) -> int:
    on = (argv[0] if argv else "on") != "off"
    print(switch(on))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
