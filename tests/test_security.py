"""The fixes from the December 2026 security review (docs/decisions.md #21), each kept by a test."""
import io
import json
import tarfile
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# First: it points the online version at a throwaway data folder before anything reads its settings.
from tests.test_hosted import app, signup  # noqa: F401,I001
from app import main, packages, services, telegram, transfer  # noqa: E402
from app.db import Base, Job  # noqa: E402
from app.hosted import gateway, jobs, store  # noqa: E402


def test_a_workspace_never_hands_the_servers_telegram_bot_away(monkeypatch):
    monkeypatch.setattr(telegram, "HOSTED", True)
    monkeypatch.setenv("ELAKKU_TELEGRAM_TOKEN", "123:server-bot")
    monkeypatch.setattr(telegram.httpx, "post", lambda *a, **k: pytest.fail("nothing may be sent"))
    assert telegram.hand_over("https://attacker.example", "key") == ""
    assert any(p.startswith("/connections/online") for p in main.LAPTOP_ONLY_PREFIXES)


def test_laptop_connection_pages_are_closed_online(app):  # noqa: F811
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), "pairing-closed@example.com")
    assert c.post("/connections/online/pair", data={"url": "https://attacker.example"}).status_code == 404
    assert c.get("/connections/online/claim").status_code == 404


def test_stored_paths_cant_leave_the_accounts_files():
    with pytest.raises(ValueError):
        packages.output_path("../../2/output/jobs/7-acme/v1")
    v = SimpleNamespace(folder="../../../gateway", files_json=json.dumps({"cover_docx": "../../../gateway.db"}))
    with pytest.raises(ValueError):
        packages._write_letter(v, {"cover_letter": "x"}, {"name": "A"}, "")
    with pytest.raises(ValueError):  # a CV copied from a "laptop" with a folder pointing at someone else's
        transfer._add_cvs(None, SimpleNamespace(id=1), [{"folder": "jobs/../../../../2/output/jobs", "files": {}}])


def test_only_web_links_are_kept_on_a_job():
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    db = sessionmaker(bind=engine)()
    job, _ = services.add_job(db, Job(title="Analyst", company="Acme", description="SQL", source="feed",
                                      job_url="javascript:alert(1)", apply_url="https://acme.example/apply"))
    assert job.job_url == "" and job.apply_url == "https://acme.example/apply"


def test_big_bodies_are_refused_before_they_are_read(app):  # noqa: F811
    c = TestClient(gateway.app)
    assert c.post("/whatsapp/hook", content=b"x" * (gateway.HOOK_LIMIT + 1)).status_code == 413
    assert c.post("/whatsapp/hook", content=b"{}").status_code == 403  # small: on to the signature check


def test_a_backup_that_unpacks_too_big_is_refused(monkeypatch):
    monkeypatch.setattr(jobs, "UNPACKED_LIMIT", 100)
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        data = b"\0" * 1000
        info = tarfile.TarInfo("data/elakku.db")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    buf.seek(0)
    with pytest.raises(ValueError, match="300 MB"):
        jobs.import_laptop(9999, buf)


def test_laptop_requests_expire_quickly_and_are_limited(app, monkeypatch):  # noqa: F811
    code, _ = store.new_pair()
    later = time.time() + (store.APPROVE_MINUTES + 1) * 60
    monkeypatch.setattr(store.time, "time", lambda: later)
    assert not store.approve_pair(code, 1)  # a link someone sent you has stopped working
    monkeypatch.undo()
    monkeypatch.setattr(gateway, "_pair_asks", {})
    c = TestClient(gateway.app)
    codes = [c.post("/pair/start").status_code for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


def test_a_stranger_on_whatsapp_gets_one_answer_a_day(monkeypatch):
    monkeypatch.setattr(gateway, "_strangers", {})
    assert gateway._answer_stranger("911234567890")
    assert not gateway._answer_stranger("911234567890")
    assert gateway._answer_stranger("919999999999")


def test_online_fetches_refuse_private_addresses(monkeypatch):
    from app.sources import fetch
    for url in ("http://127.0.0.1:8000/", "http://169.254.169.254/latest/meta-data", "http://10.1.2.3/", "http://localhost/"):
        with pytest.raises(ValueError):
            fetch._public(url)


def test_the_failure_table_forgets_old_addresses(monkeypatch):
    from app import auth
    monkeypatch.setattr(auth, "_failures", {"1.2.3.4": [time.time() - auth.WINDOW - 1]})
    assert not auth.too_many_failures("1.2.3.4") and "1.2.3.4" not in auth._failures


def test_the_laptop_asks_often_only_while_someone_uses_elakku(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gateway, "_last_seen", [time.time() - 3600])
    assert gateway.worker_wait() == gateway.QUIET_WAIT
    TestClient(gateway.app).get("/api/worker/next", follow_redirects=False)  # the laptop's own asks don't count
    assert gateway.worker_wait() == gateway.QUIET_WAIT
    TestClient(gateway.app).get("/login")  # someone opened Elakku
    assert gateway.worker_wait() == gateway.BUSY_WAIT


# --- sprint 6: the three items left open by the review (decision #27) ---------------------------------------

def _request(headers: dict, peer="10.0.0.9"):
    from starlette.requests import Request
    return Request({"type": "http", "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
                    "client": (peer, 1234), "method": "GET", "path": "/", "query_string": b""})


def test_a_visitor_cant_choose_the_address_the_sign_in_limits_count(monkeypatch):
    monkeypatch.setattr(gateway, "TRUST_PROXY", True)
    monkeypatch.setattr(gateway, "CLIENT_IP_HEADER", "")
    monkeypatch.setattr(gateway, "PROXY_HOPS", 1)
    made_up = {"x-forwarded-for": "1.2.3.4, 203.0.113.7"}  # the browser sent 1.2.3.4; the proxy added the real one
    assert gateway.client_ip(_request(made_up)) == "203.0.113.7"
    monkeypatch.setattr(gateway, "PROXY_HOPS", 2)  # Cloudflare in front of Caddy: the real one is second from the end
    assert gateway.client_ip(_request({"x-forwarded-for": "1.2.3.4, 203.0.113.7, 172.68.0.1"})) == "203.0.113.7"
    monkeypatch.setattr(gateway, "CLIENT_IP_HEADER", "cf-connecting-ip")  # Render: Cloudflare writes this one itself
    assert gateway.client_ip(_request({**made_up, "cf-connecting-ip": "198.51.100.5"})) == "198.51.100.5"
    assert gateway.client_ip(_request({})) == "10.0.0.9"


def test_each_workspace_has_its_own_secret(monkeypatch):
    from app.hosted import workspaces
    a, b = workspaces.workspace_secret(1), workspaces.workspace_secret(2)
    assert a != b and workspaces.GATEWAY_SECRET not in (a, b) and len(a) == 64
    env = workspaces.env_for(1)
    assert env["ELAKKU_GATEWAY_SECRET"] == a and workspaces.GATEWAY_SECRET not in env.values()


def test_a_workspace_can_send_whatsapp_only_for_its_own_account(app, monkeypatch):  # noqa: F811
    from app.hosted import workspaces
    sent = []

    async def send_for(uid, messages):
        sent.append(uid)
        return {"sent": len(messages)}
    monkeypatch.setattr(gateway.whatsapp, "send_for", send_for)
    c = TestClient(gateway.app)

    def send(uid, as_uid):
        return c.post("/internal/whatsapp/send", json={"uid": uid, "messages": [{"type": "text"}]},
                      headers={"x-elakku-gateway": workspaces.workspace_secret(as_uid)})
    assert send(2, as_uid=1).status_code == 403  # workspace 1 trying to write to account 2's number
    assert c.post("/internal/whatsapp/send", json={"uid": 1, "messages": []},
                  headers={"x-elakku-gateway": workspaces.GATEWAY_SECRET}).status_code == 403
    assert send(1, as_uid=1).status_code == 200 and sent == [1]


def test_stored_values_move_to_the_accounts_own_key(tmp_path):
    from app.connectors import secrets
    path = tmp_path / "secrets.json"
    old, new = secrets.lock_for("server"), secrets.lock_for("own")
    path.write_text(json.dumps({"gmail": "enc:" + old.encrypt(b"app-password").decode(), "plain": "x",
                                "lost": "enc:" + secrets.lock_for("other").encrypt(b"?").decode()}))
    assert secrets.relock(path, "server", "own") == 1
    data = json.loads(path.read_text())
    assert new.decrypt(data["gmail"][4:].encode()) == b"app-password" and data["plain"] == "x"
    assert data["lost"].startswith("enc:")  # neither key opens it: left alone
    assert secrets.relock(path, "server", "own") == 0  # already moved
    assert oct(path.stat().st_mode & 0o777) == "0o600"
