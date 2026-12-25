"""End-to-end check that Elakku runs on this computer (used by .github/workflows/anywhere.yml on Windows, macOS and
Linux): `python start.py fresh` in an empty folder, the first account with the setup code, its workspace, the
reset-password link, and signing in with the new password.

    python scripts/smoke_anywhere.py
"""
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent.parent
PORT = "8093"
BASE = f"http://127.0.0.1:{PORT}"


def main() -> int:
    root = Path(tempfile.mkdtemp(prefix="elakku-smoke-"))
    env = {**os.environ, "ELAKKU_FRESH_DIR": str(root), "ELAKKU_FRESH_PORT": PORT, "PYTHONUNBUFFERED": "1"}
    server = subprocess.Popen([sys.executable, "start.py", "fresh"], cwd=HERE, env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True)
    lines: list[str] = []
    threading.Thread(target=lambda: [lines.append(l) or print("  |", l.rstrip()) for l in server.stdout], daemon=True).start()
    try:
        code = ""
        for _ in range(900):  # the first run installs packages
            m = re.search(r"setup code (\w{4}-\w{4}-\w{4})", "".join(lines))
            if m:
                code = m.group(1).rstrip(".,")
                break
            if server.poll() is not None:
                raise SystemExit("The server stopped before it was ready.")
            time.sleep(1)
        assert code, "no setup code in the server's output"
        for _ in range(60):
            try:
                if httpx.get(BASE + "/healthz", timeout=3).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(1)
        email, first = "smoke@example.test", secrets.token_urlsafe(12)
        with httpx.Client(base_url=BASE, timeout=120, follow_redirects=True) as c:
            r = c.post("/signup", data={"invite": code, "name": "Smoke", "email": email, "password": first,
                                        "confirm": first, "adult": "1", "agree": "1"})
            assert r.status_code == 200 and "/login" not in str(r.url), f"sign-up failed: {r.status_code} " + " ".join(re.findall(r"class=\"notice[^\"]*\">([^<]+)", r.text))
            r = c.get("/")  # starts this account's workspace (a unix socket, or a local port on Windows)
            assert r.status_code == 200, f"dashboard: {r.status_code}"
            print("OK: signed up and opened the dashboard")
        out = subprocess.run([sys.executable, "-m", "app.hosted", "reset-password", "--port", PORT], cwd=HERE,
                             env={**env, "ELAKKU_HOSTED_ROOT": str(root / "data"), "ELAKKU_RUN_DIR": str(root / "run"),
                                  "ELAKKU_PUBLIC_URL": BASE}, capture_output=True, text=True)
        link = re.search(r"(http\S+/reset\?token=\S+)", out.stdout)
        assert link, f"no reset link: {out.stdout} {out.stderr}"
        token = link.group(1).split("token=")[1]
        second = secrets.token_urlsafe(12)
        with httpx.Client(base_url=BASE, timeout=60, follow_redirects=True) as c:
            r = c.post("/reset", data={"token": token, "password": second, "confirm": second})
            assert r.status_code == 200 and "/reset" not in str(r.url), f"reset failed: {r.status_code} {r.url}"
        with httpx.Client(base_url=BASE, timeout=60, follow_redirects=True) as c:
            r = c.post("/login", data={"email": email, "password": second, "next": "/"})
            assert "/login" not in str(r.url), "the new password didn't sign in"
        with httpx.Client(base_url=BASE, timeout=60, follow_redirects=True) as c:
            r = c.post("/login", data={"email": email, "password": first, "next": "/"})
            assert "/login" in str(r.url), "the old password still signs in"
        print("OK: reset-password link set a new password, and it signs in")
        return 0
    except AssertionError:
        for log in root.rglob("workspace.log"):  # why a workspace didn't start
            print(f"--- {log}\n{log.read_text(errors='replace')[-4000:]}")
        raise
    finally:
        if os.name == "nt":  # start.py waits on the server there: stop both
            subprocess.call(["taskkill", "/T", "/F", "/PID", str(server.pid)], stdout=subprocess.DEVNULL)
        else:
            server.terminate()
        try:
            server.wait(timeout=20)
        except subprocess.TimeoutExpired:
            server.kill()


if __name__ == "__main__":
    sys.exit(main())
