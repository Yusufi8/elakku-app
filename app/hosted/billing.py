"""Plans and payments for the online version.

Free: every feature, plus a monthly allowance of AI requests (CV wording suggestions, interview questions),
because the AI is the one part that costs real server time. Pro: a one-off pass for 30 or 90 days with a
much larger AI allowance. Nothing renews by itself, so there is nothing to cancel or pause: buy another pass
when you need one. Any pass can be refunded in full within REFUND_DAYS, from the account page.

Payments go through Razorpay (UPI, cards, net banking, wallets). Elakku never sees card or bank details;
it keeps the order and payment ids, the amount and the status. Every payment is checked with Razorpay's
signature before anything is granted.
"""
import hashlib
import hmac
import re
from datetime import datetime, timedelta

import httpx

from . import store
from .config import (FREE_AI_PER_MONTH, PRICE_30, PRICE_90, PRO_AI_PER_MONTH, RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET,
                     RAZORPAY_WEBHOOK_SECRET, REFUND_DAYS)

API = "https://api.razorpay.com/v1"
PLANS = {"pro30": {"label": "Pro for 30 days", "days": 30, "amount": PRICE_30},
         "pro90": {"label": "Pro for 90 days", "days": 90, "amount": PRICE_90}}
# Requests to a workspace that use the local AI, and how to say "limit reached" in each one's own format.
AI_ROUTES = [(re.compile(r"^/cv/\d+/ai$"), "json"), (re.compile(r"^/jobs/(\d+)/prep/ai$"), "prep")]


def enabled() -> bool:
    return bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET)


def rupees(paise: int) -> str:
    return f"₹{paise / 100:,.0f}" if paise % 100 == 0 else f"₹{paise / 100:,.2f}"


def ai_limit(user) -> int | None:
    """AI requests allowed this month; None = no limit (no paid plan on this server)."""
    if not enabled():
        return None
    return PRO_AI_PER_MONTH if store.is_pro(user) else FREE_AI_PER_MONTH


def ai_left(user) -> int | None:
    limit = ai_limit(user)
    return None if limit is None else max(0, limit - store.ai_used(user["id"]))


def ai_route(path: str):
    for rx, kind in AI_ROUTES:
        m = rx.match(path)
        if m:
            return kind, m
    return None


# --- Razorpay -------------------------------------------------------------------------------------------

def _post(path: str, payload: dict) -> dict:
    r = httpx.post(API + path, json=payload, auth=(RAZORPAY_KEY_ID, RAZORPAY_KEY_SECRET), timeout=30)
    data = r.json()
    if r.status_code >= 400:
        raise ValueError((data.get("error") or {}).get("description") or f"Razorpay answered {r.status_code}")
    return data


def create_order(user, plan_key: str) -> dict:
    plan = PLANS[plan_key]
    order = _post("/orders", {"amount": plan["amount"], "currency": "INR",
                              "receipt": f"jp-{user['id']}-{datetime.now():%Y%m%d%H%M%S}",
                              "notes": {"account": str(user["id"]), "plan": plan_key}})
    store.new_payment(user["id"], order["id"], plan_key, plan["amount"], plan["days"])
    return order


def signature_ok(order_id: str, payment_id: str, signature: str) -> bool:
    """Checkout's success message is genuine only if Razorpay signed this order and payment with our secret."""
    want = hmac.new(RAZORPAY_KEY_SECRET.encode(), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    return bool(signature) and hmac.compare_digest(want, signature)


def webhook_ok(body: bytes, signature: str) -> bool:
    if not RAZORPAY_WEBHOOK_SECRET:
        return False
    want = hmac.new(RAZORPAY_WEBHOOK_SECRET.encode(), body, hashlib.sha256).hexdigest()
    return bool(signature) and hmac.compare_digest(want, signature)


def refundable(p) -> bool:
    return (p["status"] == "paid" and p["paid_at"]
            and datetime.fromisoformat(p["paid_at"]) >= datetime.now() - timedelta(days=REFUND_DAYS))


def refund(p) -> str:
    """Full refund of one payment through Razorpay. Returns the refund id."""
    if not refundable(p):
        raise ValueError(f"Only payments from the last {REFUND_DAYS} days can be refunded here.")
    r = _post(f"/payments/{p['payment_id']}/refund", {"amount": p["amount"], "speed": "normal",
                                                       "notes": {"reason": "Requested by the customer from their account"}})
    store.mark_refunded(p["payment_id"], r["id"])
    return r["id"]


def handle_webhook(event: dict) -> str:
    """Razorpay's own notice of a payment or refund, in case the browser closed before confirming."""
    kind = event.get("event", "")
    entity = ((event.get("payload") or {}).get("payment") or {}).get("entity") or {}
    if kind in ("payment.captured", "order.paid") and entity.get("order_id"):
        return "paid" if store.mark_paid(entity["order_id"], entity.get("id", "")) else "already recorded"
    refund_entity = ((event.get("payload") or {}).get("refund") or {}).get("entity") or {}
    if kind in ("refund.processed", "refund.created") and refund_entity.get("payment_id"):
        return "refunded" if store.mark_refunded(refund_entity["payment_id"], refund_entity.get("id", "")) else "already recorded"
    return "ignored"
