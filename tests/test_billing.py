"""Plans, Razorpay passes, refunds, the AI allowance, consent versions and data requests (online version).
Razorpay is never called: its HTTP answers are faked."""
import hashlib
import hmac
import json
import sqlite3
import uuid
from datetime import datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from tests.test_hosted import app, signup  # noqa: F401  (sets up the throwaway online data folder first)
from app.hosted import billing, gateway, store
from app.hosted.config import STORE_PATH

SECRET, HOOK = "test_key_secret", "test_webhook_secret"


@pytest.fixture
def razorpay(monkeypatch):
    calls = []

    def fake_post(path, payload):
        calls.append((path, payload))
        if path == "/orders":
            return {"id": f"order_{uuid.uuid4().hex[:14]}", "amount": payload["amount"], "currency": "INR"}
        return {"id": f"rfnd_{uuid.uuid4().hex[:14]}", "status": "processed"}

    monkeypatch.setattr(billing, "RAZORPAY_KEY_ID", "rzp_test_123")
    monkeypatch.setattr(billing, "RAZORPAY_KEY_SECRET", SECRET)
    monkeypatch.setattr(billing, "RAZORPAY_WEBHOOK_SECRET", HOOK)
    monkeypatch.setattr(billing, "_post", fake_post)
    return calls


def sign(order_id, payment_id):
    return hmac.new(SECRET.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()


def person(email):
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), email)
    return c, store.by_email(email)


def buy(c, plan="pro30"):
    page = c.post("/billing/order", data={"plan": plan}).text
    return page.split('order_id: "')[1].split('"')[0]


def test_pass_is_granted_only_with_razorpays_signature(app, razorpay):  # noqa: F811
    c, user = person("buyer@example.com")
    order = buy(c)
    assert razorpay[0][1]["amount"] == 9900 and "checkout.razorpay.com" in c.post("/billing/order", data={"plan": "pro30"}).text
    bad = c.post("/billing/verify", data={"razorpay_order_id": order, "razorpay_payment_id": "pay_1",
                                          "razorpay_signature": "forged"}, follow_redirects=False)
    assert "error=" in bad.headers["location"] and not store.is_pro(store.get(user["id"]))
    ok = c.post("/billing/verify", data={"razorpay_order_id": order, "razorpay_payment_id": "pay_1",
                                         "razorpay_signature": sign(order, "pay_1")}, follow_redirects=False)
    assert "msg=" in ok.headers["location"]
    u = store.get(user["id"])
    assert store.is_pro(u) and u["pro_until"][:10] == (datetime.now() + timedelta(days=30)).strftime("%Y-%m-%d")
    # Someone else can't confirm this order for themselves.
    other, _ = person("thief@example.com")
    assert "error=" in other.post("/billing/verify", data={"razorpay_order_id": order, "razorpay_payment_id": "pay_1",
                                                          "razorpay_signature": sign(order, "pay_1")},
                                  follow_redirects=False).headers["location"]


def test_webhook_is_checked_and_idempotent(app, razorpay):  # noqa: F811
    c, user = person("hook@example.com")
    order = buy(c, "pro90")
    event = json.dumps({"event": "payment.captured", "payload": {"payment": {"entity": {"id": "pay_h", "order_id": order}}}}).encode()
    good = hmac.new(HOOK.encode(), event, hashlib.sha256).hexdigest()
    hook = TestClient(gateway.app)
    assert hook.post("/billing/webhook", content=event, headers={"x-razorpay-signature": "nope"}).status_code == 400
    assert hook.post("/billing/webhook", content=event, headers={"x-razorpay-signature": good}).json()["result"] == "paid"
    assert hook.post("/billing/webhook", content=event, headers={"x-razorpay-signature": good}).json()["result"] == "already recorded"
    until = datetime.fromisoformat(store.get(user["id"])["pro_until"])
    assert 89 <= (until - datetime.now()).days <= 90  # granted once, not twice


def test_refund_inside_the_window_only(app, razorpay):  # noqa: F811
    c, user = person("refund@example.com")
    order = buy(c)
    c.post("/billing/verify", data={"razorpay_order_id": order, "razorpay_payment_id": "pay_r", "razorpay_signature": sign(order, "pay_r")})
    assert "Refund" in c.get("/account").text
    r = c.post("/billing/refund/pay_r", follow_redirects=False)
    assert "msg=" in r.headers["location"] and razorpay[-1][0] == "/payments/pay_r/refund"
    assert store.payment(payment_id="pay_r")["status"] == "refunded" and not store.is_pro(store.get(user["id"]))
    assert "error=" in c.post("/billing/refund/pay_r", follow_redirects=False).headers["location"]  # not twice
    # A payment older than the refund window can't be refunded from the account page.
    order2 = buy(c)
    c.post("/billing/verify", data={"razorpay_order_id": order2, "razorpay_payment_id": "pay_old", "razorpay_signature": sign(order2, "pay_old")})
    with sqlite3.connect(STORE_PATH) as con:
        con.execute("UPDATE payments SET paid_at = ? WHERE payment_id = 'pay_old'", ((datetime.now() - timedelta(days=8)).isoformat(),))
    assert "error=" in c.post("/billing/refund/pay_old", follow_redirects=False).headers["location"]
    assert TestClient(gateway.app).post("/billing/refund/pay_old").status_code == 401


def test_ai_allowance(app, razorpay):  # noqa: F811
    c, user = person("ai@example.com")
    for _ in range(billing.FREE_AI_PER_MONTH):
        store.count_ai(user["id"])
    assert billing.ai_left(store.get(user["id"])) == 0
    r = c.post("/cv/1/ai", data={"request": "shorter"})
    assert r.json() == {"ok": False, "message": r.json()["message"], "changes": []} and "Pro pass" in r.json()["message"]
    r = c.post("/jobs/1/prep/ai", follow_redirects=False)
    assert r.headers["location"].startswith("/jobs/1/prep?error=")
    assert "AI requests this month: 10 of 10" in c.get("/account").text
    store.grant_pro(user["id"], 30)
    assert billing.ai_left(store.get(user["id"])) == billing.PRO_AI_PER_MONTH - 10


def test_no_limit_without_razorpay(app, monkeypatch):  # noqa: F811
    monkeypatch.setattr(billing, "RAZORPAY_KEY_ID", "")
    c, user = person("nolimit@example.com")
    for _ in range(50):
        store.count_ai(user["id"])
    assert billing.ai_left(store.get(user["id"])) is None
    assert c.post("/billing/order", data={"plan": "pro30"}).status_code == 404


def test_only_real_ai_answers_are_counted():
    ok = httpx.Response(200, json={"ok": True, "changes": []})
    failed = httpx.Response(200, json={"ok": False, "message": "AI not running"})
    assert gateway.ai_succeeded("json", ok) and not gateway.ai_succeeded("json", failed)
    assert gateway.ai_succeeded("prep", httpx.Response(303, headers={"location": "/jobs/1/prep?msg=4%20questions#ai"}))
    assert not gateway.ai_succeeded("prep", httpx.Response(303, headers={"location": "/jobs/1/prep?error=x#ai"}))


def test_new_privacy_notice_asks_again(app):  # noqa: F811
    c, user = person("consent@example.com")
    with sqlite3.connect(STORE_PATH) as con:
        con.execute("UPDATE users SET consent_version = '2026-01-01' WHERE id = ?", (user["id"],))
    r = c.get("/jobs", follow_redirects=False)
    assert r.headers["location"] == "/consent?next=/jobs"
    assert c.get("/account").status_code == 200  # account pages stay open (download, delete)
    assert c.post("/consent", data={"next": "/jobs"}).status_code == 400  # must tick the box
    assert c.post("/consent", data={"agree": "1", "next": "/jobs"}, follow_redirects=False).headers["location"] == "/jobs"
    assert store.get(user["id"])["consent_version"] == gateway.PRIVACY_VERSION
    assert c.get("/jobs", follow_redirects=False).status_code == 200


def test_data_requests_and_notice(app):  # noqa: F811
    c, user = person("asker@example.com")
    assert "error=" in c.post("/account/request", data={"kind": "complaint", "message": ""}, follow_redirects=False).headers["location"]
    c.post("/account/request", data={"kind": "correction", "message": "My phone number is wrong in an old CV."})
    assert "waiting for an answer" in c.get("/account").text
    boss, _ = person("dpo@example.com")
    store.make_admin("dpo@example.com")
    rid = store.requests_for(user["id"])[0]["id"]
    assert "My phone number is wrong" in boss.get("/admin").text
    boss.post(f"/admin/request/{rid}", data={"reply": "Fixed: regenerate the CV and it uses the new number."})
    assert "Fixed: regenerate" in c.get("/account").text
    boss.post("/admin/notice", data={"text": "Planned maintenance on Sunday 10:00-11:00."})
    assert "Planned maintenance" in c.get("/account").text and "Planned maintenance" in c.get("/jobs").text
    boss.post("/admin/notice", data={"text": ""})
    assert "Planned maintenance" not in c.get("/account").text
    assert c.post("/admin/notice", data={"text": "hack"}).status_code == 404  # not an admin


def test_public_pages_for_razorpay():
    c = TestClient(gateway.app)
    for page, text in [("/pricing", "Doesn't renew by itself"), ("/refunds", "Nothing renews automatically"), ("/contact", "Contact")]:
        r = c.get(page)
        assert r.status_code == 200 and text in r.text
    assert "Version " + gateway.PRIVACY_VERSION in c.get("/privacy").text and "Razorpay" in c.get("/privacy").text
