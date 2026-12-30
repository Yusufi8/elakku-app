"""The front door of the online version.

Handles sign-up (invite code), sign-in, the account and privacy pages and forwarded emails itself, and
passes every other request to the signed-in person's own workspace. The workspace never sees another
person's requests, and anything claiming to come from the gateway is stripped from incoming requests.
"""
import hashlib
import logging
import hmac
import html
import json
import os
import re
import shutil
import tarfile
import tempfile
import threading
import time
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.background import BackgroundTask

from .. import auth, relay, telegram
from ..config import ROOT, log
from ..static_files import CachedStatic
from . import billing, budget, github_oidc, jobs, store, sync, whatsapp
from .config import (APP_NAME, CONTACT_EMAIL, CRON_SECRET, INBOUND_DOMAIN, INBOUND_SECRET, OPERATOR,
                     OPERATOR_ADDRESS, PUBLIC_URL, RAZORPAY_KEY_ID, REFUND_DAYS, SERVER_REGION, SESSION_SECRET, SYNC_MINUTES,
                     TELEGRAM_FILE, TELEGRAM_TOKEN, TRUST_PROXY, CLIENT_IP_HEADER, PROXY_HOPS, HOSTED_ROOT)
from .workspaces import GATEWAY_SECRET, Workspaces, home, workspace_secret

relay.CONFIG = HOSTED_ROOT / "relay.json"  # the server's bot's relay (app/relay.py), saved with the data
os.environ["ELAKKU_RELAY_CONFIG"] = str(relay.CONFIG)  # handed only to the owner's workspace (workspaces.env_for)

COOKIE = "jp_session"
EXTENSION_HEADERS = ("x-elakku-extension", "x-jobpilot-extension")  # the second from extensions installed before the rename
SESSION_DAYS = 30
MIN_PASSWORD = 10
PUBLIC_PATHS = {"/login", "/signup", "/forgot", "/reset", "/privacy", "/terms", "/pricing", "/refunds", "/contact", "/healthz", "/sw.js",
                "/favicon.ico", "/.well-known/assetlinks.json"}  # plus /cal/<secret>.ics, /inbound/<code> and /billing/webhook
# The privacy notice's version. Change it (and CONSENT_CHANGES) whenever the notice changes in a way that matters:
# everyone who agreed to an older version is asked again before they continue.
PRIVACY_VERSION = "2026-12-08"  # Gmail can be connected online (read-only, app password)
CONSENT_CHANGES = ["Paid Pro passes are available. Payments are handled by Razorpay; we keep only the payment's ids, amount "
                   "and status, never card or bank details.",
                   "You can now send us questions, corrections and complaints about your data from your account page, "
                   "and see when we've answered."]
REQUEST_KINDS = {"question": "A question about my data", "correction": "Please correct something",
                 "complaint": "A complaint", "nominee": "Nominate someone to act for me"}
# Never passed through: these are the gateway's own, or would let a request pretend to be the gateway.
# accept-encoding: a workspace's page reaches the gateway uncompressed (the gateway may add a notice to it); the
# front door (Cloudflare) compresses for the browser.
DROP_REQUEST = {"host", "cookie", "authorization", "content-length", "connection", "keep-alive", "transfer-encoding", "upgrade",
                "accept-encoding"}
DROP_RESPONSE = {"content-length", "transfer-encoding", "connection", "keep-alive", "content-encoding"}

workspaces = Workspaces()
REPLIES_FIRST = 5 * 60  # seconds after start-up before the first replies check: a woken server answers its visitor first


async def sleep_awake(seconds: float, step: float = 60) -> None:
    """Wait `seconds` by the wall clock. asyncio's clock stops while a laptop sleeps, so after a night asleep the
    hourly check waited up to another hour once the lid opened (29 Dec: the morning search came late); this wakes
    within `step` seconds of the time having passed."""
    import asyncio
    end = time.time() + seconds
    while (left := end - time.time()) > 0:
        await asyncio.sleep(min(step, left))


@asynccontextmanager
async def lifespan(app):
    import asyncio

    async def reaper():
        n = 0
        while True:
            await asyncio.sleep(60)
            workspaces.stop_idle()
            budget.tick()  # the free plan's hours (app/hosted/budget.py)
            n += 1
            if n % 5 == 0 and budget.on():
                budget.save()
                warning = budget.should_warn()
                owner = next((u for u in store.users() if u["admin"] and u["tg_chat"]), None)
                if warning and owner and BOT["token"]:
                    try:
                        await tg("sendMessage", chat_id=owner["tg_chat"], text=warning)
                    except Exception as e:
                        log.warning("Budget warning not sent: %s", e)

    async def saver():  # hosts whose disk is wiped on restart: keep the data in the storage (app/hosted/sync.py)
        while True:
            await asyncio.sleep(SYNC_MINUTES * 60 * (2 if budget.slow() else 1))  # fewer saves near the limit
            try:
                await asyncio.to_thread(sync.save)
            except Exception:
                log.exception("Saving to the storage failed; trying again in %s minutes", SYNC_MINUTES)

    async def watch():  # a laptop copy or GitHub's run: notice soon when the server (or another copy) takes over
        while True:
            await asyncio.sleep(120)  # often enough to answer GitHub's search within its wait (12 minutes)
            try:
                if not sync.blocked():  # GitHub's daily search asking for the data (sync.ask_handover)
                    asker = await asyncio.to_thread(sync.handover_asked)
                    if asker:
                        await asyncio.to_thread(sync.step_aside, asker)
                        workspaces.stop_all()  # nothing writes while GitHub has the data (sync.paused)
                await asyncio.to_thread(sync.check_taken_over)
                await asyncio.to_thread(sync.server_back)  # the website answering again (every 10 minutes)
                if sync.blocked() and await asyncio.to_thread(sync.can_follow) and follow_newer():
                    return
            except Exception as e:  # the storage didn't answer: ask again next time
                log.info("Couldn't check who writes the data: %s", e)
            if sync.blocked() == sync.MAIN:
                return  # the server is back: the website is the place now

    async def warm():  # the people who signed in last are the likeliest to come next: have their workspace ready
        recent = sorted(store.users(), key=lambda u: u["last_seen"] or "", reverse=True)
        await workspaces.warm([u["id"] for u in recent])

    async def hourly():  # employers' replies within the hour while the server is awake (app/hosted/jobs.py)
        await asyncio.sleep(REPLIES_FIRST)
        while True:
            await hourly_round()
            await sleep_awake(3600)  # by the wall clock: a laptop copy searches soon after waking

    if not store.users():
        code = store.setup_code()
        log.warning("No accounts yet. Make the owner's account with the setup code %s%s", code,
                    f" ({PUBLIC_URL}/signup?invite={code})" if PUBLIC_URL else " (on /signup)")
    tasks = [asyncio.create_task(reaper()), asyncio.create_task(warm()), asyncio.create_task(hourly())]
    if BOT["token"]:
        await start_bot(tasks)
    TASKS[:] = tasks
    if sync.enabled():
        sync.mark_unchanged()
        tasks.append(asyncio.create_task(saver()))
        if sync.HOLDER != sync.MAIN:
            tasks.append(asyncio.create_task(watch()))
    yield
    for t in tasks:
        t.cancel()
    workspaces.stop_all()
    if sync.enabled():
        try:
            sync.save()
            sync.keep_budget()  # Render: a quiet spell's hours and traffic, when no save carried them (decision 127)
            if sync.HOLDER != sync.MAIN:
                sync.give_up_lease()  # a laptop copy closing: GitHub's daily run may search again
        except Exception:
            log.exception("Saving to the storage on shutdown failed")


# --- Telegram: one bot for the server; each linked chat talks to its own workspace ------------------------

BOT = {"username": "", "token": TELEGRAM_TOKEN}
TASKS: list = []  # the server's background tasks (a bot handed over later adds its own)


async def tg(method: str, wait: float = 20, token: str = "", **params) -> dict:
    async with httpx.AsyncClient(timeout=wait) as c:
        r = await c.post(f"https://api.telegram.org/bot{token or BOT['token']}/{method}", json=params)
    data = r.json()
    if not data.get("ok"):
        raise ValueError(data.get("description", "Telegram refused"))
    return data["result"]


async def start_bot(tasks: list) -> None:
    """Telegram calls the server for each message (it wakes a sleeping host); without a public https address, the
    server asks Telegram instead."""
    import asyncio
    try:
        BOT["username"] = (await tg("getMe"))["username"]  # for the "Link Telegram" button's t.me link
    except Exception as e:
        log.warning("Telegram: %s", telegram.said(e))
    if relay.configured():  # the always-on relay takes Telegram's calls; this server collects them (app/relay.py)
        tasks.append(asyncio.create_task(relay_loop()))
        return
    if os.environ.get("ELAKKU_TAKE_BOT") == "1":  # the online copy on the owner's laptop: nobody can call it, so it
        # asks Telegram itself, whatever public address is set. (Until 29 Dec an https address set for the laptop made
        # it point the bot at that address, the suspended server: taps and commands got 404 and were lost.)
        tasks.append(asyncio.create_task(telegram_loop()))
        return
    if PUBLIC_URL.startswith("https://"):
        try:
            await tg("setWebhook", url=PUBLIC_URL + "/telegram/hook", secret_token=hook_secret(),
                     allowed_updates=["message", "callback_query"])
            return
        except Exception as e:
            log.warning("Telegram webhook not set (%s): asking Telegram for messages instead", e)
    tasks.append(asyncio.create_task(telegram_loop()))


async def telegram_reply(update: dict) -> None:
    tap = update.get("callback_query") or {}
    msg = update.get("message") or tap.get("message") or {}
    chat, text = str((msg.get("chat") or {}).get("id", "")), (update.get("message") or {}).get("text") or ""
    if not chat:
        return
    if not text.startswith("/start "):
        # Everything from a linked chat (taps, typed answers, commands) goes to that person's workspace, which
        # answers with buttons, pictures and the CV (app/tgui.py), sending to the chat itself.
        user = store.by_telegram_chat(chat)
        if user:
            client = await workspaces.client(user["id"])
            await client.post("/telegram/update", json={"update": update, "chat": chat})
            return
        if tap:
            return
    if text.startswith("/start "):
        user = store.link_telegram(text.split(" ", 1)[1].strip(), chat)
        reply = (f"✅ Linked to your {APP_NAME} account.\n\nSend /review to see CVs waiting for your OK, or /swipe for new jobs."
                 if user else "That link has expired. Make a new one in Account and privacy.")
    else:
        reply = f"Connect this chat from your {APP_NAME} account: Account and privacy → Telegram."
    await tg("sendMessage", chat_id=chat, text=reply[:4000], disable_web_page_preview=True)


def hook_secret() -> str:
    """What Telegram sends with each webhook call, so only Telegram can post updates here."""
    return hmac.new(SESSION_SECRET.encode(), b"telegram-webhook", "sha256").hexdigest()[:48]


async def relay_loop() -> None:
    """The bot's updates from the relay (or from Telegram itself while the relay is down: relay.Feed decides)."""
    import asyncio
    feed = relay.Feed(BOT["token"])
    if feed.mode == "relay":
        try:  # the bot may still point at this server's own address from before the relay
            await asyncio.to_thread(feed.point_bot_at_relay)
        except Exception as e:
            log.warning("Relay: couldn't point the bot at it yet (%s)", e)
    while True:
        if sync.paused():  # GitHub's search has the data: taps wait in the queue until this copy starts again
            await asyncio.sleep(10)
            continue
        try:
            updates = await asyncio.to_thread(feed.updates)
            for u in updates:
                try:
                    await telegram_reply(u)
                except Exception as e:  # one bad message must not stop the bot
                    log.warning("Telegram message failed: %s", e)
            await asyncio.to_thread(feed.done, updates)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("Relay: %s", e)
            await asyncio.sleep(30)
        await asyncio.sleep(feed.wait())


async def telegram_loop() -> None:
    import asyncio
    offset = 0
    if os.environ.get("ELAKKU_TAKE_BOT") == "1":  # the online version run on the owner's laptop (app/online_here.py):
        try:  # Telegram gives messages to the webhook (the suspended server) or to getUpdates, never both
            await tg("deleteWebhook")
        except Exception as e:
            log.warning("Telegram: %s", telegram.said(e))
    while True:
        try:
            if sync.blocked() == sync.MAIN:  # the website is back and set its webhook: the bot is its job again
                log.info("Telegram: the website is back, so this copy stops asking for messages")
                return
            if not BOT["username"]:
                BOT["username"] = (await tg("getMe"))["username"]
            if sync.paused():  # GitHub's search has the data: Telegram keeps the messages meanwhile
                await asyncio.sleep(10)
                continue
            for u in await tg("getUpdates", wait=65, offset=offset, timeout=50):
                offset = u["update_id"] + 1
                try:
                    await telegram_reply(u)
                except Exception as e:  # one bad message must not stop the bot
                    log.warning("Telegram message failed: %s", e)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("Telegram: %s", telegram.said(e))
            if "webhook is active" in str(e) and await asyncio.to_thread(sync.server_back, 120):
                continue  # the website set its webhook on starting: stop at the top of the loop
            await asyncio.sleep(30)


def acts_here() -> bool:
    """Whether this copy does the hourly work that reaches people (employers' replies, Telegram cards): not while
    it stepped aside for GitHub's search, nor once another copy took over (the website back, decision 120), since
    nothing it does is saved any more and the other copy does the same work."""
    return not sync.paused() and not sync.blocked()


def follow_newer() -> bool:
    """The laptop copy starts again from the newer data another copy saved (nothing here was unsaved), instead of
    sitting all night on older data (25 Dec 2026). Same process (exec), so the service manager keeps watching it."""
    if os.environ.get("ELAKKU_SYNC_HOLDER") != "laptop" or os.name == "nt":
        return False  # Windows has no exec: the page asks for a restart instead
    import sys
    why = sync.took_back()
    if why == "nothing new":
        log.warning("%s's search finished with nothing new to save: this copy starts again with its own data",
                    sync.blocked())
    elif why:
        log.warning("%s's search saved nothing within %d minutes: this copy takes the data back and starts again",
                    sync.blocked(), sync.FOLLOW_AFTER_HANDOVER)
    else:
        log.warning("%s saved newer data and nothing here was unsaved: starting again with it", sync.blocked())
    workspaces.stop_all()
    os.execv(sys.executable, [sys.executable, "-m", "app.online_here"])
    return True


MAIN_TAG = b'<main id="main"'  # where the server's notice goes on the app's pages (app/templates/base.html)


def taken_over_notice() -> str:
    """On a laptop copy, once another copy has taken over: changes here aren't saved any more."""
    who = sync.blocked() if sync.HOLDER != sync.MAIN else ""
    if not who:
        return ""
    where = "the website is back" if who == sync.MAIN else f"{who} saved newer data"
    return (f"This copy no longer saves: {where}. Changes made here from now on are kept nowhere. Close it (Ctrl+C) "
            + ("and use the website." if who == sync.MAIN else "and start it again to get the newest data."))
BODY_LIMIT = 60 * 1024 * 1024  # the biggest thing anyone sends is a laptop backup (IMPORT_LIMIT, 50 MB)
HOOK_LIMIT = 1024 * 1024       # webhooks and pairing: a few KB, and anyone can send them
SMALL_BODIES = ("/whatsapp/hook", "/telegram/hook", "/billing/webhook", "/pair/start", "/pair/claim", "/cron/daily")


# When someone last used Elakku (pages, Telegram, WhatsApp, the extension), not counting the laptop's own asks for
# work. A free Render server sleeps after 15 quiet minutes and is stopped for the month once its free hours or
# traffic run out; a laptop asking every minute kept it awake day and night. So the laptop asks every minute only
# while someone is around, otherwise every half hour (app/worker.py reads x-elakku-next).
_last_seen = [time.time()]
QUIET = ("/api/worker/", "/healthz", "/static/", "/cron/", "/favicon")


class QuietChecks(logging.Filter):
    """The laptop asks every minute (/healthz, /api/worker/next): two log lines a minute buried everything else. Their
    answers are logged only when something went wrong (uvicorn's access record: client, method, path, version, status)."""
    def filter(self, record: logging.LogRecord) -> bool:
        a = record.args
        if isinstance(a, tuple) and len(a) == 5 and isinstance(a[4], int) and a[4] < 400:
            return not str(a[2]).startswith(("/healthz", "/api/worker/next"))
        return True


logging.getLogger("uvicorn.access").addFilter(QuietChecks())
BUSY_WAIT, QUIET_WAIT, BUSY_FOR = 60, 1800, 20 * 60


def worker_wait() -> int:
    wait = BUSY_WAIT if time.time() - _last_seen[0] < BUSY_FOR else QUIET_WAIT
    return wait * 3 if budget.slow() else wait  # near the free plan's limit: the laptop asks less often


PAUSED_PAGE = ("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'>"
               "<meta http-equiv=refresh content=30><title>Elakku: back in a few minutes</title>"
               "<body style='font:16px/1.5 system-ui,sans-serif;max-width:32rem;margin:15vh auto;padding:0 1rem'>"
               "<h1>Back in a few minutes</h1><p>GitHub's daily job search is using your data right now. This copy "
               "waits so nothing gets lost, then opens again by itself with the new jobs. This page refreshes on its "
               "own.</p></body>")


class BodyLimit:
    """Refuse a request body over its limit before anything reads it: on a 512 MB server a few huge POSTs to a webhook
    (whose signature is checked only after reading the body) would stop it for everyone."""

    def __init__(self, inner):
        self.inner = inner

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.inner(scope, receive, send)
        if sync.paused() and not scope["path"].startswith(("/healthz", "/static/", "/favicon")):
            return await Response(PAUSED_PAGE, status_code=503, media_type="text/html",
                                  headers={"Retry-After": "60", "Cache-Control": "no-store"})(scope, receive, send)
        if not scope["path"].startswith(QUIET):
            _last_seen[0] = time.time()
        limit = HOOK_LIMIT if scope["path"] in SMALL_BODIES else BODY_LIMIT
        length = dict(scope.get("headers") or []).get(b"content-length", b"")
        if length.isdigit() and int(length) > limit:
            return await Response("Too large.", status_code=413)(scope, receive, send)
        seen = 0

        async def counted():
            nonlocal seen
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > limit:  # sent without a length: stop reading, as if the sender went away
                return {"type": "http.disconnect"}
            return message

        async def sending(message):  # the free plan's traffic allowance (app/hosted/budget.py)
            if message.get("type") == "http.response.body":
                budget.sent(len(message.get("body", b"")))
            await send(message)

        await self.inner(scope, counted, sending)


app = FastAPI(title=f"{APP_NAME} gateway", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(BodyLimit)
app.mount("/static", CachedStatic(directory=ROOT / "app" / "static"), name="static")
templates = Jinja2Templates(directory=ROOT / "app" / "templates" / "hosted")


def render(request: Request, template: str, status: int = 200, **ctx) -> HTMLResponse:
    base = {"app_name": APP_NAME, "contact": CONTACT_EMAIL, "on_laptop": os.environ.get("ELAKKU_SYNC_HOLDER") == "laptop", "operator": OPERATOR or APP_NAME, "region": SERVER_REGION,
            "public_url": PUBLIC_URL, "user": current_user(request), "billing_on": billing.enabled(), "plans": billing.PLANS,
            "rupees": billing.rupees, "refund_days": REFUND_DAYS, "address": OPERATOR_ADDRESS, "notice": store.notice(),
            "privacy_version": PRIVACY_VERSION, "free_ai": billing.FREE_AI_PER_MONTH, "pro_ai": billing.PRO_AI_PER_MONTH}
    return templates.TemplateResponse(request, template, {**base, **ctx}, status_code=status)


# --- sessions --------------------------------------------------------------------------------------------

def _sign(text: str) -> str:
    return hmac.new(SESSION_SECRET.encode(), text.encode(), hashlib.sha256).hexdigest()


def new_session(user) -> str:
    body = f"{user['id']}.{user['session_v']}.{int(time.time()) + SESSION_DAYS * 86400}"
    return f"{body}.{_sign(body)}"


def current_user(request: Request):
    if hasattr(request.state, "user"):
        return request.state.user
    user = None
    value = request.cookies.get(COOKIE, "")
    parts = value.split(".")
    if len(parts) == 4 and all(p.isdigit() for p in parts[:3]):
        body = ".".join(parts[:3])
        if hmac.compare_digest(parts[3], _sign(body)) and int(parts[2]) > time.time() and not store.session_ended(parts[3]):
            u = store.get(int(parts[0]))
            if u and u["session_v"] == int(parts[1]):
                user = u
    if user is None and request.url.path.startswith("/api/"):
        auth_header = request.headers.get("authorization", "")
        if auth_header.lower().startswith("bearer "):
            user = store.by_api_key(auth_header[7:].strip())  # the browser extension, only for /api/
    request.state.user = user
    return user


def client_ip(request: Request) -> str:
    """The visitor's address as the proxy in front of this server saw it (see CLIENT_IP_HEADER in config.py)."""
    if TRUST_PROXY:
        if CLIENT_IP_HEADER and request.headers.get(CLIENT_IP_HEADER, "").strip():
            return request.headers[CLIENT_IP_HEADER].strip()[:64]
        hops = [x.strip() for x in request.headers.get("x-forwarded-for", "").split(",") if x.strip()]
        if hops:
            return hops[-min(PROXY_HOPS, len(hops))][:64]
    return request.client.host if request.client else "?"


def signed_in(response: Response, request: Request, user) -> Response:
    https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(COOKIE, new_session(user), max_age=SESSION_DAYS * 86400, httponly=True, samesite="lax", secure=https)
    return response


def to_login(request: Request) -> RedirectResponse:
    nxt = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    return RedirectResponse("/login?next=" + quote(auth.safe_next(nxt)), status_code=303)


def same_site(request: Request) -> bool:
    """Forms that change something must come from this site (stops other sites submitting them)."""
    origin = request.headers.get("origin") or request.headers.get("referer") or ""
    if not origin:
        return True  # some browsers omit both; the SameSite cookie still protects these requests
    own = {request.headers.get("x-forwarded-host") or request.headers.get("host", "")}
    if PUBLIC_URL:  # e.g. a Netlify front door that forwards here (deploy/netlify/)
        own.add(re.sub(r"^https?://", "", PUBLIC_URL).split("/")[0])
    m = re.match(r"https?://([^/]+)", origin)
    return m is not None and m.group(1) in own


# --- public pages ----------------------------------------------------------------------------------------

@app.get("/healthz")
def healthz():
    # Which commit is running (Render sets RENDER_GIT_COMMIT), so a deploy can be checked from outside.
    # And whether the data is kept in the private storage (Hugging Face), and when it last saved: no data in it.
    return {"ok": True, "version": os.environ.get("RENDER_GIT_COMMIT", "")[:7],
            "storage": sync.where_to(sync.SYNC_REMOTE)[0] if sync.enabled() else "off", "saved": sync._state["saved"],
            "holder": sync.HOLDER}  # "laptop" for ./online-here.sh: the laptop's form filler then works for it


@app.get("/sw.js")
def service_worker():
    return FileResponse(ROOT / "app" / "static" / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/.well-known/assetlinks.json")
def assetlinks():
    """Lets the Android app open this server full screen (app/android.py)."""
    from .. import android
    return android.asset_links()


@app.get("/privacy", response_class=HTMLResponse)
def privacy(request: Request):
    return render(request, "privacy.html")


@app.get("/terms", response_class=HTMLResponse)
def terms(request: Request):
    return render(request, "terms.html")


@app.get("/pricing", response_class=HTMLResponse)
def pricing(request: Request):
    return render(request, "pricing.html")


@app.get("/refunds", response_class=HTMLResponse)
def refunds(request: Request):
    return render(request, "refunds.html")


@app.get("/contact", response_class=HTMLResponse)
def contact(request: Request):
    return render(request, "contact.html")


@app.get("/consent", response_class=HTMLResponse)
def consent_page(request: Request, next: str = "/"):
    if not current_user(request):
        return to_login(request)
    return render(request, "consent.html", changes=CONSENT_CHANGES, next=auth.safe_next(next))


@app.post("/consent")
def consent_accept(request: Request, agree: str = Form(""), next: str = Form("/")):
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)
    if not agree:
        return render(request, "consent.html", 400, changes=CONSENT_CHANGES, next=auth.safe_next(next),
                      error="Tick the box to continue, or download your data and delete your account.")
    store.record_consent(user["id"], PRIVACY_VERSION)
    return RedirectResponse(auth.safe_next(next), status_code=303)


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/", error: str = "", msg: str = ""):
    if current_user(request):
        return RedirectResponse(auth.safe_next(next), status_code=303)
    return render(request, "login.html", next=auth.safe_next(next), error=error, msg=msg)


@app.post("/login")
def login(request: Request, email: str = Form(""), password: str = Form(""), next: str = Form("/")):
    ip = client_ip(request)
    account = "account:" + email.strip().lower()  # also per account, so changing address doesn't get more tries
    if auth.too_many_failures(ip) or auth.too_many_failures(account):
        return render(request, "login.html", 429, next=auth.safe_next(next), email=email,
                      error="Too many wrong passwords. Wait 15 minutes and try again.")
    user = store.check_login(email, password)
    if not user:
        auth.record_failure(ip)
        auth.record_failure(account)
        return render(request, "login.html", 401, next=auth.safe_next(next), email=email, error="Wrong email or password.")
    store.touch(user["id"])
    return signed_in(RedirectResponse(auth.safe_next(next), status_code=303), request, user)


@app.get("/signup", response_class=HTMLResponse)
def signup_page(request: Request, invite: str = ""):
    return render(request, "signup.html", invite=invite, min_password=MIN_PASSWORD, first=not store.users())


# On an empty server the first account becomes the admin. It needs a code like everyone else's: the setup code, which
# the server writes in its log at start (Render: elakku -> Logs), or one made with `python -m app.hosted invite` on
# a server with a command line. So a stranger who finds a fresh (or not yet restored) server can't take it over.
_first_account = threading.Lock()


@app.post("/signup")
def signup(request: Request, invite: str = Form(""), name: str = Form(""), email: str = Form(""),
           password: str = Form(""), confirm: str = Form(""), adult: str = Form(""), agree: str = Form("")):
    form = {"invite": invite, "name": name, "email": email, "min_password": MIN_PASSWORD}
    error = ""
    if auth.too_many_failures(client_ip(request)):
        error = "Too many attempts. Wait 15 minutes and try again."
    elif not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email.strip()):
        error = "Enter a valid email address."
    elif len(password) < MIN_PASSWORD:
        error = f"Use a password of at least {MIN_PASSWORD} characters."
    elif password != confirm:
        error = "The two passwords don't match."
    elif not adult:
        error = f"{APP_NAME} is for people aged 18 or over."
    elif not agree:
        error = "Please read and accept the privacy notice and terms."
    if not error:
        try:
            with _first_account:
                first = not store.users()
                if first and not store.invite_open(invite):
                    raise ValueError("That setup code isn't right. It's in the server's log, on the line "
                                     "\"No accounts yet\".")
                uid = store.create_user(email, name, password, invite,
                                        consent=time.strftime("%Y-%m-%dT%H:%M:%S"), consent_version=PRIVACY_VERSION)
                if first:
                    store.make_admin(email)
        except ValueError as e:
            auth.record_failure(client_ip(request))
            error = str(e)
    if error:
        return render(request, "signup.html", 400, error=error, first=not store.users(), **form)
    log.info("New account #%s", uid)
    return signed_in(RedirectResponse("/setup", status_code=303), request, store.get(uid))


@app.post("/logout")
def logout(request: Request):
    """Signs this device out on the server too: a copy of its cookie stops working (other devices stay signed in)."""
    parts = request.cookies.get(COOKIE, "").split(".")
    if len(parts) == 4 and parts[2].isdigit() and hmac.compare_digest(parts[3], _sign(".".join(parts[:3]))):
        store.end_session(parts[3], int(parts[2]))
    r = RedirectResponse("/login?msg=" + quote("Signed out."), status_code=303)
    r.delete_cookie(COOKIE)
    return r


# --- forgot password: the server has no mail, so the link goes to the person's own Telegram chat -------------------

@app.get("/forgot", response_class=HTMLResponse)
def forgot_page(request: Request):
    return render(request, "forgot.html", telegram=bool(BOT["token"]), minutes=store.RESET_MINUTES)


@app.post("/forgot", response_class=HTMLResponse)
def forgot(request: Request, email: str = Form("")):
    """The same answer whatever the address, so the page doesn't tell which emails have accounts; the link is sent
    after the answer, so the time taken doesn't tell either. Limited per device address and per email address."""
    ip, account = "forgot-ip:" + client_ip(request), "forgot-account:" + email.strip().lower()
    if not same_site(request):
        raise HTTPException(403)
    if not BOT["token"]:  # no bot on this server: only the operator can help
        return render(request, "forgot.html", telegram=False)
    if auth.too_many_failures(ip) or auth.too_many_failures(account):
        return render(request, "forgot.html", 429, telegram=True, minutes=store.RESET_MINUTES, email=email,
                      error="Too many requests. Wait 15 minutes and try again.")
    auth.record_failure(ip)
    auth.record_failure(account)
    user = store.by_email(email)
    token = store.new_reset(user["id"]) if user and user["tg_chat"] else None
    page = render(request, "forgot.html", telegram=True, minutes=store.RESET_MINUTES, sent=True)
    if token:
        link = f"{PUBLIC_URL or str(request.base_url).rstrip('/')}/reset?token={token}"
        page.background = BackgroundTask(send_reset, user["tg_chat"], link)
    return page


async def send_reset(chat: str, link: str) -> None:
    try:
        await tg("sendMessage", chat_id=chat, disable_web_page_preview=True,
                 text=f"🔑 Someone asked to reset your {APP_NAME} password. If it was you, open this link within "
                      f"{store.RESET_MINUTES} minutes to set a new one (it works once):\n\n{link}\n\n"
                      "If it wasn't you, ignore this message: your password stays as it is.")
    except (ValueError, httpx.HTTPError) as e:
        log.warning("Telegram: reset link not sent: %s", e)


@app.get("/reset", response_class=HTMLResponse)
def reset_page(request: Request, token: str = ""):
    """Opening the link changes nothing (a link preview mustn't use it up); the form below it does."""
    return render(request, "reset.html", token=token, valid=store.reset_user(token) is not None, min_password=MIN_PASSWORD)


@app.post("/reset", response_class=HTMLResponse)
def reset(request: Request, token: str = Form(""), password: str = Form(""), confirm: str = Form("")):
    """A new password with sign-up's rules; every other session ends, and this device is signed in."""
    ip = client_ip(request)
    if not same_site(request):
        raise HTTPException(403)
    form = {"token": token, "min_password": MIN_PASSWORD}
    if auth.too_many_failures(ip):
        return render(request, "reset.html", 429, valid=True, error="Too many attempts. Wait 15 minutes and try again.", **form)
    if not store.reset_user(token):
        auth.record_failure(ip)
        return render(request, "reset.html", 400, valid=False, **form)
    if len(password) < MIN_PASSWORD:
        return render(request, "reset.html", 400, valid=True, error=f"Use a password of at least {MIN_PASSWORD} characters.", **form)
    if password != confirm:
        return render(request, "reset.html", 400, valid=True, error="The two passwords don't match.", **form)
    user = store.use_reset(token, password)
    if not user:
        return render(request, "reset.html", 400, valid=False, **form)
    store.touch(user["id"])
    log.info("Password reset with a one-time link for account #%s", user["id"])
    return signed_in(RedirectResponse("/?msg=" + quote("Password changed. Other devices are signed out."), status_code=303),
                     request, user)


# --- account ---------------------------------------------------------------------------------------------

def need_user(request: Request):
    user = current_user(request)
    if not user:
        raise HTTPException(401)
    return user


@app.get("/account", response_class=HTMLResponse)
def account(request: Request, msg: str = "", error: str = "", new_key: str = "", new_calendar: str = "", tg_link: str = "",
            wa_link: str = "", wa_code: str = ""):
    user = current_user(request)
    if not user:
        return to_login(request)
    size = sum(f.stat().st_size for f in home(user["id"]).rglob("*") if f.is_file()) if home(user["id"]).exists() else 0
    pays = store.payments(user["id"])
    return render(request, "account.html", inbox=store.inbox_address(user), msg=msg, error=error, new_key=new_key,
                  new_calendar=new_calendar, tg_link=tg_link, tg_bot=BOT["username"] if BOT["token"] else "",
                  wa_on=whatsapp.configured(), wa_link=wa_link, wa_code=wa_code, wa_number=whatsapp.number(),
                  wa_open=whatsapp.window_open(user) if user["wa_number"] else False,
                  pro=store.is_pro(user), ai_used=store.ai_used(user["id"]), ai_limit=billing.ai_limit(user),
                  payments=pays, refundable={p["payment_id"] for p in pays if billing.refundable(p)},
                  requests=store.requests_for(user["id"]), request_kinds=REQUEST_KINDS,
                  size_mb=round(size / 1_000_000, 1), min_password=MIN_PASSWORD)


@app.post("/account/password")
def account_password(request: Request, current: str = Form(""), password: str = Form(""), confirm: str = Form("")):
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)
    if not store.check_login(user["email"], current):
        auth.record_failure(client_ip(request))
        return RedirectResponse("/account?error=" + quote("Your current password is wrong."), status_code=303)
    if len(password) < MIN_PASSWORD or password != confirm:
        return RedirectResponse("/account?error=" + quote(f"New passwords must match and have at least {MIN_PASSWORD} characters."),
                                status_code=303)
    store.set_password(user["id"], password)
    return signed_in(RedirectResponse("/account?msg=" + quote("Password changed. Other devices are signed out."), status_code=303),
                     request, store.get(user["id"]))


@app.post("/account/extension-key")
def account_extension_key(request: Request, action: str = Form("new")):
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)
    if action == "remove":
        store.remove_api_key(user["id"])
        return RedirectResponse("/account?msg=" + quote("Extension key removed.") + "#extension", status_code=303)
    if action == "laptop-remove":
        store.remove_device_key(user["id"])
        return RedirectResponse("/account?msg=" + quote("The laptop is disconnected.") + "#laptop", status_code=303)
    key = store.new_api_key(user["id"])
    request.state.user = store.get(user["id"])
    # Shown once, on this page only; never put in a link.
    return account(request, msg="", error="", new_key=key)


@app.post("/account/calendar")
def account_calendar(request: Request, action: str = Form("new")):
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)
    if action == "remove":
        store.remove_calendar_token(user["id"])
        return RedirectResponse("/account?msg=" + quote("Calendar link turned off.") + "#calendar", status_code=303)
    token = store.new_calendar_token(user["id"])
    request.state.user = store.get(user["id"])
    base = PUBLIC_URL or str(request.base_url).rstrip("/")
    return account(request, msg="", error="", new_calendar=f"{base}/cal/{token}.ics")


@app.get("/cal/{token}.ics")
async def calendar_feed(token: str):
    """Interviews and follow-ups for calendar apps that subscribe to this secret link (Google Calendar: From URL)."""
    user = store.by_calendar_token(token)
    if not user:
        raise HTTPException(404)
    client = await workspaces.client(user["id"])
    r = await client.get("/calendar.ics")
    return Response(r.content, status_code=r.status_code, media_type="text/calendar")


@app.post("/account/telegram")
def account_telegram(request: Request, action: str = Form("link")):
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)
    if action == "unlink":
        store.unlink_telegram(user["id"])
        workspaces.stop(user["id"])  # restarts without the chat, so alerts stop
        return RedirectResponse("/account?msg=" + quote("Telegram disconnected.") + "#telegram", status_code=303)
    code = store.new_telegram_code(user["id"])
    request.state.user = store.get(user["id"])
    return account(request, msg="", error="", tg_link=f"https://t.me/{BOT['username']}?start={code}" if BOT["username"] else "")


@app.post("/account/whatsapp")
def account_whatsapp(request: Request, action: str = Form("link")):
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)
    if action == "unlink":
        store.unlink_whatsapp(user["id"])
        workspaces.stop(user["id"])  # restarts without WhatsApp, so nothing more goes there
        return RedirectResponse("/account?msg=" + quote("WhatsApp disconnected.") + "#whatsapp", status_code=303)
    if not whatsapp.configured():
        return RedirectResponse("/account#whatsapp", status_code=303)
    code = store.new_whatsapp_code(user["id"])
    request.state.user = store.get(user["id"])
    return account(request, msg="", error="", wa_link=whatsapp.link_url(code), wa_code=code)


# --- WhatsApp: one number for the server; each linked number talks to its own workspace (app/hosted/whatsapp.py) ---

@app.get("/whatsapp/hook")
def whatsapp_verify(request: Request):
    """Meta checks the webhook once, when it's saved in the Meta app."""
    challenge = whatsapp.verify(request.query_params)
    if challenge is None:
        raise HTTPException(403)
    return Response(challenge, media_type="text/plain")


@app.post("/whatsapp/hook")
async def whatsapp_hook(request: Request):
    """Meta's webhook: each message or tap arrives here (and wakes the server). Answered at once; replies follow."""
    import asyncio
    body = await request.body()
    if not whatsapp.configured() or not whatsapp.signed(body, request.headers.get("x-hub-signature-256", "")):
        raise HTTPException(403)
    try:
        payload = json.loads(body)
    except ValueError:
        raise HTTPException(400)

    async def handle():
        for m in whatsapp.incoming(payload):
            try:
                await whatsapp_message(m)
            except Exception as e:  # one bad message must not stop the others
                log.warning("WhatsApp message failed: %s", e)
    asyncio.create_task(handle())
    return {"ok": True}


WHATSAPP_FILE_MAX = 10_000_000  # bytes: a CV, as on Telegram (tgui.CV_MAX)


# Numbers with no account, and when each was last answered. Every reply counts toward the server's free messages a
# month, shared by everyone, so a stranger gets one answer a day however much they write.
_strangers: dict[str, str] = {}


def _answer_stranger(number: str) -> bool:
    today = time.strftime("%Y-%m-%d")
    if _strangers.get(number) == today:
        return False
    if len(_strangers) > 5000:
        _strangers.clear()
    _strangers[number] = today
    return True


async def whatsapp_message(m: dict) -> None:
    link = whatsapp.LINK.match(m["text"] or "")
    if link:
        user = store.link_whatsapp(link.group(1), m["from"])
        if user:
            workspaces.stop(user["id"])  # starts again knowing the number
            await whatsapp.reply(m["from"], f"✅ Linked to your {APP_NAME} account. Send *menu* to see what I can do.")
        elif _answer_stranger(m["from"]):
            await whatsapp.reply(m["from"], "That code has expired. Make a new one in Account and privacy → WhatsApp.")
        return
    user = store.by_whatsapp(m["from"])
    if not user:
        if _answer_stranger(m["from"]):
            await whatsapp.reply(m["from"], f"Connect this number from your {APP_NAME} account first: Account and privacy → "
                                            f"WhatsApp{f' on {PUBLIC_URL}' if PUBLIC_URL else ''}.")
        return
    store.whatsapp_heard(user["id"])  # the free 24-hour window is open again
    update = {"text": m["text"], "tap": m["tap"], "other": m.get("other", "")}
    doc = m.get("document")
    if doc:  # your CV as a file: fetched here (only the server has Meta's token), read by your own workspace
        import base64
        try:
            data = await whatsapp.download(doc["id"], WHATSAPP_FILE_MAX)
            update["file"] = {"name": doc["name"], "mime": doc["mime"], "data": base64.b64encode(data).decode()}
        except ValueError:
            update["file"] = {"name": doc["name"], "mime": doc["mime"], "error": "too big"}
        except (httpx.HTTPError, KeyError) as e:
            log.warning("WhatsApp file download failed: %s", e)
            update["file"] = {"name": doc["name"], "mime": doc["mime"], "error": "download"}
    client = await workspaces.client(user["id"])
    await client.post("/whatsapp/update", json=update)


@app.post("/internal/whatsapp/send")
async def whatsapp_send(request: Request):
    """A workspace sending to its own person's WhatsApp, through the server's number (only while the window is open).
    Its secret is its own account's, so it can't send to anyone else's number."""
    try:
        d = await request.json()
        uid = int(d.get("uid") or 0)
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400)
    if not GATEWAY_SECRET or uid <= 0 or \
            not hmac.compare_digest(request.headers.get("x-elakku-gateway", ""), workspace_secret(uid)):
        raise HTTPException(403)
    return await whatsapp.send_for(uid, d.get("messages") or [])


@app.post("/internal/relay")
async def relay_setup(request: Request):
    """The owner's workspace setting up (or turning off) the always-on relay for this server's bot."""
    import asyncio
    try:
        d = await request.json()
        uid = int(d.get("uid") or 0)
    except (ValueError, TypeError, AttributeError):
        raise HTTPException(400)
    if not GATEWAY_SECRET or uid <= 0 or \
            not hmac.compare_digest(request.headers.get("x-elakku-gateway", ""), workspace_secret(uid)):
        raise HTTPException(403)
    user = store.get(uid)
    if not user or not user["admin"]:
        raise HTTPException(403, "Only the owner of this server sets up its relay.")
    if d.get("action") == "off":
        relay.forget()
        return {"ok": True, "message": "Relay turned off. Restart the server to take the bot back."}
    if not BOT["token"]:
        return {"ok": False, "message": "This server has no Telegram bot yet."}
    try:
        cfg = await asyncio.to_thread(relay.deploy, d.get("token") or "", BOT["token"], user["tg_chat"] or "")
    except ValueError as e:
        return {"ok": False, "message": str(e)}
    for t in TASKS:  # the old loop (webhook or polling) stops; the relay loop takes over
        if getattr(t.get_coro(), "__name__", "") == "telegram_loop":
            t.cancel()
    TASKS.append(asyncio.create_task(relay_loop()))
    return {"ok": True, "message": f"Always on: your bot now goes through {cfg['url']}."}


# --- a laptop's Elakku connecting to this account, with no key to copy ---------------------------------------

def _laptop_page(back: str) -> str:
    """Where to send the person after Connect: only their own laptop's Elakku (never another site)."""
    return back if re.fullmatch(r"http://(127\.0\.0\.1|localhost):\d{2,5}/connections[\w/#?=&.-]*", back or "") else ""


_pair_asks: dict[str, list[float]] = {}


@app.post("/pair/start")
def pair_start(request: Request):
    """A laptop asks to connect: a code for the person to approve here, and a secret only that laptop knows."""
    ip, now = client_ip(request), time.time()
    asks = [t for t in _pair_asks.get(ip, []) if now - t < 3600]
    if len(asks) >= 10:  # one address can't fill the waiting list and block everyone's laptops
        raise HTTPException(429, "Too many connection requests from here. Try again in an hour.")
    if len(_pair_asks) > 5000:
        _pair_asks.clear()
    _pair_asks[ip] = asks + [now]
    try:
        code, secret = store.new_pair()
    except ValueError as e:
        raise HTTPException(429, str(e))
    return {"code": code, "secret": secret}


@app.get("/pair", response_class=HTMLResponse)
def pair_page(request: Request, code: str = "", back: str = ""):
    user = current_user(request)
    if not user:
        return to_login(request)
    row = store.pair_waiting(code)
    if row and time.time() - row["created"] > store.APPROVE_MINUTES * 60:
        row = None
    started = time.strftime("%d %b, %H:%M UTC", time.gmtime(row["created"])) if row else ""
    return render(request, "pair.html", code=code if row and not row["uid"] else "", started=started, back=_laptop_page(back),
                  done=False)


@app.post("/pair", response_class=HTMLResponse)
def pair_approve(request: Request, code: str = Form(""), back: str = Form("")):
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)
    if not store.approve_pair(code, user["id"]):
        return render(request, "pair.html", code="", started="", back="", done=False)
    return render(request, "pair.html", code="", started="", back=_laptop_page(back), done=True)


@app.post("/pair/claim")
async def pair_claim(request: Request):
    """The laptop collects its key once the person pressed Connect: {"key"}, or {"waiting": true}."""
    body = await request.json()
    key = store.claim_pair(str(body.get("code", "")), str(body.get("secret", "")))
    if key is None:
        raise HTTPException(404, "That connection request has expired. Start again on the laptop.")
    return {"key": key} if key else {"waiting": True}


@app.post("/api/telegram/adopt")
async def telegram_adopt(request: Request):
    """A laptop hands over its Telegram bot: this server answers it from now on (the laptop stops asking Telegram
    once the webhook is set), and the laptop's chat is linked to this account. Only the server's owner can give the
    server its bot; anyone else can only link their chat to the bot the server already has."""
    user = current_user(request)
    if not user:
        raise HTTPException(401)
    body = await request.json()
    token, chat = str(body.get("token", "")).strip(), str(body.get("chat", "")).strip()
    if not re.fullmatch(r"\d{5,}:[\w-]{30,}", token) or (chat and not re.fullmatch(r"-?\d{3,20}", chat)):
        raise HTTPException(400, "That isn't a Telegram bot token and chat.")
    try:
        me = await tg("getMe", token=token)
    except (ValueError, httpx.HTTPError):
        raise HTTPException(400, "Telegram didn't accept that bot token.")
    if BOT["token"] and BOT["token"] != token:
        raise HTTPException(409, f"This server already answers @{BOT['username'] or 'its own bot'}. Link your chat from "
                                 "Account and privacy → Telegram instead.")
    if not BOT["token"]:
        if not store.is_owner(user):
            raise HTTPException(403, "Only the person who runs this server can give it a bot.")
        TELEGRAM_FILE.write_text(token)
        TELEGRAM_FILE.chmod(0o600)
        os.environ["ELAKKU_TELEGRAM_TOKEN"] = BOT["token"] = token  # workspaces started from now on get it
        await start_bot(TASKS)
        for uid in list(workspaces.procs):  # running ones start again with it when next used
            workspaces.stop(uid)
        if sync.enabled():
            threading.Thread(target=sync.save, kwargs={"force": True}, daemon=True).start()
    if chat:
        store.set_telegram_chat(user["id"], chat)
        workspaces.stop(user["id"])  # starts again with the chat, so alerts go there
        try:
            await tg("sendMessage", chat_id=chat, text=f"✅ The online {APP_NAME} answers here now, so it works when your "
                     "laptop is off.\n\nSend /review for CVs waiting for your OK, or /swipe for new jobs.")
        except (ValueError, httpx.HTTPError) as e:
            log.warning("Telegram: %s", telegram.said(e))
    return {"ok": True, "bot": me["username"]}


@app.post("/account/request")
def account_request(request: Request, kind: str = Form(...), message: str = Form("")):
    """A question, correction, complaint or nomination about the person's data. Answered from /admin."""
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)
    if kind not in REQUEST_KINDS or len(message.strip()) < 5:
        return RedirectResponse("/account?error=" + quote("Choose what it's about and write a few words.") + "#data-requests",
                                status_code=303)
    rid = store.add_request(user["id"], user["email"], kind, message.strip())
    log.info("Data request #%s (%s) from account #%s", rid, kind, user["id"])
    return RedirectResponse("/account?msg=" + quote(f"Sent. Request #{rid} is recorded; the answer will appear here.")
                            + "#data-requests", status_code=303)


# --- plans and payments ----------------------------------------------------------------------------------

@app.post("/billing/order", response_class=HTMLResponse)
def billing_order(request: Request, plan: str = Form(...)):
    """Start buying a Pro pass: create the Razorpay order, then open Razorpay's own payment window."""
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)
    if not billing.enabled() or plan not in billing.PLANS:
        raise HTTPException(404)
    try:
        order = billing.create_order(user, plan)
    except (ValueError, httpx.HTTPError) as e:
        log.warning("Razorpay order failed: %s", e)
        return RedirectResponse("/account?error=" + quote("Payments aren't working right now. Nothing was charged; try again later.")
                                + "#plan", status_code=303)
    return render(request, "checkout.html", order=order, plan=billing.PLANS[plan], key_id=RAZORPAY_KEY_ID)


@app.post("/billing/verify")
def billing_verify(request: Request, razorpay_order_id: str = Form(""), razorpay_payment_id: str = Form(""),
                   razorpay_signature: str = Form("")):
    """Razorpay's window reports a payment; it counts only if Razorpay's signature checks out."""
    user = need_user(request)
    p = store.payment(order_id=razorpay_order_id)
    if not p or p["uid"] != user["id"] or not billing.signature_ok(razorpay_order_id, razorpay_payment_id, razorpay_signature):
        log.warning("Payment check failed for account #%s (order %s)", user["id"], razorpay_order_id[:40])
        return RedirectResponse("/account?error=" + quote("We couldn't confirm that payment here. If money left your account, "
                                                          "Pro starts as soon as Razorpay confirms it; if not within a day, write to us.")
                                + "#plan", status_code=303)
    store.mark_paid(razorpay_order_id, razorpay_payment_id)
    until = store.get(user["id"])["pro_until"][:10]
    return RedirectResponse("/account?msg=" + quote(f"Thank you! Pro is on until {until}.") + "#plan", status_code=303)


@app.post("/billing/webhook")
async def billing_webhook(request: Request):
    """Razorpay's server tells us about payments and refunds directly (set this URL in the Razorpay dashboard)."""
    body = await request.body()
    if not billing.webhook_ok(body, request.headers.get("x-razorpay-signature", "")):
        raise HTTPException(400, "Bad signature")
    result = billing.handle_webhook(json.loads(body or b"{}"))
    return {"ok": True, "result": result}


@app.post("/billing/refund/{payment_id}")
def billing_refund(request: Request, payment_id: str):
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)
    p = store.payment(payment_id=payment_id)
    if not p or p["uid"] != user["id"]:
        raise HTTPException(404)
    try:
        billing.refund(p)
    except (ValueError, httpx.HTTPError) as e:
        return RedirectResponse("/account?error=" + quote(f"Refund not made: {e}") + "#plan", status_code=303)
    log.info("Refund for account #%s (payment %s)", user["id"], payment_id)
    return RedirectResponse("/account?msg=" + quote(f"Refund of {billing.rupees(p['amount'])} started. It reaches your "
                                                    "account in 5 to 7 working days.") + "#plan", status_code=303)


@app.post("/account/signout-all")
def account_signout_all(request: Request):
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)
    store.end_sessions(user["id"])
    return RedirectResponse("/login?msg=" + quote("Signed out on every device."), status_code=303)


@app.get("/account/export")
def account_export(request: Request):
    """Everything stored for this person, as one zip file: database, profile, settings, CVs and letters."""
    user = need_user(request)
    folder = home(user["id"])
    tmp = Path(tempfile.mkstemp(suffix=".zip")[1])
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("account.txt", f"Email: {user['email']}\nName: {user['name']}\nCreated: {user['created']}\n"
                                  f"Agreed to the privacy notice: {user['consent']}\n")
        if folder.exists():
            for f in sorted(folder.rglob("*")):
                if f.is_file() and f.suffix not in (".sock",) and "secrets" not in f.name:
                    z.write(f, f.relative_to(folder))
    name = f"{APP_NAME.lower()}-data-{time.strftime('%Y%m%d')}.zip"
    return FileResponse(tmp, filename=name, media_type="application/zip", background=BackgroundTask(tmp.unlink))


IMPORT_LIMIT = 50 * 1024 * 1024  # a laptop backup is a few MB


@app.post("/account/import")
def account_import(request: Request, file: UploadFile = File(...), password: str = Form("")):
    """A laptop backup (./backup.sh) becomes this account's data. What the account had is kept aside on the server."""
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)

    def back(key: str, text: str) -> RedirectResponse:
        return RedirectResponse(f"/account?{key}=" + quote(text) + "#import", status_code=303)
    if not store.check_login(user["email"], password):
        auth.record_failure(client_ip(request))
        return back("error", "Enter your password to bring in your laptop data.")
    if (file.size or 0) > IMPORT_LIMIT:
        return back("error", "That file is too big for a laptop backup.")
    workspaces.stop(user["id"])  # it reopens the new database on the next page
    try:
        n = jobs.import_laptop(user["id"], file.file)
    except (ValueError, OSError, EOFError, tarfile.TarError):
        return back("error", "That isn't a backup from ./backup.sh. Make one on the laptop and upload the "
                             "elakku-backup-….tar.gz file it prints.")
    return back("msg", f"Brought in {n} file(s) from your laptop: your profile, jobs and CVs are here now.")


PROFILE_LIMIT = 1024 * 1024  # a profile is a few KB


@app.post("/account/import-profile")
def account_import_profile(request: Request, file: UploadFile = File(...), password: str = Form("")):
    """Only the laptop's profile replaces this account's profile; jobs, CVs and settings stay as they are."""
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)

    def back(key: str, text: str) -> RedirectResponse:
        return RedirectResponse(f"/account?{key}=" + quote(text) + "#import", status_code=303)
    if not store.check_login(user["email"], password):
        auth.record_failure(client_ip(request))
        return back("error", "Enter your password to bring in your profile.")
    data = file.file.read(PROFILE_LIMIT + 1)
    if len(data) > PROFILE_LIMIT:
        return back("error", "That file is too big for a profile.")
    try:
        profile = jobs.import_profile(user["id"], data)
    except ValueError as e:
        return back("error", str(e))
    workspaces.stop(user["id"])  # it reads the new profile on the next page
    return back("msg", f"Your profile is updated from the laptop ({profile.get('current_designation') or profile['name']}). "
                       "Your jobs and CVs stay as they were; new CVs use the new profile.")


@app.post("/account/delete")
def account_delete(request: Request, password: str = Form(""), confirm: str = Form("")):
    user = need_user(request)
    if not same_site(request):
        raise HTTPException(403)
    if confirm.strip().lower() != "delete" or not store.check_login(user["email"], password):
        auth.record_failure(client_ip(request))
        return RedirectResponse("/account?error=" + quote("Type DELETE and your password to delete your account.") + "#delete",
                                status_code=303)
    workspaces.erase(user["id"])
    store.delete_user(user["id"])
    log.info("Account #%s deleted by its owner", user["id"])
    r = RedirectResponse("/login?msg=" + quote("Your account and all its data are deleted. Backups that still hold it "
                                               "are removed automatically within 7 days."), status_code=303)
    r.delete_cookie(COOKIE)
    return r


# --- admin -----------------------------------------------------------------------------------------------

@app.get("/admin", response_class=HTMLResponse)
def admin(request: Request, code: str = ""):
    user = current_user(request)
    if not user or not user["admin"]:
        raise HTTPException(404)
    return render(request, "admin.html", users=store.users(), invites=store.invites(), code=code, seen_ip=client_ip(request),
                  running={u for u in workspaces.procs if workspaces.running(u)}, payments=store.payments(),
                  requests=store.requests_for(), request_kinds=REQUEST_KINDS, is_pro=store.is_pro, budget=budget.usage(),
                  relay=relay.status())


def need_admin(request: Request):
    user = current_user(request)
    if not user or not user["admin"] or not same_site(request):
        raise HTTPException(404)
    return user


@app.post("/admin/grant")
def admin_grant(request: Request, email: str = Form(...), days: int = Form(30)):
    need_admin(request)
    u = store.by_email(email)
    if not u or not 1 <= days <= 366:
        return RedirectResponse("/admin?code=", status_code=303)
    store.grant_pro(u["id"], days)
    log.info("Admin gave account #%s %s days of Pro", u["id"], days)
    return RedirectResponse("/admin#people", status_code=303)


@app.post("/admin/request/{rid}")
def admin_request(request: Request, rid: int, reply: str = Form("")):
    need_admin(request)
    store.resolve_request(rid, reply.strip())
    return RedirectResponse("/admin#requests", status_code=303)


@app.post("/admin/notice")
def admin_notice(request: Request, text: str = Form("")):
    """A message shown to everyone on every page (e.g. a change of terms, or a security incident notice)."""
    need_admin(request)
    store.add_notice(text)
    return RedirectResponse("/admin#notice", status_code=303)


@app.post("/admin/invite")
def admin_invite(request: Request, note: str = Form("")):
    user = current_user(request)
    if not user or not user["admin"] or not same_site(request):
        raise HTTPException(404)
    return RedirectResponse(f"/admin?code={store.create_invite(note.strip()[:100])}", status_code=303)


# --- the daily search, started from outside on hosts that sleep (Render: .github/workflows/daily.yml) ------

SEARCH = {"running": False, "started": "", "finished": ""}
_search_lock = threading.Lock()


# Render puts a free server to sleep after 15 minutes without a visitor, even in the middle of a search. GitHub's run
# kept it awake by asking for the status every minute; a search the server starts itself (decision 122) visits its own
# public address instead, every few minutes until the search ends. Only on Render (it sets RENDER_EXTERNAL_URL): the
# laptop copy's public address is the website's, which it must never wake.
KEEP_AWAKE_URL = os.environ.get("RENDER_EXTERNAL_URL", "").rstrip("/")
KEEP_AWAKE_EVERY = 5 * 60


def _keep_awake(stop: threading.Event, url: str = "", every: float = KEEP_AWAKE_EVERY, get=None) -> int:
    """Visit `url`/healthz every `every` seconds until `stop` is set. Returns how many visits it made."""
    url = url or KEEP_AWAKE_URL
    visits = 0
    while url and not stop.wait(every):
        try:
            (get or httpx.get)(url + "/healthz", timeout=30)
            visits += 1
        except Exception as e:  # offline for a moment: the next visit may work
            log.info("Keep-awake visit failed: %s", e)
    return visits


def _search_everyone() -> None:
    stop = threading.Event()
    if KEEP_AWAKE_URL:
        threading.Thread(target=_keep_awake, args=(stop,), name="keep-awake", daemon=True).start()
    try:
        jobs.search_all()
    except Exception:
        log.exception("Daily search failed")
    finally:
        stop.set()
        SEARCH.update(running=False, finished=time.strftime("%Y-%m-%d %H:%M:%S"))


def _cron_allowed(request: Request) -> None:
    """The daily-search workflow: a GitHub-signed token from this server's own repository (github_oidc.py), or the
    shared ELAKKU_CRON_SECRET for setups that use one."""
    given = request.headers.get("authorization", "").removeprefix("Bearer ")
    if CRON_SECRET and hmac.compare_digest(given, CRON_SECRET):
        return
    if given.count(".") == 2 and github_oidc.claims(given):
        return
    raise HTTPException(403)


def start_search() -> bool:
    """Everyone's daily search in the background, unless one is running. Each account searches at most once a day
    (`discover --if-due`), so asking again is harmless. True when it started."""
    with _search_lock:
        if SEARCH["running"]:
            return False
        SEARCH.update(running=True, started=time.strftime("%Y-%m-%d %H:%M:%S"), finished="")
        threading.Thread(target=_search_everyone, name="daily-search", daemon=True).start()
        return True


SEARCH_HERE_FILE = HOSTED_ROOT.parent / "search-here-until.txt"  # the laptop copy: ~/elakku-online-here/


def search_here_until():
    """The last day this copy starts the daily search by itself, or None (then something outside starts it: GitHub's
    daily run). ELAKKU_SEARCH_HERE_UNTIL or search-here-until.txt next to the data, holding a date like 2027-01-01.
    For the laptop copy while GitHub can't run the search (the owner's choice, 26 Dec 2026, decision 104)."""
    from datetime import date
    text = (os.environ.get("ELAKKU_SEARCH_HERE_UNTIL") or
            (SEARCH_HERE_FILE.read_text().strip() if SEARCH_HERE_FILE.exists() else "")).strip()
    try:
        return date.fromisoformat(text[:10]) if text else None
    except ValueError:
        log.warning("Ignoring the search-here date %r: write a date like 2027-01-01", text[:40])
        return None


# The website (the main server) starts the daily search itself whenever it's awake, each account at most once a day
# (decision 122): from 1 Jan 2027 GitHub's daily run, which used to wake it and start the search, can't run (the private
# repository's free minutes are used up). ELAKKU_SERVER_SEARCHES=0 leaves it to GitHub's run alone.
SERVER_SEARCHES = os.environ.get("ELAKKU_SERVER_SEARCHES", "1").strip().lower() not in ("0", "no", "off", "false")


def searches_here(today=None) -> bool:
    """Whether this copy starts the daily search now. It must hold the data (not paused for GitHub's run, and nobody
    else took over, e.g. the website is back). Then: the website always does; another copy (the laptop's) until its
    search-here date."""
    from datetime import date
    if sync.paused() or sync.blocked():
        return False
    if sync.HOLDER == sync.MAIN and SERVER_SEARCHES:
        return True
    until = search_here_until()
    return bool(until and (today or date.today()) <= until)


SEARCH_POLL = 5  # seconds between looks at whether this hour's search round has ended


async def hourly_round() -> None:
    """One hour's chores. The daily search first, where this copy starts it itself (each account at most once a day:
    a few seconds when none is due). Then, once that round has ended, the replies check: employers' answers, follow-ups
    and reminders within the hour. It used to be skipped whenever the round was still running, which was every hour
    once a copy searched by itself (26-29 Dec on the laptop copy; decision 122). A search someone else started (GitHub's
    run) still means no replies check this hour: that search reads the mail itself."""
    import asyncio
    if searches_here() and start_search():
        log.info("Daily search started here (%s)", search_here_why())
        while SEARCH["running"]:
            await asyncio.sleep(SEARCH_POLL)
    if not SEARCH["running"] and acts_here():
        try:
            await asyncio.to_thread(jobs.replies_all)
        except Exception:
            log.exception("Hourly replies check failed")
    if not SEARCH["running"] and sync.enabled():  # once a week: the training export (app/hosted/training.py)
        from . import training
        if training.due() and not sync.blocked():
            try:
                await asyncio.to_thread(training.export_all)
            except Exception:
                log.exception("Training export failed")


def search_here_why() -> str:
    """For the log: why this copy starts the daily search itself."""
    if sync.HOLDER == sync.MAIN and SERVER_SEARCHES:
        return "the website searches by itself whenever it's awake"
    return f"this copy searches by itself until {search_here_until()}"


@app.post("/cron/daily")
def cron_daily(request: Request):
    """Start everyone's daily search in the background (each account at most once a day, as on the laptop)."""
    _cron_allowed(request)
    start_search()
    return SEARCH


@app.get("/cron/daily")
def cron_status(request: Request):
    """Whether the search is still running. Asking every minute also keeps a sleeping host awake until it ends."""
    _cron_allowed(request)
    return SEARCH


# --- forwarded email -------------------------------------------------------------------------------------

@app.post("/telegram/hook")
async def telegram_hook(request: Request):
    """Telegram's webhook: each message or tap arrives here, and wakes the server if it was asleep."""
    import asyncio
    if not BOT["token"] or not hmac.compare_digest(request.headers.get("x-telegram-bot-api-secret-token", ""), hook_secret()):
        raise HTTPException(403)
    update = await request.json()

    async def handle():
        try:
            await telegram_reply(update)
        except Exception as e:  # one bad message must not stop the bot
            log.warning("Telegram message failed: %s", e)
    asyncio.create_task(handle())  # answer Telegram at once; the reply follows
    return {"ok": True}


@app.post("/inbound/{token}")
async def inbound(token: str, request: Request):
    """An email forwarded to u-<token>@INBOUND_DOMAIN, passed on by the email worker (deploy/email-worker.js)."""
    given = request.headers.get("x-inbound-secret", "")
    if not INBOUND_SECRET or not hmac.compare_digest(given, INBOUND_SECRET):
        raise HTTPException(403)
    user = store.by_inbox(token.removeprefix("u-"))
    if not user:
        raise HTTPException(404)
    raw = await request.body()
    client = await workspaces.client(user["id"])
    r = await client.post("/email/inbound", content=raw, headers={"content-type": "message/rfc822"})
    return Response(r.content, status_code=r.status_code, media_type="application/json")


# --- everything else: the person's own workspace ---------------------------------------------------------

def ai_limit_reached(ai) -> Response:
    kind, m = ai
    msg = ("You've used this month's AI requests. Everything else keeps working; "
           + ("get a Pro pass on your account page for more." if billing.enabled() else "they start again next month."))
    if kind == "json":
        return Response(json.dumps({"ok": False, "message": msg, "changes": []}), media_type="application/json")
    return RedirectResponse(f"/jobs/{m.group(1)}/prep?error={quote(msg)}#ai", status_code=303)


def ai_succeeded(kind: str, r: httpx.Response) -> bool:
    """Count an AI request only when the AI actually answered."""
    if kind == "json":
        try:
            return bool(r.json().get("ok"))
        except ValueError:
            return False
    return r.status_code in (302, 303) and "msg=" in r.headers.get("location", "")


@app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"])
async def to_workspace(path: str, request: Request):
    user = current_user(request)
    if not user:
        if request.method in ("GET", "HEAD"):
            return to_login(request)
        return Response("Sign in first.", status_code=401)
    if request.method not in ("GET", "HEAD") and not request.url.path.startswith("/api/") and not same_site(request):
        return Response("Refused: this change was sent by another website.", status_code=403)
    if user["consent_version"] != PRIVACY_VERSION:  # the privacy notice changed since they agreed
        if request.url.path.startswith("/api/"):
            return Response("Accept the updated privacy notice in your account first.", status_code=403)
        nxt = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse("/consent?next=" + quote(auth.safe_next(nxt if request.method == "GET" else "/")), status_code=303)
    ai = billing.ai_route("/" + path) if request.method == "POST" else None
    left = billing.ai_left(user)
    if ai and left == 0:
        return ai_limit_reached(ai)
    headers = {k: v for k, v in request.headers.items() if k.lower() not in DROP_REQUEST
               and (not k.lower().startswith(("x-elakku-", "x-jobpilot-")) or k.lower() in EXTENSION_HEADERS)}
    headers.update({"x-elakku-user": user["email"], "x-elakku-inbox": store.inbox_address(user)})
    if left is not None:
        headers["x-elakku-ai-left"] = str(left)
    try:
        client = await workspaces.client(user["id"])
        r = await client.request(request.method, "/" + path, params=request.query_params, content=await request.body(),
                                 headers=headers)
    except (RuntimeError, httpx.TransportError) as e:
        log.warning("Workspace %s unavailable: %s", user["id"], e)
        return render(request, "message.html", 503, title="Starting up",
                      text="Your workspace is starting or restarting. Wait a few seconds and reload the page.")
    if ai and ai_succeeded(ai[0], r):
        store.count_ai(user["id"])
    body = r.content
    note = taken_over_notice() or store.notice()
    if note and r.headers.get("content-type", "").startswith("text/html") and MAIN_TAG in body:
        banner = f'<div class="site-notice" role="status">{html.escape(note)}</div>'.encode()
        body = body.replace(MAIN_TAG, banner + MAIN_TAG, 1)  # the notice on every page of the app too
    out = Response(body, status_code=r.status_code)
    for k, v in r.headers.multi_items():
        if k.lower() not in DROP_RESPONSE and k.lower() != "set-cookie":
            out.headers.append(k, v)
    if request.url.path == "/api/worker/next":
        out.headers["x-elakku-next"] = str(worker_wait())
    return out
