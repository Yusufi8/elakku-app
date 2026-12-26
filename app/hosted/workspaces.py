"""One Elakku process per person, each with its own database, profile and files.

A workspace starts on the person's first request (about a second, much longer on a small host) and stops after
IDLE_MINUTES without use, except the KEEP_WARM most recently used ones, which also start when the server does. It listens on a Unix socket in RUN_DIR that only the gateway talks to, and answers only requests
that carry its own secret (made from the gateway's, so one workspace can't speak to another's socket or send on
another account's behalf). Nothing is shared between workspaces except the server's local AI.
"""
import asyncio
import hashlib
import hmac
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import httpx

from ..config import ROOT, log
from .config import GATEWAY_SECRET, IDLE_MINUTES, KEEP_WARM, MAX_WORKSPACES, RUN_DIR, USERS_DIR

START_TIMEOUT = 45  # seconds; a busy server can be slow to start a process

# The only parts of the server's environment a workspace gets. Everything else (payment keys, the inbound
# email secret, backup remotes, ELAKKU_* settings meant for the gateway) stays with the gateway.
PASS_THROUGH = {"PATH", "HOME", "LANG", "LANGUAGE", "TZ", "TMPDIR", "PYTHONPATH", "PYTHONUNBUFFERED", "VIRTUAL_ENV",
                "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY",
                "http_proxy", "https_proxy", "no_proxy", "OLLAMA_URL", "OLLAMA_MODEL",
                # Windows: without SYSTEMROOT a Python child can't even open a network connection (WinError 10106)
                "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "TEMP", "TMP", "USERPROFILE", "APPDATA",
                "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "HOMEDRIVE", "HOMEPATH", "NUMBER_OF_PROCESSORS"}
SHARED_SETTINGS = ("APP_NAME", "PUBLIC_URL", "TELEGRAM_TOKEN", "BROWSER_URL", "BROWSER_SECRET")  # BROWSER_*: app/cloudbrowser.py  # server-wide settings every workspace needs


def home(uid: int) -> Path:
    return USERS_DIR / str(int(uid))


def workspace_secret(uid: int) -> str:
    """This account's own secret: what its workspace answers to and signs with, and its stored values' key."""
    return hmac.new(GATEWAY_SECRET.encode(), f"workspace:{int(uid)}".encode(), hashlib.sha256).hexdigest()


_relocked: set[int] = set()


def _own_key(uid: int) -> None:
    """Once per account per start: values it stored under the server's shared key move to its own (December 2026)."""
    if uid in _relocked:
        return
    from ..connectors import secrets
    try:
        moved = secrets.relock(home(uid) / "data" / "secrets.json", GATEWAY_SECRET, workspace_secret(uid))
        if moved:
            log.info("Workspace %s: %s stored value(s) moved to its own key", uid, moved)
        _relocked.add(uid)
    except (OSError, ValueError) as e:
        log.warning("Workspace %s: stored values not moved to its own key (%s)", uid, type(e).__name__)


def env_for(uid: int) -> dict:
    """Environment for anything that runs as this person: the workspace, the daily search."""
    h = home(uid)
    for sub in ("data", "output", "logs"):
        (h / sub).mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if k in PASS_THROUGH or k.startswith("LC_")}
    for name in SHARED_SETTINGS:  # app/__init__.py has already copied any older JOBPILOT_ value to the ELAKKU_ name
        value = os.environ.get("ELAKKU_" + name)
        if value:
            env["ELAKKU_" + name] = value
    from . import store
    user = store.get(uid)
    if user and user["tg_chat"]:
        env["ELAKKU_TELEGRAM_CHAT"] = user["tg_chat"]  # where this person's alerts go
    if user and user["wa_number"]:
        env["ELAKKU_WHATSAPP"] = "1"  # alerts also go to WhatsApp, through the gateway (app/whatsapp.py)
    from . import whatsapp
    if whatsapp.configured():
        env["ELAKKU_WHATSAPP_OFFERED"] = "1"  # the server has a WhatsApp number: the setup list offers it
    env["ELAKKU_UID"] = str(uid)
    if user and user["admin"]:
        env["ELAKKU_OWNER"] = "1"  # the server's owner: sets up its relay (app/relay.py)
    if user and user["admin"] and os.environ.get("ELAKKU_RELAY_CONFIG"):
        env["ELAKKU_RELAY_CONFIG"] = os.environ["ELAKKU_RELAY_CONFIG"]  # the owner's swipe deck (app/relay.py)
    if os.environ.get("ELAKKU_SYNC_HOLDER") == "laptop" or os.environ.get("ELAKKU_LOCAL_BROWSER") == "1":
        env["ELAKKU_LOCAL_BROWSER"] = "1"  # a real computer with a browser: forms are filled here (app/autoapply.py)
        for name in ("PLAYWRIGHT_BROWSERS_PATH", "DISPLAY", "XDG_RUNTIME_DIR"):
            if os.environ.get(name):
                env[name] = os.environ[name]
    env["ELAKKU_GATEWAY_URL"] = os.environ.get("ELAKKU_GATEWAY_URL", "http://127.0.0.1:8080")
    _own_key(uid)
    env.update({"ELAKKU_HOSTED": "1", "ELAKKU_GATEWAY_SECRET": workspace_secret(uid),
                "ELAKKU_DATA_DIR": str(h / "data"), "ELAKKU_OUTPUT_DIR": str(h / "output"),
                "ELAKKU_SHARED_DIR": str(USERS_DIR.parent / "shared"),
                "ELAKKU_LOG_DIR": str(h / "logs"), "OLLAMA_URL": os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")})
    return env


class Workspaces:
    def __init__(self):
        self.procs: dict[int, subprocess.Popen] = {}
        self.clients: dict[int, httpx.AsyncClient] = {}
        self.last_used: dict[int, float] = {}
        self.locks: dict[int, asyncio.Lock] = {}

    def socket(self, uid: int) -> Path:
        return RUN_DIR / f"u{int(uid)}.sock"

    # Windows has no unix sockets for uvicorn: there each workspace listens on its own port on 127.0.0.1 instead
    # (requests still need the workspace's own secret, x-elakku-gateway).
    TCP = os.name == "nt"

    @staticmethod
    def _free_port() -> int:
        import socket
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    def running(self, uid: int) -> bool:
        p = self.procs.get(uid)
        return p is not None and p.poll() is None

    async def client(self, uid: int) -> httpx.AsyncClient:
        """A client connected to this person's workspace, starting it if needed."""
        self.last_used[uid] = time.time()
        lock = self.locks.setdefault(uid, asyncio.Lock())
        async with lock:
            if not self.running(uid):
                await self._start(uid)
        return self.clients[uid]

    async def _start(self, uid: int) -> None:
        await self._make_room()
        sock = self.socket(uid)
        sock.unlink(missing_ok=True)
        h = home(uid)
        env = env_for(uid)  # makes the logs folder, so even the first start's errors are kept
        out = open(h / "logs" / "workspace.log", "ab") if (h / "logs").exists() else subprocess.DEVNULL
        if self.TCP:
            port = self._free_port()
            where, extra = ["--host", "127.0.0.1", "--port", str(port)], {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
            transport, base = httpx.AsyncHTTPTransport(), f"http://127.0.0.1:{port}"
        else:
            where, extra = ["--uds", str(sock)], {"start_new_session": True}
            transport, base = httpx.AsyncHTTPTransport(uds=str(sock)), "http://workspace"
        self.procs[uid] = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "app.main:app", *where, "--log-level", "warning",
             "--no-access-log", "--timeout-keep-alive", "30"],
            cwd=ROOT, env=env, stdout=out, stderr=subprocess.STDOUT, **extra)
        if out is not subprocess.DEVNULL:
            out.close()  # the child keeps its own copy
        old = self.clients.pop(uid, None)
        if old:
            await old.aclose()
        client = httpx.AsyncClient(transport=transport, base_url=base,
                                   timeout=httpx.Timeout(330, connect=5), headers={"x-elakku-gateway": workspace_secret(uid)})
        deadline = time.time() + START_TIMEOUT
        while time.time() < deadline:
            if self.procs[uid].poll() is not None:
                break
            if self.TCP or sock.exists():
                try:
                    if (await client.get("/sw.js")).status_code == 200:
                        self.clients[uid] = client
                        log.info("Workspace %s started (pid %s)", uid, self.procs[uid].pid)
                        return
                except httpx.TransportError:
                    pass
            await asyncio.sleep(0.15)
        await client.aclose()
        self.stop(uid)
        raise RuntimeError(f"Workspace {uid} did not start; see {h / 'logs' / 'workspace.log'}")

    async def _make_room(self) -> None:
        live = [u for u in self.procs if self.running(u)]
        while len(live) >= MAX_WORKSPACES:
            oldest = min(live, key=lambda u: self.last_used.get(u, 0))
            self.stop(oldest)
            live.remove(oldest)

    def stop(self, uid: int) -> None:
        p = self.procs.pop(uid, None)
        if p and p.poll() is None and self.TCP:
            p.terminate()
            try:
                p.wait(timeout=10)
            except subprocess.TimeoutExpired:
                p.kill()
            log.info("Workspace %s stopped", uid)
        elif p and p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
                p.wait(timeout=10)
            except (ProcessLookupError, subprocess.TimeoutExpired):
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            log.info("Workspace %s stopped", uid)
        self.socket(uid).unlink(missing_ok=True)

    def stop_idle(self) -> None:
        """Stop workspaces unused for IDLE_MINUTES, but keep the KEEP_WARM most recent ones: starting a workspace
        again takes a while on a small host, and the people using it now come back soonest."""
        cutoff = time.time() - IDLE_MINUTES * 60
        recent = sorted((u for u in self.procs if self.running(u)), key=lambda u: -self.last_used.get(u, 0))[:KEEP_WARM]
        for uid in [u for u in list(self.procs) if self.last_used.get(u, 0) < cutoff and u not in recent]:
            self.stop(uid)

    async def warm(self, uids: list[int]) -> None:
        """Start these workspaces ahead of their first request (the server just started)."""
        for uid in uids[:KEEP_WARM]:
            try:
                await self.client(uid)
            except Exception:
                log.exception("Couldn't start workspace %s ahead of time", uid)

    def stop_all(self) -> None:
        for uid in list(self.procs):
            self.stop(uid)

    def erase(self, uid: int) -> None:
        """Delete account: stop the workspace and remove every file that belongs to the person."""
        self.stop(uid)
        self.clients.pop(uid, None)
        shutil.rmtree(home(uid), ignore_errors=True)
