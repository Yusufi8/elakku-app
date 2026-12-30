"""Elakku on your laptop filling forms for the online Elakku. The free online server has no room for a browser, so
while the laptop is on, it asks the online Elakku for work once a minute (over HTTPS, outgoing only), fills the
form in its background browser (app/autoapply.py), and sends back the picture and the questions; after you approve
on your phone, it submits the form the same way. It also sends the application emails you approve online, with
this laptop's Gmail connection (Render's free plan blocks email). A free, common pattern: the server queues, a helper you own does
the work (like GitHub's self-hosted runners).

Connect it once under Connections → Online Elakku → Connect: the online Elakku opens, you press Connect there, and
this laptop collects its own key (kept in the system keyring), with nothing to copy. It then hands over its Telegram
bot, so Telegram keeps working from the online Elakku when the laptop is off (app/telegram.py: hand_over).
"""
import base64
import json
import threading
import time

import httpx

from .config import DATA_DIR, HOSTED, log
from .connectors.secrets import delete_secret, get_secret, set_secret

SETTINGS = DATA_DIR / "online_worker.json"
SECRET = "online_extension_key"
PAIR_SECRET = "online_pair_secret"
PAIR_HOURS = 24  # as long as the online Elakku keeps a connection request (app/hosted/store.py)
EVERY = 60  # seconds between asks; a sleeping Render server takes about a minute to wake on the first one
# How long an ask waits for the website (decision 130): a sleeping Render server first starts (up to a minute), then
# brings its data back (about 50 s on 30 Dec), then answers. 120 s timed out, and the next ask came 30 minutes later.
WAKE_WAIT = 300


def load() -> dict:
    try:
        return json.loads(SETTINGS.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def helper_only() -> bool:
    """This laptop is connected to the online Elakku, so it only helps it (fills forms): the job list, the daily search
    and the Telegram alerts are online, one list for phone and laptop alike."""
    s = load()
    return not HOSTED and bool(s.get("on") and s.get("url"))


def save(**changes) -> dict:
    data = {**load(), **changes}
    SETTINGS.write_text(json.dumps(data))
    return data


def address_ok(url: str) -> bool:
    """https, or plain http to this computer itself (the online Elakku's copy on this laptop, 127.0.0.1:8090, and the
    smoke test's): the key never crosses a network unlocked (decision 132)."""
    from urllib.parse import urlsplit
    if url.startswith("https://"):
        return True
    parts = urlsplit(url)
    return parts.scheme == "http" and parts.hostname in ("127.0.0.1", "localhost", "::1")


def connect(url: str, key: str) -> dict:
    """Check the address and key with the online Elakku, then keep them."""
    url = url.strip().rstrip("/")
    if not address_ok(url):
        raise ValueError("Use the online address starting with https://, e.g. https://your-elakku.onrender.com")
    r = httpx.get(url + "/api/ping", headers=_headers(key.strip()), timeout=WAKE_WAIT)
    if r.status_code != 200:
        raise ValueError(f"The online Elakku didn't accept that key ({r.status_code}). Copy it again from Account.")
    set_secret(SECRET, key.strip())
    SETTINGS.write_text(json.dumps({"url": url, "on": True}))
    return load()


def pair_start(url: str) -> str:
    """Ask the online Elakku for a connection request; returns its page, where you press Connect."""
    url = url.strip().rstrip("/")
    if not address_ok(url):
        raise ValueError("Use the online address starting with https://, e.g. https://your-elakku.onrender.com")
    r = httpx.post(url + "/pair/start", timeout=WAKE_WAIT)  # a sleeping Render server takes a minute or two to wake
    if r.status_code != 200:
        raise ValueError(f"The online Elakku at {url} didn't answer ({r.status_code}). Check the address.")
    d = r.json()
    set_secret(PAIR_SECRET, d["secret"])
    save(pair={"url": url, "code": d["code"], "at": time.time()})
    watch()
    return f"{url}/pair?code={d['code']}"


def pair_claim() -> str:
    """Once you pressed Connect online: keep this laptop's key, start filling forms, hand over the Telegram bot.
    Returns what happened, "waiting" until you press Connect, or "" when no request is waiting."""
    p, secret = load().get("pair") or {}, get_secret(PAIR_SECRET)
    if not p or not secret:
        return ""
    if time.time() - p.get("at", 0) > PAIR_HOURS * 3600:
        _end_pair()
        return ""
    r = httpx.post(p["url"] + "/pair/claim", json={"code": p["code"], "secret": secret}, timeout=WAKE_WAIT)
    if r.status_code == 404:
        _end_pair()
        return ""
    r.raise_for_status()
    key = r.json().get("key")
    if not key:
        return "waiting"
    connect(p["url"], key)
    delete_secret(PAIR_SECRET)
    start()
    from . import telegram
    try:
        bot = telegram.hand_over(p["url"], key)
        tg = f" Telegram (@{bot}) is now answered by the online Elakku, so it works when this laptop is off." if bot else ""
    except (ValueError, httpx.HTTPError) as e:
        tg = f" Telegram stays on this laptop: {e}"
    return "Connected to the online Elakku." + tg


def _end_pair() -> None:
    delete_secret(PAIR_SECRET)
    data = load()
    data.pop("pair", None)
    SETTINGS.write_text(json.dumps(data))



def plain_error(e: Exception) -> str:
    """What went wrong talking to the online Elakku, in plain words (not httpx's text with a link to Mozilla's docs)."""
    if isinstance(e, httpx.HTTPStatusError):
        code = e.response.status_code
        if code == 503:
            return ("the online Elakku isn't answering now (503: asleep, paused for a moment, or suspended: a free "
                    "Render server is suspended when its monthly allowance runs out, until the 1st)")
        if code in (502, 504):
            return f"the online Elakku is starting or busy ({code}): try again in a minute"
        if code in (401, 403):
            return f"the online Elakku refused this laptop's key ({code}): connect again under Connections → Online"
        if code == 404:
            return "that address doesn't answer like an Elakku (404): check the address under Connections → Online"
        return f"the online Elakku answered {code}"
    if isinstance(e, httpx.TimeoutException):
        return "the online Elakku took too long to answer: try again in a minute"
    if isinstance(e, httpx.ConnectError):
        return "couldn't reach the online Elakku (no internet here, or the address is wrong)"
    return str(e).split("\nFor more information")[0]

_watching = False


def watch() -> None:
    """While a connection request waits, check once a minute whether you pressed Connect (so you can do it from
    the phone, and the laptop finishes on its own)."""
    global _watching
    if _watching or HOSTED or not load().get("pair"):
        return
    _watching = True

    def loop():
        global _watching
        try:
            while load().get("pair"):
                time.sleep(EVERY)
                try:
                    done = pair_claim()
                except (httpx.HTTPError, ValueError, KeyError) as e:
                    log.warning("Online Elakku: %s", plain_error(e))
                    continue
                if done and done != "waiting":
                    log.info("Online Elakku: %s", done)
                    break
        finally:
            _watching = False

    threading.Thread(target=loop, name="online-pair", daemon=True).start()


def disconnect() -> None:
    delete_secret(SECRET)
    SETTINGS.unlink(missing_ok=True)


def _headers(key: str) -> dict:
    return {"Authorization": f"Bearer {key}", "X-Elakku-Extension": "1"}


_wait = [EVERY]
_errors = [0]  # failed asks in a row


def _next_wait(said: str | None) -> int:
    """How long the online Elakku asked this laptop to wait before asking again: a minute while you're using it,
    half an hour when nobody is, so a free server can sleep (app/hosted/gateway.py worker_wait)."""
    try:
        return min(max(int(said), 30), 3600)
    except (TypeError, ValueError):
        return EVERY


def _wait_after(e: Exception, wait: int) -> int:
    """The wait after a failed ask: a minute after a first one that timed out (that ask woke the sleeping website, so
    it's awake now), else asking less and less often (decision 130)."""
    _errors[0] += 1
    if _errors[0] == 1 and isinstance(e, httpx.TimeoutException):
        return EVERY
    return _after_error(wait)


def _after_error(wait: int) -> int:
    """The online version didn't answer (asleep for good, suspended, down): ask half as often each time, up to every
    half hour, so a laptop left on doesn't knock all month. The next good answer sets the wait again."""
    return min(max(wait * 2, EVERY), 1800)


def _here() -> str:
    """The online Elakku opened on this laptop (./online-here.sh), if it's running: while the server is down it is
    the one with the data, so forms are filled for it. Same account and key: it's a copy of the server's data."""
    import os
    url = f"http://127.0.0.1:{os.environ.get('ELAKKU_HERE_PORT', '8090')}"
    try:
        r = httpx.get(url + "/healthz", timeout=2)
        return url if r.status_code == 200 and r.json().get("holder") == "laptop" else ""
    except (httpx.HTTPError, ValueError):
        return ""


def work_once(url: str, key: str) -> bool:
    """Ask for one task and do it. Returns whether there was one."""
    from . import autoapply
    h = _headers(key)
    r = httpx.get(url + "/api/worker/next", headers=h, timeout=WAKE_WAIT)
    r.raise_for_status()
    _errors[0] = 0
    _wait[0] = _next_wait(r.headers.get("x-elakku-next"))
    d = r.json()
    task = d.get("task")
    if not task:
        return False
    if task["kind"] == "email":  # an application email to send from this laptop's Gmail (app/mailer.py)
        from . import mailer
        log.info("Online Elakku: sending an email for job %s", task["job_id"])
        out = mailer.laptop_send(d.get("email") or {})
        httpx.post(url + "/api/worker/done", headers=h, timeout=WAKE_WAIT, json={**out, "task_id": task["id"]})
        return True
    if task["kind"] == "analyse":  # a second read with this laptop's AI (app/analysis.py)
        from types import SimpleNamespace
        from . import analysis
        log.info("Online Elakku: reading job %s with this laptop's AI", task["job_id"])
        try:
            out = {"analysis": analysis.read(SimpleNamespace(**d["job"]), {})}
        except RuntimeError as e:
            out = {"error": str(e)}
        httpx.post(url + "/api/worker/done", headers=h, timeout=WAKE_WAIT, json={**out, "task_id": task["id"]})
        return True
    job_url = task["url"]

    def match(asks):
        m = httpx.post(url + "/api/answers/match", headers=h, timeout=60,
                       json={"questions": asks, "job_id": task["job_id"], "url": job_url})
        return m.json().get("answers", {}) if m.status_code == 200 else {}

    cv = (d["cv"]["name"], base64.b64decode(d["cv"]["data"])) if d.get("cv") else None
    send = task["kind"] == "submit"
    log.info("Online Elakku: %s the form for job %s (%s)", "submitting" if send else "filling", task["job_id"], job_url)
    try:
        result = autoapply.run(job_url, d.get("fill") or {}, task.get("answers") or {}, task.get("title") or "", match, cv, send=send)
    except Exception as e:  # the page didn't open or timed out
        log.warning("Online Elakku: the form for job %s failed: %s", task["job_id"], e)
        result = {"url": job_url, "filled": [], "ask": [], "picture": b"", "submitted": False,
                  "blockers": [f"Elakku couldn't open the form ({type(e).__name__}). Try again, or send it by email."],
                  "reasons": [f"the form didn't open ({type(e).__name__})"]}
    picture = result.pop("picture", b"") or b""
    httpx.post(url + "/api/worker/done", headers=h, timeout=WAKE_WAIT,
               json={**result, "task_id": task["id"], "picture": base64.b64encode(picture).decode()})
    return True


_started = False


def start() -> None:
    """The laptop's loop (one per process), when the background browser is installed or Gmail is connected (it then
    sends the online Elakku's emails too: Render's free plan can't)."""
    global _started
    from . import autoapply, mailer
    if _started or HOSTED or not (autoapply.available() or mailer._gmail_login()):
        return
    _started = True

    def loop():
        while True:
            s, key, here = load(), get_secret(SECRET), ""
            if s.get("on") and s.get("url") and key:
                here = _here()
                try:
                    while work_once(here or s["url"], key):
                        pass  # several waiting: one after another
                except (httpx.HTTPError, ValueError, KeyError) as e:
                    log.warning("Online Elakku: %s", plain_error(e))
                    _wait[0] = _wait_after(e, _wait[0])
            waited = 0
            while waited < _wait[0]:  # a minute at a time, so a copy opened on this laptop meanwhile is served soon
                time.sleep(min(EVERY, _wait[0] - waited))
                waited += EVERY
                if not here and s.get("on") and _here():
                    break

    threading.Thread(target=loop, name="online-worker", daemon=True).start()
