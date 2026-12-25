"""The online version end to end: real gateway, real workspace processes, a throwaway data folder."""
import atexit
import io
import os
import shutil
import tempfile
import zipfile
from email.message import EmailMessage

import pytest

ROOT = tempfile.mkdtemp(prefix="jp-hosted-")
atexit.register(shutil.rmtree, ROOT, True)  # at the very end: other test modules (test_billing) share this folder
os.environ.update({"ELAKKU_HOSTED_ROOT": ROOT, "ELAKKU_INBOUND_DOMAIN": "in.example.test",
                   "ELAKKU_INBOUND_SECRET": "inbound-test-secret", "ELAKKU_TRUST_PROXY": "0"})

from fastapi.testclient import TestClient  # noqa: E402

from app.hosted import gateway, jobs, store  # noqa: E402
from tests.test_gmail import LINKEDIN_ALERT_HTML  # noqa: E402

PASSWORD = "correct horse battery"


def signup(client, code, email, name="Asha"):
    return client.post("/signup", data={"invite": code, "name": name, "email": email, "password": PASSWORD,
                                        "confirm": PASSWORD, "adult": "1", "agree": "1"}, follow_redirects=False)


@pytest.fixture(scope="module")
def app():
    with TestClient(gateway.app) as c:
        yield c
    gateway.workspaces.stop_all()


def test_signup_needs_a_fresh_invite_and_consent(app):
    c = TestClient(gateway.app)
    assert c.get("/", follow_redirects=False).headers["location"] == "/login?next=/"
    signup(TestClient(gateway.app), store.create_invite(), "owner@example.com")  # an account exists: invites are needed
    code = store.create_invite("test")
    r = c.post("/signup", data={"invite": code, "name": "X", "email": "x@example.com", "password": PASSWORD,
                                "confirm": PASSWORD, "agree": "1"})
    assert r.status_code == 400 and "18 or over" in r.text
    assert signup(c, "nope-nope-nope", "x@example.com").status_code == 400
    assert signup(c, code, "x@example.com").headers["location"] == "/setup"
    assert signup(TestClient(gateway.app), code, "y@example.com").status_code == 400  # used up
    assert "Your Name" in c.get("/profile").text or c.get("/setup").status_code == 200


def test_each_person_sees_only_their_own_jobs(app):
    a, b = TestClient(gateway.app), TestClient(gateway.app)
    signup(a, store.create_invite(), "asha@example.com")
    signup(b, store.create_invite(), "ben@example.com", "Ben")
    r = a.post("/jobs/new", data={"title": "Odoo Developer", "company": "Acme Secret Co", "description": "Python"},
               follow_redirects=False)
    assert r.status_code == 303 and "Acme Secret Co" in a.get("/jobs").text
    assert "Acme Secret Co" not in b.get("/jobs").text
    # A request can't pretend to come from the gateway, or reach laptop-only pages.
    assert "Acme Secret Co" not in b.get("/jobs", headers={"x-elakku-gateway": "guess", "x-elakku-user": "asha@example.com"}).text
    assert a.get("/connections/devices").status_code == 404
    assert "in.example.test" in a.get("/connections").text


def test_forwarded_alert_becomes_jobs(app):
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), "fwd@example.com")
    user = store.by_email("fwd@example.com")
    msg = EmailMessage()
    msg["From"], msg["Subject"], msg["Message-ID"] = "LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>", "Odoo Developer: 2 new jobs", "<a1@linkedin.com>"
    msg.set_content("alert"); msg.add_alternative(LINKEDIN_ALERT_HTML, subtype="html")
    url = f"/inbound/u-{user['inbox']}"
    assert c.post(url, content=bytes(msg)).status_code == 403  # without the worker's secret
    r = c.post(url, content=bytes(msg), headers={"x-inbound-secret": "inbound-test-secret"}).json()
    assert r["alerts"] == 1 and r["jobs_found"] == 2
    assert c.post(url, content=bytes(msg), headers={"x-inbound-secret": "inbound-test-secret"}).json()["duplicate"]
    assert c.post("/inbound/u-unknown", content=b"x", headers={"x-inbound-secret": "inbound-test-secret"}).status_code == 404


def test_wrong_password_and_password_change(app):
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), "pw@example.com")
    other = TestClient(gateway.app)
    assert other.post("/login", data={"email": "pw@example.com", "password": "wrong"}).status_code == 401
    assert other.post("/login", data={"email": "pw@example.com", "password": PASSWORD}, follow_redirects=False).status_code == 303
    c.post("/account/password", data={"current": PASSWORD, "password": "a brand new one", "confirm": "a brand new one"})
    assert other.get("/", follow_redirects=False).headers["location"].startswith("/login")  # signed out elsewhere
    assert c.get("/account").status_code == 200


def test_export_then_delete_removes_everything(app):
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), "gone@example.com")
    c.post("/jobs/new", data={"title": "ERP Analyst", "company": "Gamma", "description": "SQL"})
    uid = store.by_email("gone@example.com")["id"]
    z = zipfile.ZipFile(io.BytesIO(c.get("/account/export").content))
    assert "account.txt" in z.namelist() and "data/elakku.db" in z.namelist()
    assert c.post("/account/delete", data={"confirm": "delete", "password": "wrong"}, follow_redirects=False).headers["location"].startswith("/account?error")
    c.post("/account/delete", data={"confirm": "DELETE", "password": PASSWORD})
    assert store.by_email("gone@example.com") is None
    assert not (jobs.USERS_DIR / str(uid)).exists() and uid not in gateway.workspaces.procs
    assert c.get("/", follow_redirects=False).headers["location"].startswith("/login")


def test_backup_and_admin(app):
    target = jobs.backup()
    assert target.exists() and target.stat().st_size > 0
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), "boss@example.com")
    assert c.get("/admin").status_code == 404
    store.make_admin("boss@example.com")
    r = c.post("/admin/invite", data={"note": "friend"})
    assert r.status_code == 200 and "New invite" in r.text and "friend" in r.text


def test_privacy_and_terms_are_public():
    c = TestClient(gateway.app)
    assert "Your rights" in c.get("/privacy").text and "You apply yourself" in c.get("/terms").text


def test_extension_key_works_only_for_the_extension_api(app):
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), "ext@example.com")
    r = c.post("/account/extension-key", data={"action": "new"})
    key = r.text.split('id="key">')[1].split("<")[0]
    assert key.startswith("jp_")
    robot = TestClient(gateway.app)
    hdr = {"authorization": f"Bearer {key}", "x-elakku-extension": "1"}
    assert robot.get("/api/ping", headers=hdr).json()["ok"]
    assert robot.get("/jobs", headers=hdr, follow_redirects=False).status_code == 303  # the key opens nothing else
    assert robot.get("/api/ping", headers={**hdr, "authorization": "Bearer jp_wrong"}, follow_redirects=False).status_code == 303
    c.post("/account/extension-key", data={"action": "remove"})
    assert robot.get("/api/ping", headers=hdr, follow_redirects=False).status_code == 303


def test_calendar_link_and_telegram_linking(app):
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), "cal@example.com")
    r = c.post("/account/calendar", data={"action": "new"})
    link = r.text.split("/cal/")[1].split(".ics")[0]
    feed = TestClient(gateway.app).get(f"/cal/{link}.ics")  # calendar apps can't sign in
    assert feed.status_code == 200 and feed.text.startswith("BEGIN:VCALENDAR")
    assert TestClient(gateway.app).get("/cal/nope.ics").status_code == 404
    uid = store.by_email("cal@example.com")["id"]
    code = store.new_telegram_code(uid)
    assert store.link_telegram("wrong", "555") is None
    assert store.link_telegram(code, "555")["id"] == uid and store.by_telegram_chat("555")["id"] == uid
    assert store.link_telegram(code, "556") is None  # one use


def test_workspaces_get_none_of_the_servers_secrets(monkeypatch):
    from app.hosted import workspaces
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "rzp-secret")
    monkeypatch.setenv("ELAKKU_INBOUND_SECRET", "inbound-secret")
    monkeypatch.setenv("SOME_CLOUD_TOKEN", "cloud-token")
    monkeypatch.setenv("ELAKKU_APP_NAME", "Elakku")
    env = workspaces.env_for(987654)
    leaked = [k for k, v in env.items() if v in ("rzp-secret", "inbound-secret", "cloud-token", "inbound-test-secret")]
    assert not leaked
    allowed = {"ELAKKU_" + n for n in ("APP_NAME", "HOSTED", "GATEWAY_SECRET", "DATA_DIR", "SHARED_DIR", "OUTPUT_DIR", "LOG_DIR", "UID",
                                       "GATEWAY_URL")}
    monkeypatch.setenv("ELAKKU_WHATSAPP_TOKEN", "wa-token")
    assert "wa-token" not in workspaces.env_for(987654).values()  # the gateway sends for them
    assert not any(k.startswith("JOBPILOT_") or (k.startswith("ELAKKU_") and k not in allowed) for k in env)
    assert env["ELAKKU_APP_NAME"] == "Elakku" and env["ELAKKU_DATA_DIR"].endswith("/987654/data")
    assert env["ELAKKU_GATEWAY_SECRET"] and env["ELAKKU_HOSTED"] == "1" and "PATH" in env


def test_other_websites_cant_send_changes_through_the_gateway(app):
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), "csrf@example.com")
    r = c.post("/jobs/new", data={"title": "Planted job", "company": "Evil Co", "description": "x"},
               headers={"Origin": "https://evil.example"}, follow_redirects=False)
    assert r.status_code == 403 and "Evil Co" not in c.get("/jobs").text
    r = c.post("/jobs/new", data={"title": "Odoo Developer", "company": "Own Co", "description": "Python"},
               headers={"Origin": "http://testserver"}, follow_redirects=False)
    assert r.status_code == 303


def test_a_laptop_backup_moves_into_an_online_account(app):
    import tarfile
    from app.hosted.workspaces import home
    laptop, online = TestClient(gateway.app), TestClient(gateway.app)
    signup(laptop, store.create_invite(), "laptop@example.com")
    signup(online, store.create_invite(), "online@example.com")
    laptop.post("/jobs/new", data={"title": "Odoo Developer", "company": "Laptop Co", "description": "Python"})
    assert "Laptop Co" not in online.get("/jobs").text
    gateway.workspaces.stop_all()  # the server is restarted after an import; stopping the workspaces is the same here
    src, buf = home(store.by_email("laptop@example.com")["id"]), io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:  # shaped like ./backup.sh's file
        tar.add(src / "data" / "elakku.db", arcname="data/elakku.db")
        for name, text in (("data/auth.json", '{"password": "laptop"}'), ("data/backups/old.db", "x"),
                           ("output/acme/cv.md", "CV"), ("../escape.txt", "x")):
            info = tarfile.TarInfo(name)
            info.size = len(text)
            tar.addfile(info, io.BytesIO(text.encode()))
    buf.seek(0)
    uid = store.by_email("online@example.com")["id"]
    assert jobs.import_laptop(uid, buf) == 2  # the database and the CV; the laptop's password, old copies and ../ stay out
    dest = home(uid)
    assert not (dest / "data" / "auth.json").exists() and (dest / "output" / "acme" / "cv.md").read_text() == "CV"
    assert list(dest.glob("before-import-*/data")) and not (dest.parent / "escape.txt").exists()
    assert "Laptop Co" in online.get("/jobs").text
    with pytest.raises(ValueError, match="backup.sh"):
        jobs.import_laptop(uid, _empty_tar())


def _empty_tar():
    import tarfile
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz"):
        pass
    buf.seek(0)
    return buf


def test_the_daily_search_starts_only_for_githubs_signed_token(app, monkeypatch):
    from app.hosted import github_oidc
    from tests.test_github_oidc import KEY, REPO, token
    monkeypatch.setattr(github_oidc, "_keys", {"k1": KEY.public_key()})
    monkeypatch.setattr(github_oidc, "_fetched", __import__("time").time())
    monkeypatch.setattr(github_oidc, "REPO", REPO)
    monkeypatch.setattr(gateway, "CRON_SECRET", "")
    started = []
    monkeypatch.setattr(jobs, "search_all", lambda: started.append(1))
    assert app.post("/cron/daily").status_code == 403
    assert app.post("/cron/daily", headers={"Authorization": f"Bearer {token(ref='refs/heads/x')}"}).status_code == 403
    r = app.post("/cron/daily", headers={"Authorization": f"Bearer {token()}"})
    assert r.status_code == 200 and "running" in r.json()
    assert app.get("/cron/daily", headers={"Authorization": f"Bearer {token()}"}).status_code == 200
    for _ in range(50):
        if started:
            break
        __import__("time").sleep(0.05)
    assert started == [1]


def test_wrong_passwords_are_limited_per_account_whatever_the_address(app, monkeypatch):
    from app import auth
    signup(TestClient(gateway.app), store.create_invite(), "limit@example.com")
    addresses = iter(f"10.0.0.{i}" for i in range(100))
    monkeypatch.setattr(gateway, "client_ip", lambda request: next(addresses))  # a new address for every try
    monkeypatch.setattr(auth, "_failures", {})
    c = TestClient(gateway.app)
    for _ in range(auth.MAX_FAILURES):
        assert c.post("/login", data={"email": "limit@example.com", "password": "guess"}).status_code == 401
    r = c.post("/login", data={"email": "LIMIT@example.com", "password": PASSWORD})
    assert r.status_code == 429  # even the right password waits now
    assert c.post("/login", data={"email": "pw2@example.com", "password": "x"}).status_code == 401  # others aren't blocked


def test_signing_out_ends_that_session_on_the_server(app):
    c, phone = TestClient(gateway.app), TestClient(gateway.app)
    signup(c, store.create_invite(), "out@example.com")
    phone.post("/login", data={"email": "out@example.com", "password": PASSWORD})
    copied = c.cookies.get(gateway.COOKIE)
    c.post("/logout")
    thief = TestClient(gateway.app)
    thief.cookies.set(gateway.COOKIE, copied)
    assert thief.get("/", follow_redirects=False).headers["location"].startswith("/login")  # a copied cookie is dead
    assert phone.get("/account").status_code == 200  # the other device stays signed in


def test_telegram_link_codes_expire(app, monkeypatch):
    signup(TestClient(gateway.app), store.create_invite(), "tg@example.com")
    uid = store.by_email("tg@example.com")["id"]
    code = store.new_telegram_code(uid)
    now = __import__("time").time()
    monkeypatch.setattr(store.time, "time", lambda: now + store.TG_CODE_MINUTES * 60 + 1)
    assert store.link_telegram(code, "777") is None


def test_the_most_recent_workspaces_stay_running_when_idle(monkeypatch):
    from app.hosted import workspaces as ws
    w = ws.Workspaces()
    stopped = []
    monkeypatch.setattr(w, "running", lambda uid: uid in w.procs)
    monkeypatch.setattr(w, "stop", lambda uid: (stopped.append(uid), w.procs.pop(uid, None)))
    monkeypatch.setattr(ws, "KEEP_WARM", 2)
    old = __import__("time").time() - (ws.IDLE_MINUTES + 5) * 60
    w.procs = {1: object(), 2: object(), 3: object()}
    w.last_used = {1: old - 30, 2: old - 20, 3: old - 10}  # all idle; 3 and 2 used last
    w.stop_idle()
    assert stopped == [1] and set(w.procs) == {2, 3}


def test_the_browser_keeps_static_files(app):
    assert "immutable" in app.get("/static/style.css?v=123").headers["cache-control"]  # the link changes with each update
    assert app.get("/static/style.css").headers["cache-control"] == "public, max-age=600"


def test_the_hourly_replies_check_reads_mail_only_where_gmail_is_connected(monkeypatch, tmp_path):
    import json
    import subprocess
    for uid, gmail in ((1, True), (2, False), (3, True)):
        data = tmp_path / str(uid) / "data"
        data.mkdir(parents=True)
        if uid != 3:  # 3 has no profile yet
            (data / "master_profile.json").write_text("{}")
        if gmail:
            (data / "connections.json").write_text(json.dumps({"gmail": {"email": f"u{uid}@gmail.com"}}))
            (data / "secrets.json").write_text(json.dumps({"gmail-app-password": "enc:x"}))
    monkeypatch.setattr(jobs, "home", lambda uid: tmp_path / str(uid))
    monkeypatch.setattr(jobs.store, "users", lambda: [{"id": 1}, {"id": 2}, {"id": 3}])
    monkeypatch.setattr(jobs, "env_for", lambda uid: {"ELAKKU_DATA_DIR": str(tmp_path / str(uid) / "data")})
    ran = []
    monkeypatch.setattr(jobs.subprocess, "run", lambda cmd, **kw: ran.append((cmd[-1], kw["env"]["ELAKKU_DATA_DIR"]))
                        or subprocess.CompletedProcess(cmd, 0, "", ""))
    jobs.replies_all()
    assert ran == [("--replies", str(tmp_path / "1" / "data"))]  # no search, and only the account with Gmail and a profile


# --- WhatsApp (app/hosted/whatsapp.py) ------------------------------------------------------------------------

WA = {"ELAKKU_WHATSAPP_TOKEN": "wa-token", "ELAKKU_WHATSAPP_PHONE_ID": "1055", "ELAKKU_WHATSAPP_APP_SECRET": "app-secret",
      "ELAKKU_WHATSAPP_VERIFY": "verify-me", "ELAKKU_WHATSAPP_NUMBER": "+91 90000 00000"}


def _hook(client, payload, secret="app-secret"):
    import hashlib
    import hmac
    import json
    body = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/whatsapp/hook", content=body, headers={"x-hub-signature-256": sig, "content-type": "application/json"})


def _msg(frm, text=None, tap=None):
    m = {"from": frm, "id": "wamid.1"}
    if tap:
        m.update(type="interactive", interactive={"type": "button_reply", "button_reply": {"id": tap, "title": "x"}})
    else:
        m.update(type="text", text={"body": text})
    return {"entry": [{"changes": [{"value": {"messages": [m]}}]}]}


def test_whatsapp_is_off_until_the_server_has_a_number(app, monkeypatch):
    from app.hosted import whatsapp
    for k in WA:
        monkeypatch.delenv(k, raising=False)
    assert not whatsapp.configured()
    assert TestClient(gateway.app).get("/whatsapp/hook", params={"hub.mode": "subscribe", "hub.verify_token": "",
                                                                 "hub.challenge": "1"}).status_code == 403
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), "nowa@example.com")
    assert "WhatsApp isn't set up on this server" in c.get("/account").text


def test_whatsapp_linking_and_messages(app, monkeypatch):
    import asyncio
    import time
    from app.hosted import whatsapp
    for k, v in WA.items():
        monkeypatch.setenv(k, v)
    replies, forwarded = [], []

    async def reply(to, text):
        replies.append((to, text))
    monkeypatch.setattr(whatsapp, "reply", reply)

    class Workspace:
        async def post(self, path, json):
            forwarded.append((path, json))

    async def client(uid):
        return Workspace()
    monkeypatch.setattr(gateway.workspaces, "client", client)
    hook = TestClient(gateway.app)
    ok = hook.get("/whatsapp/hook", params={"hub.mode": "subscribe", "hub.verify_token": "verify-me", "hub.challenge": "42"})
    assert ok.status_code == 200 and ok.text == "42"
    assert _hook(hook, _msg("919000000001", "hi"), secret="wrong").status_code == 403  # not signed by Meta

    c = TestClient(gateway.app)
    signup(c, store.create_invite(), "wa@example.com")
    page = c.post("/account/whatsapp", data={"action": "link"}, headers={"origin": "http://testserver"}).text
    code = page.split("send <b>link ")[1].split("</b>")[0]
    assert "https://wa.me/919000000000?text=link%20" + code in page

    def settle():
        for _ in range(50):
            asyncio.run(asyncio.sleep(0))
            time.sleep(0.01)
    assert _hook(hook, _msg("919000000001", "hello")).status_code == 200
    settle()
    assert "Connect this number" in replies[-1][1] and not forwarded  # not linked yet
    _hook(hook, _msg("919000000001", f"LINK {code}"))
    settle()
    uid = store.by_email("wa@example.com")["id"]
    assert replies[-1] == ("919000000001", "✅ Linked to your Elakku account. Send *menu* to see what I can do.")
    assert store.by_whatsapp("919000000001")["id"] == uid
    _hook(hook, _msg("919000000001", tap="ok:12"))
    settle()
    assert forwarded[-1] == ("/whatsapp/update", {"text": "", "tap": "ok:12", "other": ""})
    assert "Connected: the number ending 0001" in c.get("/account").text


def test_whatsapp_sends_only_inside_the_free_window_and_month(app, monkeypatch):
    import asyncio
    import time
    from app.hosted import whatsapp
    for k, v in WA.items():
        monkeypatch.setenv(k, v)
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), "window@example.com")
    uid = store.by_email("window@example.com")["id"]
    out = []

    async def send_one(client, to, payload):
        out.append((to, payload))
    monkeypatch.setattr(whatsapp, "_send_one", send_one)
    msgs = [{"type": "text", "text": {"body": "a"}}, {"type": "text", "text": {"body": "b"}}]
    assert asyncio.run(whatsapp.send_for(uid, msgs)) == {"held": "not linked"}
    code = store.new_whatsapp_code(uid)
    store.link_whatsapp(code, "919000000002")
    assert asyncio.run(whatsapp.send_for(uid, msgs)) == {"sent": 2} and out[-1][0] == "919000000002"
    store.whatsapp_heard(uid, time.time() - 25 * 3600)
    assert asyncio.run(whatsapp.send_for(uid, msgs)) == {"held": "window closed"}
    store.whatsapp_heard(uid)
    month = whatsapp._month()
    store.count_whatsapp(month, whatsapp.MONTHLY - 1 - store.whatsapp_sent(month))
    assert asyncio.run(whatsapp.send_for(uid, msgs)) == {"sent": 1, "held": "monthly limit"}
    secret_less = TestClient(gateway.app).post("/internal/whatsapp/send", json={"uid": uid, "messages": msgs})
    assert secret_less.status_code == 403
