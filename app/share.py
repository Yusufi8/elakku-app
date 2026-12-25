"""Use Elakku from your phone anywhere: a private https link to this computer, made by a Cloudflare quick tunnel
(free, no account; `cloudflared`, downloaded once from Cloudflare's own GitHub releases into the data folder).

The link works while this computer and Elakku are on, changes each time sharing starts (it's sent to your Telegram
chat), and needs your password: a browser that comes through the link is never treated as "this computer"
(app/auth.py). Cloudflare calls quick tunnels a testing service with no uptime promise; for an address that never
changes, put Elakku online (deploy/render/README.md).
"""
import os
import platform
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

from .config import DATA_DIR, log

TOOL = DATA_DIR / "tools" / ("cloudflared.exe" if os.name == "nt" else "cloudflared")
RELEASES = "https://github.com/cloudflare/cloudflared/releases/latest/download/"
LINK = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")
_state: dict = {"url": "", "error": "", "since": "", "proc": None}
_lock = threading.Lock()


def asset() -> str:
    """cloudflared's file for this computer (Cloudflare's release names)."""
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "arm" if machine.startswith("arm") else "amd64"
    if os.name == "nt":
        return "cloudflared-windows-amd64.exe"
    if sys.platform == "darwin":
        return f"cloudflared-darwin-{'arm64' if arch == 'arm64' else 'amd64'}.tgz"
    return f"cloudflared-linux-{arch}"


def download() -> Path:
    """Get cloudflared once (about 35 MB) from Cloudflare's GitHub releases."""
    if TOOL.exists():
        return TOOL
    TOOL.parent.mkdir(parents=True, exist_ok=True)
    name = asset()
    tmp = TOOL.with_suffix(".download")
    with httpx.stream("GET", RELEASES + name, follow_redirects=True, timeout=httpx.Timeout(30, read=300)) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_bytes():
                f.write(chunk)
    if name.endswith(".tgz"):  # macOS: the program inside a small archive
        import tarfile
        with tarfile.open(tmp) as tar:
            member = next(m for m in tar.getmembers() if m.name.endswith("cloudflared") and m.isfile())
            with tar.extractfile(member) as src, open(TOOL, "wb") as dst:
                dst.write(src.read())
        tmp.unlink()
    else:
        tmp.replace(TOOL)
    TOOL.chmod(0o755)
    return TOOL


def host() -> str:
    """The private link's host name while sharing is on ("" otherwise): app/auth.py lets it in."""
    return re.sub(r"^https://", "", _state["url"]) if _running() else ""


def _running() -> bool:
    p = _state.get("proc")
    return bool(p and p.poll() is None)


def status() -> dict:
    return {"on": _running() and bool(_state["url"]), "starting": _running() and not _state["url"],
            "url": _state["url"] if _running() else "", "error": _state["error"], "since": _state["since"]}


def start(port: int, notify=None) -> dict:
    """Start sharing http://127.0.0.1:<port>; returns at once, the link appears within about half a minute."""
    with _lock:
        if _running():
            return status()
        _state.update(url="", error="", since="")
        try:
            tool = download()
        except (httpx.HTTPError, OSError, StopIteration) as e:
            _state["error"] = f"Couldn't get Cloudflare's tunnel program ({type(e).__name__}). Check the internet and try again."
            return status()
        proc = subprocess.Popen([str(tool), "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        _state["proc"] = proc

    def watch():
        for line in proc.stderr:  # cloudflared prints the link in its log
            m = LINK.search(line)
            if m and not _state["url"]:
                _state.update(url=m.group(0), since=time.strftime("%H:%M"))
                log.info("Sharing this Elakku at %s", _state["url"])
                if notify:
                    try:
                        notify("📱 Your private Elakku link",
                               f"{_state['url']}\nOpen it on your phone and sign in with your Elakku password. It works "
                               "while this computer is on, and changes next time sharing starts.")
                    except Exception as e:
                        log.info("Share link not sent to the chat: %s", e)
        if not _state["url"]:
            _state["error"] = "Cloudflare didn't give a link. Try again in a minute."
    threading.Thread(target=watch, daemon=True, name="share").start()
    return status()


def stop() -> None:
    with _lock:
        p = _state.get("proc")
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
        _state.update(proc=None, url="", since="")


if __name__ == "__main__":  # python -m app.share 8090: share any Elakku on this computer (the laptop copy too)
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8000
    from . import telegram
    start(port, notify=telegram.notify)
    for _ in range(60):
        if status()["url"] or status()["error"]:
            break
        time.sleep(1)
    print(status()["url"] or status()["error"] or "Still starting…", flush=True)
    try:
        while _running():
            time.sleep(5)
    except KeyboardInterrupt:
        stop()
