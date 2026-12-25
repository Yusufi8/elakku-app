"""Sign-in for other devices: this computer needs no password, every other device does."""
import os

import pytest
from fastapi.testclient import TestClient

from app import auth, main

LOCAL = ("127.0.0.1", 50000)
PHONE = ("192.168.1.23", 50000)


@pytest.fixture(autouse=True)
def temp_auth(tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "SETTINGS", tmp_path / "auth.json")
    monkeypatch.setattr(auth, "ROOT", tmp_path)
    auth._failures.clear()


def client(addr, **kw):
    return TestClient(main.app, client=addr, follow_redirects=False, **kw)


def test_password_is_hashed_and_checked(tmp_path):
    with pytest.raises(ValueError):
        auth.set_password("short")
    auth.set_password("correct horse battery")
    assert "correct horse" not in (tmp_path / "auth.json").read_text()
    assert auth.check_password("correct horse battery") and not auth.check_password("wrong password")
    assert oct((tmp_path / "auth.json").stat().st_mode)[-3:] == "600"


def test_sessions_expire_and_sign_out_everywhere():
    auth.set_password("correct horse battery")
    s = auth.new_session()
    assert auth.valid_session(s) and not auth.valid_session(s + "0") and not auth.valid_session("123.abc")
    assert not auth.valid_session(f"1.{auth._sign('1', auth._load()['secret'])}")  # expired in 1970
    auth.sign_out_everywhere()
    assert not auth.valid_session(s)


def test_this_computer_needs_no_password():
    assert client(LOCAL).get("/static/style.css").status_code == 200
    r = client(LOCAL).get("/login?next=/tracker")
    assert r.status_code == 303 and r.headers["location"] == "/tracker"


def test_other_devices_are_kept_out_until_a_password_is_set():
    phone = client(PHONE)
    r = phone.get("/tracker")
    assert r.status_code == 303 and r.headers["location"].startswith("/login?next=/tracker")
    assert "Not set up yet" in phone.get("/login").text
    assert phone.post("/login", data={"password": "anything"}).headers["location"].startswith("/login")
    assert phone.post("/jobs/1/delete").status_code == 401


def test_phone_signs_in_and_out():
    auth.set_password("correct horse battery")
    phone = client(PHONE)
    assert "Wrong password" in phone.get(phone.post("/login", data={"password": "nope", "next": "/"}).headers["location"]).text
    r = phone.post("/login", data={"password": "correct horse battery", "next": "/tracker"})
    assert r.status_code == 303 and r.headers["location"] == "/tracker"
    assert "httponly" in r.headers["set-cookie"].lower() and "samesite=lax" in r.headers["set-cookie"].lower()
    assert phone.get("/static/style.css").status_code == 200
    assert phone.get("/login?next=/x").status_code == 200  # the sign-in page itself is always reachable
    phone.cookies.set(auth.COOKIE, r.cookies[auth.COOKIE])
    assert phone.get("/insights").status_code == 200
    phone.post("/logout")
    phone.cookies.clear()
    assert phone.get("/insights").status_code == 303


def test_proxied_requests_count_as_other_devices():
    tunnel = client(LOCAL, headers={"X-Forwarded-For": "203.0.113.9"})
    assert tunnel.get("/tracker").status_code == 303
    # Tailscale Funnel, a Netlify front door or any proxy that adds only one of these still counts as remote.
    for header in ({"Tailscale-Funnel-Request": "?1"}, {"X-Forwarded-Proto": "https"}, {"Via": "1.1 proxy"},
                   {"X-Forwarded-Host": "elakku.netlify.app"}, {"X-Nf-Client-Connection-Ip": "203.0.113.9"}):
        assert client(LOCAL, headers=header).get("/tracker").status_code == 303, header


def test_no_redirect_to_other_sites():
    assert auth.safe_next("//evil.example/x") == "/" and auth.safe_next("https://evil.example") == "/"
    assert auth.safe_next("/\\evil.example") == "/" and auth.safe_next("/jobs/3?x=1") == "/jobs/3?x=1"


def test_wrong_passwords_are_rate_limited():
    auth.set_password("correct horse battery")
    phone = client(PHONE)
    for _ in range(auth.MAX_FAILURES):
        phone.post("/login", data={"password": "nope"})
    r = phone.post("/login", data={"password": "correct horse battery"})
    assert "Too%20many" in r.headers["location"]


def test_device_settings():
    local = client(LOCAL)
    r = local.post("/connections/devices", data={"action": "allow"})
    assert "Set%20a%20password" in r.headers["location"]
    r = local.post("/connections/devices", data={"action": "password", "password": "correct horse battery", "confirm": "x"})
    assert "match" in r.headers["location"]
    local.post("/connections/devices", data={"action": "password", "password": "correct horse battery",
                                              "confirm": "correct horse battery"})
    assert auth.check_password("correct horse battery")
    local.post("/connections/devices", data={"action": "allow"})
    assert "ELAKKU_HOST=0.0.0.0" in (auth.ROOT / ".env").read_text()
    local.post("/connections/devices", data={"action": "local_only"})
    env = (auth.ROOT / ".env").read_text()
    assert env.count("ELAKKU_HOST") == 1 and "JOBPILOT_HOST" not in env


def test_signed_in_phone_needs_current_password_to_change_it():
    auth.set_password("correct horse battery")
    phone = client(PHONE)
    phone.cookies.set(auth.COOKIE, auth.new_session())
    r = phone.post("/connections/devices", data={"action": "password", "current": "wrong one",
                                                  "password": "new long password", "confirm": "new long password"})
    assert "wrong" in r.headers["location"] and auth.check_password("correct horse battery")
    r = phone.post("/connections/devices", data={"action": "allow"})
    assert "Only%20possible" in r.headers["location"]


# --- changes sent by other websites ---------------------------------------------------------------------

PASSWORD_FORM = {"action": "password", "password": "attacker password", "confirm": "attacker password"}


def test_other_websites_cant_send_changes():
    local = client(LOCAL, base_url="http://127.0.0.1:8000")
    for headers in ({"Origin": "https://evil.example"}, {"Origin": "http://203.0.113.5:8000"}, {"Origin": "null"},
                    {"Sec-Fetch-Site": "cross-site"}, {"Referer": "https://evil.example/page"}):
        r = local.post("/connections/devices", data=PASSWORD_FORM, headers=headers)
        assert r.status_code == 403, headers
    assert not auth.has_password()
    assert local.post("/jobs/1/delete", headers={"Origin": "https://evil.example"}).status_code == 403


def test_elakkus_own_pages_still_send_changes():
    local = client(LOCAL, base_url="http://127.0.0.1:8000")
    r = local.post("/connections/devices", data=PASSWORD_FORM,
                   headers={"Origin": "http://127.0.0.1:8000", "Referer": "http://127.0.0.1:8000/connections",
                            "Sec-Fetch-Site": "same-origin"})
    assert r.status_code == 303 and auth.has_password()
    assert local.get("/connections", headers={"Referer": "https://evil.example/"}).status_code == 200  # links are fine
    assert client(LOCAL).post("/connections/devices", data={"action": "sign_out_all"}).status_code == 303  # no headers


def test_phone_through_tailscale_https():
    auth.set_password("correct horse battery")
    # Tailscale serve: arrives from this computer with the phone's address in X-Forwarded-Host
    phone = client(LOCAL, base_url="http://127.0.0.1:8000",
                   headers={"X-Forwarded-Host": "laptop.tail1234.ts.net", "X-Forwarded-For": "100.64.0.2",
                            "Tailscale-User-Login": "me@example.com"})
    assert phone.get("/tracker").status_code == 303  # still asks for the password
    r = phone.post("/login", data={"password": "correct horse battery", "next": "/"},
                   headers={"Origin": "https://laptop.tail1234.ts.net"})
    assert r.status_code == 303 and r.headers["location"] == "/"
    assert phone.post("/login", data={"password": "x"}, headers={"Origin": "https://evil.example"}).status_code == 403


def test_only_elakkus_own_addresses_are_answered():
    for host in ("127.0.0.1:8000", "localhost:8000", "[::1]:8000", "192.168.1.5:8000", "100.101.102.103:8000",
                 "laptop:8000", "laptop.tail1234.ts.net", "laptop.local:8000", "testserver"):
        assert auth.allowed_host(host), host
    for host in ("evil.example:8000", "127.0.0.1.nip.io:8000", "attacker.com"):
        assert not auth.allowed_host(host), host
    assert client(LOCAL, base_url="http://evil.example:8000").get("/").status_code == 403


def test_extension_still_works_from_its_own_origin():
    ext = client(LOCAL, base_url="http://127.0.0.1:8000")
    h = {"Origin": "chrome-extension://abcdefghijklmnop", "X-Elakku-Extension": "1"}
    assert ext.get("/api/ping", headers=h).json()["ok"]
    r = ext.post("/api/jobs", json={"url": "https://careers.example.com/jobs/9", "page_title": "Odoo Developer - Ex Co",
                                    "h1": "Odoo Developer", "text": "Python and Odoo", "selected": ""}, headers=h)
    assert r.status_code == 200 and r.json()["title"] == "Odoo Developer"
    no_header = ext.post("/api/jobs", json={"url": "https://x", "text": "y"}, headers={"Origin": "chrome-extension://abc"})
    assert no_header.status_code == 403


def test_pages_on_your_public_address_can_send_changes(monkeypatch):
    """A front door such as Netlify forwards to this computer: forms on that address are Elakku's own."""
    monkeypatch.setattr(auth, "PUBLIC_URL", "https://elakku.netlify.app")
    local = client(LOCAL, base_url="http://my-laptop.tail1234.ts.net")
    r = local.post("/connections/devices", data=PASSWORD_FORM, headers={"Origin": "https://elakku.netlify.app"})
    assert r.status_code != 403
    assert local.post("/jobs/1/delete", headers={"Origin": "https://evil.example"}).status_code == 403


def test_names_from_before_the_rename_still_work(monkeypatch, tmp_path):
    """Extensions installed as JobPilot, JOBPILOT_* settings and an old jobpilot.db keep working."""
    from app import alias_env
    assert auth.from_extension({"x-jobpilot-extension": "1"}) and auth.from_extension({"x-elakku-extension": "1"})
    assert not auth.from_extension({})
    monkeypatch.delenv("ELAKKU_SOMETHING_OLD", raising=False)
    monkeypatch.setenv("JOBPILOT_SOMETHING_OLD", "x")
    alias_env()
    assert os.environ["ELAKKU_SOMETHING_OLD"] == "x"
