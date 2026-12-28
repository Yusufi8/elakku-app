"""Elakku in Telegram, with buttons: the whole flow from your phone, free.

    a job card ─► [Make CV] ─► the CV as a PDF ─► [Approve] ─► how it's applied:
      their form:  Elakku fills it and sends you a picture; you answer what only you can (reply to its question),
                   then [Submit] (app/autoapply.py, on the laptop)
      email:       the short note and the address ─► [Send] (from your Gmail)
      job site:    the link and the CV ─► you apply there ─► [I applied]

Every button carries a short code ("ok:182": approve job 182's CV). Answers you type go in as replies to Elakku's
question, which says which job and question it is. Only your linked chat is answered (app/telegram.py on the
laptop, app/hosted/gateway.py online). /swipe shows the next card, /review the next CV waiting for your OK.
"""
import contextvars
import json
import os
import re
import threading

import httpx

from .config import DATA_DIR, HOSTED, LINK_URL, log

# Which chat a reply goes to: the one you wrote from ("telegram" or "whatsapp"). Alerts nobody asked for (None) go to
# both: Telegram, and WhatsApp when it's linked (app/whatsapp.py).
VIA: contextvars.ContextVar = contextvars.ContextVar("via", default=None)
STATE = DATA_DIR / "telegram_state.json"  # answers typed in Telegram before Submit, and email addresses given there
ASKED = re.compile(r"Job (\d+) · (question (\d+)|email address)")
LOCAL = re.compile(r"https?://(127\.|localhost|0\.0\.0\.0|\[::1\])")


# --- sending ----------------------------------------------------------------------------------------------------

def chat_id() -> str:
    from . import telegram
    return os.environ.get("ELAKKU_TELEGRAM_CHAT", "") if HOSTED else str(telegram.load().get("chat_id") or "")


def _markup(m: dict) -> dict | None:
    if m.get("ask"):
        return {"force_reply": True, "input_field_placeholder": m["ask"][:64]}
    rows = [[{"text": label, **({"web_app": {"url": code[7:]}} if code.startswith("webapp:")  # opens inside Telegram
                                else {"url": code} if code.startswith("http") else {"callback_data": code})}
             for label, code in row if code and not LOCAL.match(code)] for row in m.get("buttons") or []]
    rows = [r for r in rows if r]  # Telegram refuses empty rows and links to this computer (127.0.0.1)
    return {"inline_keyboard": rows} if rows else None


def send(messages: list[dict], chat: str = "") -> None:
    """Each message: {"text"} with optional "html" (the text uses <b>), "buttons" [[(label, code or url)]], "ask"
    (a question: the keyboard opens for the answer), "photo" or "document" ({"name", "data": bytes})."""
    from . import discord_bot, telegram, whatsapp
    via = VIA.get()
    if via == "discord":  # an answer in Discord goes back to Discord only
        discord_bot.send(messages)
        return
    if via != "telegram" and not chat:
        whatsapp.send(messages)
        if via is None and not HOSTED:  # an alert: Discord too, when it's linked
            try:
                discord_bot.send(messages)
            except Exception as e:  # an extra channel never stops the others
                log.info("Discord: %s", e)
    if via == "whatsapp":
        return
    chat, tok = chat or chat_id(), telegram.token()
    if not chat or not tok:
        return
    for m in messages:
        markup = _markup(m)
        try:
            if m.get("photo") or m.get("document"):
                kind = "photo" if m.get("photo") else "document"
                f = m[kind]
                fields = {"chat_id": chat, "caption": m.get("text", "")[:1024]}
                if m.get("html"):
                    fields["parse_mode"] = "HTML"
                if markup:
                    fields["reply_markup"] = json.dumps(markup)
                r = httpx.post(telegram.API.format(token=tok, method="sendPhoto" if kind == "photo" else "sendDocument"),
                               data=fields, files={kind: (f["name"], f["data"])}, timeout=60)
                if not r.json().get("ok"):
                    raise ValueError(r.json().get("description"))
            else:
                params = {"chat_id": chat, "text": m["text"][:4000], "disable_web_page_preview": True}
                if m.get("html"):
                    params["parse_mode"] = "HTML"
                if markup:
                    params["reply_markup"] = markup
                telegram.call("sendMessage", tok, **params)
        except (httpx.HTTPError, ValueError) as e:
            log.warning("Telegram message failed: %s", e)


def push(messages: list[dict]) -> None:
    """Send to your chat without waiting (from a background job)."""
    ctx = contextvars.copy_context()  # a reply that comes later still goes to the chat you wrote from
    threading.Thread(target=ctx.run, args=(send, messages), daemon=True).start()


# --- what's kept between taps -------------------------------------------------------------------------------------

def _state() -> dict:
    try:
        return json.loads(STATE.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def _keep(job_id: int, key: str, value) -> None:
    s = _state()
    s.setdefault(str(job_id), {})[key] = value
    STATE.write_text(json.dumps(s, ensure_ascii=False))


def _kept(job_id: int, key: str, default=None):
    return _state().get(str(job_id), {}).get(key, default)


# --- the messages: each says which step it is and what to tap ------------------------------------------------------

APPLIED = ("Applied", "Recruiter Contacted", "Interview Scheduled", "Interview Completed", "Offer")
NEXT = [("▶️ Next job", "nx")]


def _link(path: str) -> str:
    return LINK_URL + path


def _short(items: list[str], n: int = 4) -> str:
    from .base_cvs import DISPLAY  # the names as a CV writes them: CRM, HR, PostgreSQL
    return ", ".join(DISPLAY.get(s.lower()) or (s.upper() if len(s) <= 3 else s[:1].upper() + s[1:]) for s in items[:n])


def card(job) -> dict:
    """Step 1: the job, and whether you want it."""
    from .swipe import _why
    w = _why(job)
    v = job.cv_versions[0] if job.cv_versions else None
    head = (f"🆕 New job · {job.score or '?'}/100 match" if not v else
            f"📄 CV ready · {job.score or '?'}/100 match" if v.status == "Awaiting Review" else f"✅ Approved · {job.score or '?'}/100")
    lines = [head, "", f"<b>{_esc(job.title)}</b>", _esc(job.company) + (f" · {_esc(job.location.split(',')[0])}" if job.location else ""), ""]
    if w.get("asked"):
        lines.append(f"🎯 You have {w['covered']} of the {w['asked']} skills they ask for")
    if w["have"]:
        lines.append("✔️ You have: " + _esc(_short(w["have"])))
    for f in flags(job):
        lines.append("🚩 " + _esc(f))
    if w["missing"]:
        lines.append("➕ They also ask for: " + _esc(_short(w["missing"], 3)))
    for b in w["blockers"]:
        lines.append("⚠️ " + _esc(b))
    try:
        from .network import hint
        known = hint(job, _profile())
    except Exception:  # extra: the card works without it
        known = ""
    if known:
        lines.append("🤝 " + _esc(known))
    if not v:
        lines += ["", "👉 <b>Step 1 of 3:</b> want to apply? Tap <b>Yes</b> and I'll make your CV for it."]
        first = [("✅ Yes, make my CV", f"cv:{job.id}")]
    elif v.status == "Awaiting Review":
        lines += ["", "👉 <b>Step 2 of 3:</b> your CV is ready. Tap <b>See my CV</b>."]
        first = [("📄 See my CV", f"sv:{job.id}")]
    else:
        lines += ["", "👉 <b>Step 3 of 3:</b> tap <b>Apply</b> and I'll get it ready to send."]
        first = [("🚀 Apply", f"go:{job.id}")]
    url = job.apply_url or job.job_url
    return {"text": "\n".join(lines), "html": True,
            "buttons": [first, [("⏰ Tomorrow", f"lt:{job.id}"), ("❌ Not for me", f"no:{job.id}")],
                        [("🔗 Read the job", url)] if url.startswith("http") else []]}


def flags(job) -> list[str]:
    """Warnings worth a glance before saying yes: a post put up again and again, a closed or very old one."""
    from datetime import date
    out = []
    reposts = getattr(job, "repost_count", 0) or 0
    if reposts >= 2:
        out.append(f"reposted {reposts}× (hard to fill, or not really open)")
    if (getattr(job, "verify_state", "") or "") in ("expired", "closed"):
        out.append("may be closed")
    posted = getattr(job, "posted_date", None)
    age = (date.today() - posted).days if isinstance(posted, date) else 0
    if age > 30:
        out.append(f"posted {age} days ago")
    return out


def deck_cards(db, size: int = 10) -> list[dict]:
    """Today's swipe deck for the Mini App (app/relay.py): job facts only, no contact details."""
    from .chat import hidden
    from .db import Job
    from .swipe import _why, deck
    out = []
    for c in deck(db.query(Job).all(), _profile(), size=size + 5):
        j = c["job"]
        if hidden(j):
            continue
        w = _why(j)
        fit = (f"You have {w['covered']} of the {w['asked']} skills they ask for" if w.get("asked") else "")
        if w["missing"]:
            fit += ("; " if fit else "") + "missing " + ", ".join(w["missing"][:2])
        out.append({"id": j.id, "title": j.title, "company": j.company, "place": (j.location or "").split(",")[0],
                    "pay": j.salary_text or "", "score": j.score or 0, "fit": fit, "flags": flags(j),
                    "url": j.apply_url or j.job_url or ""})
        if len(out) >= size:
            break
    return out


def swipe_open(db) -> list[dict]:
    """/swipe: the deck inside Telegram when the relay is on (swipe right, left or up); else one card at a time."""
    from . import relay
    url = relay.app_url() if VIA.get() in (None, "telegram") else ""
    cfg = relay.load()
    if url and (not cfg.get("owner_id") or str(cfg.get("owner_id")) == chat_id()):
        cards = deck_cards(db)
        if cards and relay.push_deck(cards, cfg):
            return [{"text": f"🃏 <b>{len(cards)} jobs to swipe.</b>\nRight: make my CV · Left: skip · Up: tomorrow.",
                     "html": True, "buttons": [[("🃏 Swipe today's jobs", "webapp:" + url)], [("One at a time instead", "nx")]]}]
    return next_card(db)


def recruiter_line(rc: dict | None) -> str:
    """The recruiter check in a line or two: the score, the first thing to fix, and the numbers question if open."""
    if not rc:
        return ""
    bad = [i for i in rc["items"] if not i["ok"]]
    out = f"🧐 Recruiter check: {rc['passed']} of {rc['total']} ✓"
    if bad and "lines show a number" not in bad[0]["text"]:
        out += f"\n⚠️ {_esc(bad[0]['text'])}"
    have, of = rc["numbers"]
    if rc["ask"] and have * 2 < of:
        out += f"\n📈 {have} of {of} lines have a number. Say <b>numbers</b> to add yours (asked once)."
    return out + "\n"


def _cv_pdf(job, v):
    """The PDF Telegram shows for this CV version, or None."""
    from .packages import output_path
    key = _cv_key(job, v)
    path = output_path(json.loads(v.files_json or "{}")[key]) if key else None
    return path if path and path.is_file() else None


def _cv_file(job, path) -> dict:
    """The PDF as a file named for you and the job: "Asha Rao - Senior Odoo Developer.pdf"."""
    from .cvpics import send_name
    return {"name": send_name(_profile().get("name") or "", job.title), "data": path.read_bytes()}


def cv_message(job) -> dict | None:
    """The CV as a PDF file: the approved one (to upload on a job site), or the one waiting for your OK."""
    v = job.cv_versions[0] if job.cv_versions else None
    if not v:
        return None
    path = _cv_pdf(job, v)
    if not path:
        return {"text": f"The CV for {job.title} isn't ready as a PDF yet. Open it here: {_link(f'/cv/{v.id}')}"}
    if v.status != "Awaiting Review":
        return {"document": _cv_file(job, path), "html": True,
                "text": f"📄 Your approved CV for <b>{_esc(job.title)}</b> at {_esc(job.company)}."}
    return {**cv_messages(job, pictures=False)[-1], "document": _cv_file(job, path)}


def _route(job, look: bool = True) -> dict | None:
    """The address Elakku found for this job (app/routes.py), looked up now if it never was (a few seconds)."""
    from . import routes
    try:
        return routes.find(job) if look else routes.kept(job)
    except Exception as e:  # the lookup is extra: without it the job's own route stays
        log.info("Route lookup for job %s failed: %s", job.id, type(e).__name__)
        return None


def _email_to(job) -> str:
    """Where an email application for this job goes: the address you typed, the job's own, the one Elakku found on the
    company's site, or the form page's."""
    from . import approve
    from .channels import detect
    found = _route(job, look=False) or {}
    return (_kept(job.id, "to") or (detect(job).get("email") or "").strip() or found.get("email", "")
            or ((approve.preview_for(job) or {}).get("emails") or [""])[0])


def how_it_goes(job, look: bool = True) -> tuple[str, dict | None]:
    """"email", "form" or "site", and the address found: a job site's job goes by email to the company itself when its
    hiring address was found (a direct application reads better than one of hundreds on LinkedIn), and so does a
    company form that blocks automatic browsers. look=False uses only addresses already looked up (no network)."""
    from . import approve
    chosen = _kept(job.id, "method")
    method = chosen or approve.method_for(job)
    found = _route(job, look=look) if method != "email" or not _kept(job.id, "to") else None
    if chosen:
        return method, found
    blocked_form = method == "form" and any("blocks automatic browsers" in b for b in (approve.preview_for(job) or {}).get("blockers") or [])
    if found and ((method == "site" and found["confidence"] >= 60) or blocked_form):
        return "email", found
    return method, found


def approve_button(job) -> tuple[str, str]:
    """One button that approves and starts sending; its words say what happens next (and "guess" for a guessed address)."""
    from . import mailer, settings
    method, found = how_it_goes(job)
    to = _email_to(job) if method == "email" else ""
    if settings.test_mode():  # the button says what really happens: nothing reaches the employer (decision 102)
        if method == "form":
            return ("🧪 Approve: fill their form (not sent)", f"ok:{job.id}")
        if to and mailer.ready():
            return ("🧪 Approve: test email to you", f"oa:{job.id}")
    if to and mailer.ready():
        guess = " (a guess)" if found and found.get("guess") and found["email"] == to else ""
        return (f"✅ Approve and email {to}{guess}"[:64], f"oa:{job.id}")
    if method == "form":
        return ("✅ Approve and fill their form", f"ok:{job.id}")
    return ("✅ Approve", f"ok:{job.id}")


def route_line(job) -> str:
    """One line on the card: where the application goes and how Elakku knows."""
    method, found = how_it_goes(job)
    if method == "email":
        to = _email_to(job)
        if found and found.get("email") == to:
            if found.get("guess"):
                return f"📧 Goes to {_esc(to)}: ⚠️ a guess (nothing published; their domain takes email). Tap only if you're happy with that.\n"
            return f"📧 Goes to {_esc(to)}: found {_esc(found['source'])} ({found['confidence']}% sure).\n"
        return f"📧 Goes to {_esc(to)}.\n" if to else "📧 By email: you'll be asked for the address.\n"
    if method == "form":
        return "📝 Goes through their own application form, filled for you (you see it before Submit).\n"
    return "🔗 Apply on the job site yourself: I'll give you the link, this CV and the answers.\n"


def cv_messages(job, pictures: bool = True) -> list[dict]:
    """Step 2: the CV, page by page as pictures you read in the chat (no download), then one button to approve.
    Falls back to the PDF file when pictures can't be made."""
    v = job.cv_versions[0] if job.cv_versions else None
    if not v:
        return []
    path = _cv_pdf(job, v)
    if not path:
        return [{"text": f"The CV for {job.title} isn't ready as a PDF yet. Open it here: {_link(f'/cv/{v.id}')}"}]
    if v.status != "Awaiting Review":
        return [cv_message(job)]
    from .cvcheck import recruiter
    from .cvmatch import match
    from .swipe import _why
    m = match(v, job, _profile())
    w = _why(job)
    fit = (f"🎯 ATS check: your CV has {m['score']}% of the skills this job asks for (nothing invented)."
           + (f"\n➕ You have {', '.join(m['add_names'][:4])} too: tap Change it to add them." if m["add"] else "") + "\n") if m else ""
    have = f"✔️ You have: {_short(w['have'])}\n" if w["have"] else ""
    pics = []
    if pictures:
        from .cvpics import pages
        pics = pages(path)
    text = (f"📄 <b>Step 2 of 3: check your CV</b>\n\nFor: {_esc(job.title)} at {_esc(job.company)} · {job.score or '?'}/100\n"
            f"{_esc(have)}{_esc(fit)}" + recruiter_line(recruiter(v, _profile()))
            + route_line(job)
            + ("Read it above" if pics else "Open the PDF") + ". Every line comes from your profile.\n\n"
            "👉 Good? Tap the green button.")
    buttons = [[approve_button(job)], [("✏️ Change it", _link(f"/jobs/{job.id}/approve")), ("❌ Not for me", f"no:{job.id}")]]
    if not pics:
        return [{"document": _cv_file(job, path), "html": True, "text": text, "buttons": buttons}]
    out = [{"photo": {"name": p.name, "data": p.read_bytes()}, "text": f"Page {i} of {len(pics)}"}
           for i, p in enumerate(pics[:-1], 1)]
    return out + [{"photo": {"name": pics[-1].name, "data": pics[-1].read_bytes()}, "html": True,
                   "text": (f"Page {len(pics)} of {len(pics)}\n\n" if len(pics) > 1 else "") + text,
                   "buttons": buttons + [[("📎 The PDF file", f"pf:{job.id}")]]}]


def _cv_key(job, v) -> str:
    """Which PDF Telegram sends (its files_json key): job sites show the first page, so the 1-page CV there."""
    from .approve import method_for
    files = json.loads(v.files_json or "{}")
    site = (_kept(job.id, "method") or method_for(job)) == "site"
    order = ("cv_1page_pdf", "cv_2page_pdf") if site else ("cv_2page_pdf", "cv_1page_pdf")
    return next((k for k in order if files.get(k)), "")


def _esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def next_card(db) -> list[dict]:
    from .db import Job
    from .profile import load_profile
    from .swipe import deck
    from .chat import hidden
    cards = [c for c in deck(db.query(Job).all(), load_profile(), size=5) if not hidden(c["job"])][:1]
    if not cards:
        return [{"text": "🎉 That's all for today. New jobs come with tomorrow morning's search.\n\n"
                         "Send /review to see CVs waiting for your OK."}]
    return [card(cards[0]["job"])]


def next_review(db) -> list[dict]:
    from . import morning
    waiting = morning.waiting(db)
    if not waiting:
        return [{"text": "🎉 Nothing waiting for your OK. Send /swipe for new jobs."}]
    waiting.sort(key=lambda j: (how_it_goes(j)[0] == "site", -(j.score or 0)))  # one-tap jobs first
    out = cv_messages(waiting[0])  # the CV itself, ready to read, with the one green button
    if len(waiting) > 1 and out:
        out[-1] = {**out[-1], "text": out[-1]["text"] + f"\n\n({len(waiting) - 1} more after this one)",
                   "buttons": (out[-1].get("buttons") or []) + [[("⏭ Next CV", "rv")]]}
    if out and test_line():
        out[-1] = {**out[-1], "text": out[-1]["text"] + "\n" + test_line()}
    if out and (n := remake_count(db)):
        out[-1] = {**out[-1], "text": out[-1]["text"] + f"\n⚠️ {n} waiting CV{'s have' if n != 1 else ' has'} lines your "
                   "profile no longer backs (it changed after they were made): /remake makes them again."}
    return out


def remake_count(db) -> int:
    """Waiting CVs the profile no longer backs (app/remake.py), as Today knows it; 0 while it's being worked out."""
    from . import remake
    return remake.known(db) or 0


def remake_reply(db) -> list[dict]:
    """/remake: make the waiting CVs your profile no longer backs again from it, in the background."""
    from . import remake
    n = len(remake.unbacked(db))
    if not n:
        return [{"text": "✅ Every waiting CV is backed by your profile: nothing to make again. /review"}]
    if not remake.start():
        return [{"text": "Already making them again. Send /review in a few minutes."}]
    return [{"text": f"🔁 Making {n} CV{'s' if n != 1 else ''} again from your profile, each tailored to its job. "
                     "Nothing is sent. Send /review in about ten minutes."}]


def test_line() -> str:
    """While test mode is on, one line under the morning cards and /review (decision 102); "" otherwise."""
    from . import settings
    return "🧪 Test mode: approving sends it to you, not the employer. /live to apply for real." if settings.test_mode() else ""


def live(db) -> list[dict]:
    """/live: while test mode is on, where the waiting CVs would go once it's off, and the owner's own switch."""
    from . import golive, settings
    if not settings.test_mode():
        return [{"text": "✅ You're applying for real: Approve sends your CV to the employer, only after your tap. "
                         "/test turns test mode back on."}]
    return [{"text": "🧪 <b>Test mode is on.</b> Approving sends the CV to your own Gmail, not to the employer, and "
                     "company forms stop before Submit.\n\n" + _esc(golive.summary(golive.readiness(db)))
                     + "\n\nFrom now on, Approve would send your CV to the employer. Nothing goes without your tap.",
             "html": True, "buttons": [[("✅ Yes, send to employers from now on", "gl:yes")], [("🧪 Keep testing", "gl:no")]]}]


def go_live(answer: str) -> list[dict]:
    """The /live buttons. Only this tap (or Today's switch) turns test mode off."""
    from . import settings
    if answer != "yes":
        return [{"text": "OK, still testing: approvals go to you. /live when you're ready."}]
    settings.save(test_mode=0)
    if settings.test_mode():  # ELAKKU_TEST_MODE=1 on this computer forces it on
        return [{"text": "Test mode is forced on where Elakku runs (the ELAKKU_TEST_MODE setting), so nothing changed."}]
    return [{"text": "✅ Test mode is off. From now on, Approve sends your CV to the employer (still only after your "
                     "tap). /test turns test mode back on.", "buttons": [[("📄 Review CVs", "rv")]]}]


def test_on() -> list[dict]:
    """/test: test mode on again (approvals go to you)."""
    from . import settings
    settings.save(test_mode=1)
    return [{"text": "🧪 Test mode is on: approving sends the CV to you, not the employer. /live to apply for real."}]


def _done(job) -> dict:
    when = job.follow_up_date.strftime("%d %b") if getattr(job, "follow_up_date", None) else ""
    return {"text": f"🎉 <b>Applied</b> to {_esc(job.company)}: {_esc(job.title)}.\n"
                    + (f"I'll remind you on {when} to follow up." if when else ""), "html": True,
            "buttons": [[("📋 Proof and tracking", _link(f"/jobs/{job.id}#track"))], [("⏭ Next CV", "rv")], NEXT]}


def apply_step(db, job) -> list[dict]:
    """Step 3: how this job gets applied to, and the button that sends it."""
    from . import approve, mailer
    from .autoapply import submitted_for
    method = how_it_goes(job)[0]
    if job.status in APPLIED:
        return [_done(job)]
    if method == "form":
        if submitted_for(job.id):
            return [{"text": f"Already sent to {job.company}. Proof: {_link(f'/jobs/{job.id}#track')}"}]
        if approve.fill_form(job.id, _kept(job.id, "answers", {}), notify=True) == "filling":
            return [{"text": f"⏳ Filling {job.company}'s application form for you… a picture comes in about 20 seconds."}]
        if approve.can_fill() in ("laptop", "cloud"):
            return [{"text": f"⏳ Filling {job.company}'s application form… a picture comes in a minute or two."}]
        return [{"text": (f"📝 <b>Step 3 of 3: send it</b>\n\n{_esc(job.company)} takes applications on its own website form. "
                          "The helper that fills forms isn't running right now (your laptop is off), so pick one:"),
                 "html": True, "buttons": [[("📧 Send by email instead", f"em:{job.id}")],
                                           [("🔗 I'll fill the form myself", job.apply_url or job.job_url)],
                                           [("✔️ I've applied", f"ap:{job.id}")]]}]
    if method == "email":
        d = mailer.draft(job, _profile())
        to = _email_to(job)
        if not to:
            _await(job.id, "email")
            return [{"text": (f"📧 <b>Step 3 of 3: send it by email</b>\n\nWhich email address should it go to? "
                              f"(HR or careers at {_esc(job.company)})\n\n👉 Type the address and send it."),
                     "html": True, "ask": "hr@company.com"}]
        if not mailer.ready():
            return [{"text": "Email sending isn't set up yet. Set it up once here: " + _link("/connections#mail")}]
        if d["blockers"]:
            return [{"text": "Can't send yet: " + " ".join(d["blockers"])}]
        files = ", ".join(f.name for f in d["files"])
        return [{"text": (f"📧 <b>Step 3 of 3: send it by email</b>\n\n<b>To:</b> {_esc(to)}\n<b>Subject:</b> {_esc(d['subject'])}\n\n"
                          f"{_esc(d['body'])}\n📎 {_esc(files)}\n\n👉 Tap <b>Send</b>. It goes from your Gmail."),
                 "html": True, "buttons": [[("✅ Send", f"se:{job.id}")], [("✏️ Change it", _link(f"/jobs/{job.id}/approve?how=email"))]]}]
    url = job.apply_url or job.job_url
    site = approve.site_label(job)
    out = [{"text": (f"🔗 <b>Step 3 of 3: apply on {_esc(site)}</b>\n\n{_esc(site)} doesn't let apps apply for you, so:\n"
                     f"1. Tap <b>Open {_esc(site)}</b>.\n2. Upload the CV below (PDF).\n3. Come back and tap <b>I've applied</b>."),
            "html": True, "buttons": [[(f"🔗 Open {site}", url)] if url.startswith("http") else [], [("✔️ I've applied", f"ap:{job.id}")]]}]
    from .letters import site_answers
    answers = site_answers(_profile(), job)
    if answers:  # <code>: a tap copies it
        out.append({"html": True, "text": f"📋 <b>Answers {_esc(site)} may ask for</b> (tap one to copy it):\n\n"
                                          + "\n".join(f"{_esc(k)}: <code>{_esc(v)}</code>" for k, v in answers)})
    cv = cv_message(job)
    return out + ([cv] if cv and cv.get("document") else [])


def form_messages(job, preview: dict) -> list[dict]:
    """The filled form as a picture, then the next question only you can answer."""
    answers = _kept(job.id, "answers", {})
    asks = preview.get("ask") or []
    left = [(i, a) for i, a in enumerate(asks, 1) if not answers.get(a["q"])]
    if preview.get("blockers"):
        return [{"text": (f"📝 <b>{_esc(job.company)}'s form</b>\n\nI can't send this one: {_esc('; '.join(preview['blockers']))}.\n\n"
                          "👉 Pick one:"), "html": True,
                 "buttons": [[("📧 Send by email instead", f"em:{job.id}")], [("🔗 I'll do it myself", preview.get("url") or "")],
                             [("✔️ I've applied", f"ap:{job.id}")]]}]
    drafted = preview.get("drafted") or {}
    filled = "\n".join(f"• {_esc(f['q'])}: {_esc(f['a'][:50])}" for f in preview.get("filled", [])[:8] if f["q"] not in drafted)
    filled += "".join(f"\n• {_esc(q[:40])}: {_esc(a[:50])}" for q, a in answers.items())
    if drafted:  # written by the AI from your profile: shown in full, so you know exactly what's sent
        filled += "\n\n🤖 <b>Written for you from your profile</b> (check it):" + "".join(
            f"\n• <i>{_esc(q[:60])}</i>\n{_esc(a[:600])}" for q, a in drafted.items() if q not in answers)
    todo = (f"👉 Answer {len(left)} question{'s' if len(left) > 1 else ''} below, then tap <b>Submit</b>." if left
            else "👉 All filled. Tap <b>Submit</b> to send it.")
    from . import settings
    test = "\n🧪 Test mode is on: Submit fills it again but doesn't send it." if settings.test_mode() else ""
    head = f"📝 <b>Step 3 of 3: send it</b>\n\nI filled {_esc(job.company)}'s form:\n{filled}\n\nNothing is sent until you tap Submit.{test}\n{todo}"
    buttons = ([[("✅ Submit", f"sb:{job.id}")]] if not left else []) + [[("📧 Send by email instead", f"em:{job.id}")]]
    from .packages import output_path
    try:
        shot = output_path(preview["shot"]) if preview.get("shot") else None
    except ValueError:
        shot = None
    if shot and shot.is_file() and len(head) <= 1000:  # a picture's caption holds 1,024 characters
        out = [{"photo": {"name": "form.jpg", "data": shot.read_bytes()}, "text": head, "html": True, "buttons": buttons}]
    elif shot and shot.is_file():  # the picture first, then everything it says, with the buttons
        out = [{"photo": {"name": "form.jpg", "data": shot.read_bytes()}, "text": f"📝 {_esc(job.company)}'s form, filled", "html": True},
               {"text": head, "html": True, "buttons": buttons}]
    else:
        out = [{"text": head, "html": True, "buttons": buttons}]
    if left:
        i, a = left[0]
        _await(job.id, i)
        options = "\n\nChoose one: " + _esc(", ".join(a["options"])) if a.get("options") else ""
        out.append({"text": (f"✍️ <b>Question {len(asks) - len(left) + 1} of {len(asks)}</b>\n\n{_esc(a['q'])}{options}\n\n"
                             "👉 Type your answer and send it."), "html": True, "ask": "Your answer"})
    return out


def _profile() -> dict:
    from .profile import load_profile
    return load_profile()


# --- waiting for a typed answer -----------------------------------------------------------------------------------

def _await(job_id: int, what) -> None:
    """The next plain message you type answers this: a form question's number, "email" for the address, or
    "interview" for when an interview is."""
    s = _state()
    s["_awaiting"] = {"job": job_id, "what": what}
    STATE.write_text(json.dumps(s, ensure_ascii=False))


def _awaiting() -> dict | None:
    return _state().get("_awaiting")


def _stop_waiting() -> None:
    s = _state()
    s.pop("_awaiting", None)
    STATE.write_text(json.dumps(s, ensure_ascii=False))


# --- handling taps and answers ------------------------------------------------------------------------------------

def on_tap(db, code: str) -> list[dict]:
    """A button press. Returns the messages to send back."""
    from . import autoapply, mailer, morning
    from .channels import detect
    from .db import Job
    from .swipe import act, make_cv
    from .tracking import cv_sent, mark_applied
    if code == "nx":
        return next_card(db)
    if code == "rv":  # the next CV waiting for your OK
        return next_review(db)
    action, _, rest = code.partition(":")
    if action == "gl":  # /live's buttons: the owner's own switch out of test mode
        return go_live(rest)
    if action == "pr":  # interview practice (app/stories.py)
        from . import stories
        return stories.practice_start(db) if rest == "start" else stories.practice_tap(db, rest)
    if action in ("dq", "dx") and rest.isdigit():  # the debrief after an interview
        from . import stories
        if action == "dq":
            return stories.debrief_start(db, int(rest))
        job = db.get(Job, int(rest))
        if job:
            stories.skip_debrief(job)
        return [{"text": "OK, no debrief for this one."}]
    if action == "dr":  # Use it, under the CV you sent
        return use_draft(db)
    if action == "su":  # a button under a /setup question
        from . import chat
        return chat.setup_tap(db, rest)
    if action in ("ra", "rd", "fs", "fd", "fx"):  # the automations' buttons (app/automations.py)
        from . import automations
        return automations.on_tap(db, action, rest) or [{"text": "That job isn't in Elakku any more."}]
    job = db.get(Job, int(rest)) if rest.isdigit() else None
    if not job:
        return [{"text": "That job isn't in Elakku any more."}]
    if action == "cv":
        try:
            make_cv(db, job)
        except Exception as e:  # the profile is missing something, or making the PDF failed
            log.warning("CV from Telegram failed for job %s: %s", job.id, e)
            return [{"text": f"I couldn't make the CV: {e}\nOpen it here: {_link(f'/jobs/{job.id}')}"}]
        db.refresh(job)
        return cv_messages(job)
    if action == "sv":
        return cv_messages(job)
    if action == "pf":  # the PDF itself, under the pictures
        v = job.cv_versions[0] if job.cv_versions else None
        path = _cv_pdf(job, v) if v else None
        return [{"document": _cv_file(job, path), "text": f"📎 {job.title} at {job.company}"}] if path else \
            [{"text": "That CV has no PDF yet."}]
    if action == "pk":  # a number tapped under a list
        from .chat import _put
        _put("_current", job.id)
        return [card(job)]
    if action == "ok":
        line = morning.approve(db, job)
        if not line.startswith("Approved"):
            return [{"text": line}]
        return apply_step(db, job)
    if action == "oa":  # approve and email it, one tap: the button said where it goes
        _keep(job.id, "method", "email")
        if not _kept(job.id, "to") and _email_to(job):
            _keep(job.id, "to", _email_to(job))
        line = morning.approve(db, job)
        if not line.startswith("Approved"):
            return [{"text": line}]
        db.refresh(job)
        if job.status in APPLIED:  # "send when I approve" is on, and it went already
            return [_done(job)]
        handed = mailer.sent_for(job.id)
        if handed and handed.get("status") == "queued":  # "send when I approve" handed it to the laptop already
            return [{"text": f"📮 Approved. It goes to {handed['to']} {mailer.waiting_note()}, from your Gmail. "
                             "You'll get a message here when it's sent.", "buttons": [[("⏭ Next CV", "rv")], NEXT]}]
        try:
            said = mailer.send_application(db, job, _profile(), to=_email_to(job))
            if said.startswith(("🧪", "📮")):  # test mode (it went to you), or the laptop sends it soon
                return [{"text": said, "buttons": [[("⏭ Next CV", "rv")], NEXT]}]
            db.refresh(job)
            return [_done(job)]
        except ValueError as e:
            return [{"text": f"Approved, but not sent yet: {e}"}] + apply_step(db, job)
    if action == "go":
        return apply_step(db, job)
    if action in ("no", "lt"):
        act(db, job, "no" if action == "no" else "later")
        return [{"text": ("❌ OK, not this one." if action == "no" else "⏰ OK, I'll show it again tomorrow."),
                 "buttons": [[("⏭ Next CV", "rv")], NEXT]}]
    if action == "em":
        _keep(job.id, "method", "email")
        return apply_step(db, job)
    if action == "se":
        try:
            said = mailer.send_application(db, job, _profile(), to=_email_to(job))
            if said.startswith(("🧪", "📮")):  # test mode (it went to you), or the laptop sends it soon
                return [{"text": said, "buttons": [[("⏭ Next CV", "rv")], NEXT]}]
            db.refresh(job)
            return [_done(job)]
        except ValueError as e:
            return [{"text": f"Not sent: {e}"}]
    if action == "sb" and not autoapply.available():  # online: the laptop helper submits it (app/worker.py)
        from . import approve
        approve.queue(job.id, "submit", _kept(job.id, "answers", {}), notify=True)
        return [{"text": f"⏳ Sending it to {job.company}… " + ("you'll get the confirmation here in a minute or two."
                                                              if approve.can_fill() else "it goes as soon as the helper is on.")}]
    if action == "sb":
        def run():
            from .db import SessionLocal
            s = SessionLocal()
            try:
                j = s.get(Job, job.id)
                try:
                    said = autoapply.submit(s, j, _kept(job.id, "answers", {}))
                    if said.startswith("🧪"):  # test mode: filled, not submitted
                        send([{"text": said}])
                        return
                    s.refresh(j)
                    send([_done(j)])
                except ValueError as e:
                    send([{"text": f"Not sent: {e}", "buttons": [[("📧 Send by email instead", f"em:{job.id}")]]}])
            finally:
                s.close()
        threading.Thread(target=run, daemon=True).start()
        return [{"text": f"⏳ Sending it to {job.company}… about 30 seconds."}]
    if action == "ap":
        from . import approve
        v = next((v for v in job.cv_versions if v.status == "Approved"), None)
        site = v and (_kept(job.id, "method") or approve.method_for(job)) == "site"  # only there did Telegram send the CV
        mark_applied(db, job, detect(job)["key"], cv_version=cv_sent(job, _cv_key(job, v) if site else ""),
                     note="you applied; told Elakku in Telegram")
        db.refresh(job)
        return [_done(job)]
    return [{"text": "I didn't get that button. Send /review or /swipe."}]


# --- your CV, sent as a file ------------------------------------------------------------------------------------------

CV_MAX = 10_000_000  # bytes
CV_TYPES = {"application/pdf": ".pdf", "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx"}


def draft_buttons() -> list:
    return [[("✅ Use it", "dr:use")], [("✏️ Check on the web", _link("/profile"))]]


def on_document(db, doc: dict) -> list[dict]:
    """A file sent to the chat, at any time or when /setup asks for it: a CV (PDF or DOCX) becomes a profile draft, the
    same way as the web's /setup upload (app/firstrun.py). Nothing is saved to the profile until Use it."""
    from pathlib import Path
    from . import chat, firstrun, telegram
    suffix = Path(doc.get("file_name") or "").suffix.lower() or CV_TYPES.get(doc.get("mime_type") or "", "")
    if suffix not in (".pdf", ".docx"):
        return [{"text": "I can read a CV sent as a PDF or DOCX file. Save it as one of those and send it again."}]
    too_big = [{"text": "That file is over 10 MB, too big for me. Save the CV again without pictures, or as a DOCX, "
                        "and send that."}]
    if (doc.get("file_size") or 0) > CV_MAX:
        return too_big
    send([{"text": "📥 Got it. Reading your CV… this takes up to a minute."}])
    if doc.get("data") is not None:  # already fetched (WhatsApp: by the server)
        data = doc["data"]
    else:
        try:
            data = telegram.download(doc["file_id"], CV_MAX)
        except (httpx.HTTPError, ValueError, KeyError) as e:
            log.warning("Telegram file download failed: %s", e)
            return [{"text": "I couldn't fetch that file from Telegram. Send it again in a minute."}]
    if len(data) > CV_MAX:
        return too_big
    try:
        profile, notes = firstrun.import_cv(data, suffix)
    except ValueError as e:
        return [{"text": f"😕 {e}"}]
    except Exception as e:  # a damaged file
        log.warning("CV from Telegram couldn't be read: %s", e)
        return [{"text": "😕 I couldn't open that file. Is it a CV saved as PDF or DOCX? Try saving it again."}]
    return [draft_message(profile, notes)] + chat.after_cv()


def draft_message(profile: dict, notes: list[str]) -> dict:
    """What was read from the CV, to check before it's used."""
    from .profile import experience_years
    try:
        years = experience_years(profile)
    except (ValueError, KeyError, TypeError):
        years = None
    jobs = len(profile.get("employment") or [])
    skills = sum(len(v) for v in (profile.get("skills") or {}).values() if isinstance(v, list))
    lines = ["📄 <b>Read from your CV</b>", "",
             f"👤 {_esc(profile.get('name') or 'no name found')}",
             f"💼 {_esc(profile.get('current_designation') or 'no current title found')}",
             f"⏳ {f'{years:g} years' if years is not None else 'years not clear'} of experience",
             f"🏢 {jobs} job{'s' if jobs != 1 else ''} · 🛠 {skills} skill{'s' if skills != 1 else ''}"]
    lines += [f"⚠️ {_esc(n)}" for n in notes[:2]]
    lines += ["", "👉 Right? Tap <b>Use it</b> to make it your profile, or check every line on the web first."]
    return {"text": "\n".join(lines), "html": True, "buttons": draft_buttons()}


def use_draft(db) -> list[dict]:
    """Use it: the CV's draft becomes your profile, as Save does on the web's draft page."""
    from . import chat, firstrun
    try:
        profile = firstrun.accept_draft(db)
    except (ValueError, KeyError) as e:
        return [{"text": f"I couldn't save it as it is: {e}\nFix it on the web:", "buttons": [[("✏️ Check on the web", _link("/profile"))]]}]
    if profile is None:
        return [{"text": "No CV is waiting to be used. Send your CV as a PDF or DOCX file."}]
    out = [{"text": f"✅ Saved: your profile now comes from your CV, {_esc(profile.get('name') or '')}. "
                    "Change anything under My profile on the web.", "html": True}]
    if chat._state().get("_search_after_use"):  # /setup's answers came with it
        from .discovery import start_background
        chat._put("_search_after_use", None)
        out.append({"text": "🔎 Looking for your first jobs now: they come here in a few minutes." if start_background("first")
                    else "A job search is already running: its jobs come here when it ends."})
    return out


def on_answer(db, job_id: int, what, answer: str) -> list[dict]:
    """What you typed after one of Elakku's questions: a form answer, the email address, or the interview's time."""
    from . import approve
    from .db import Job
    job = db.get(Job, int(job_id))
    if not job:
        _stop_waiting()
        return [{"text": "That job isn't in Elakku any more."}]
    if what == "interview":
        from .automations import when_text
        from .notify import add_time, interview_times, read_when
        when = read_when(answer)
        if not when:
            return [{"text": "I didn't catch a date. Type it like 16 Dec 15:00", "ask": "16 Dec 15:00"}]
        _stop_waiting()
        job.interview_dates = add_time(job.interview_dates, when)
        db.commit()
        return [{"text": f"🗓 Noted: interview at {_esc(job.company)}, {when_text(interview_times(when)[0])}.\n"
                         "I'll remind you the day before and that morning.", "html": True,
                 "buttons": [[("🎤 Practise now", "pr:start"), ("📋 Prep page", _link(f"/jobs/{job.id}/prep"))]]}]
    if what == "email":
        address = answer.strip()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[a-z]{2,}", address, re.I):
            return [{"text": "That doesn't look like an email address. Type it again, like hr@company.com"}]
        _stop_waiting()
        _keep(job.id, "to", address)
        _keep(job.id, "method", "email")
        return apply_step(db, job)
    preview = approve.preview_for(job) or {}
    asks = preview.get("ask") or []
    k = int(what)
    if not 0 < k <= len(asks):
        _stop_waiting()
        return [{"text": "That question isn't on the form any more."}] + form_messages(job, preview)
    _stop_waiting()
    answers = _kept(job.id, "answers", {})
    answers[asks[k - 1]["q"]] = answer.strip()
    _keep(job.id, "answers", answers)
    return [{"text": "👍 Got it."}] + form_messages(job, preview)


def on_reply(db, asked: str, answer: str) -> list[dict]:
    """A reply to an older question message that names its job ("Job 182 · question 1")."""
    m = ASKED.search(asked or "")
    if not m:
        return [{"text": "I couldn't tell which job that answer is for. Tap the button again."}]
    return on_answer(db, int(m.group(1)), "email" if m.group(2) == "email address" else m.group(3), answer)


def handle(update: dict) -> None:
    """One update from your linked chat: a button tap, an answer you typed, or a command. Replies go to the chat."""
    from . import telegram
    from .db import SessionLocal
    db = SessionLocal()
    token = VIA.set(VIA.get() or "telegram")
    try:
        tap = update.get("callback_query")
        if tap and VIA.get() in ("whatsapp", "discord"):  # they acknowledged the tap themselves
            send(on_tap(db, tap.get("data") or ""))
            return
        if tap:
            try:
                telegram.call("answerCallbackQuery", callback_query_id=tap["id"])
                msg = tap.get("message") or {}
                telegram.call("editMessageReplyMarkup", chat_id=msg["chat"]["id"], message_id=msg["message_id"],
                              reply_markup={"inline_keyboard": []})  # one tap per button
            except (httpx.HTTPError, ValueError, KeyError):
                pass
            send(on_tap(db, tap.get("data") or ""))
            return
        msg = update.get("message") or {}
        if msg.get("document"):
            send(on_document(db, msg["document"]))
            return
        text = (msg.get("text") or "").strip()
        asked = (msg.get("reply_to_message") or {}).get("text") or ""
        if asked and ASKED.search(asked):
            send(on_reply(db, asked, text))
            return
        from . import chat
        cmd = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
        waiting = _awaiting()
        from . import sharpen
        from . import stories
        if chat._state().get("_setup") is not None and text and not cmd:
            send(chat.setup_answer(text, db))
        elif chat._state().get("_debrief") and text and not cmd:
            send(stories.debrief_answer(db, text))
        elif chat._state().get("_practice") and text and not cmd and not re.search(r"https?://", text):
            send(stories.practice_answer(text))
        elif cmd == "/practice" or (not cmd and text.lower().strip(" .!") in PRACTICE_WORDS):
            send(stories.practice_start(db))
        elif cmd == "/debrief" or (not cmd and text.lower().strip(" .!") == "debrief"):
            due = stories.debrief_due(db)
            send(stories.debrief_start(db, due[0].id) if due else
                 [{"text": "No interview waiting for a debrief. When one has happened, I'll ask."}])
        elif chat._state().get("_numbers") and text and not cmd and not re.search(r"https?://", text):
            send(sharpen.chat_answer(text))
        elif cmd == "/numbers" or (not cmd and text.lower().strip(" .!") in NUMBERS_WORDS):
            send(sharpen.chat_start())
        elif waiting and text and not cmd:
            send(on_answer(db, waiting["job"], waiting["what"], text))
        elif cmd == "/swipe":
            send(swipe_open(db))
        elif cmd == "/board" or (not cmd and text.lower().strip(" .!?") in ("board", "my board", "pipeline")):
            send(board(db))
        elif cmd == "/next":
            send(next_card(db))
        elif cmd in ("/review", "/queue"):
            send(next_review(db))
        elif cmd == "/live":
            send(live(db))
        elif cmd == "/remake":
            send(remake_reply(db))
        elif cmd == "/test":
            send(test_on())
        elif cmd == "/setup":
            send(chat.setup_start())
        elif cmd == "/profile":
            send(chat.profile_text())
        elif cmd in ("/status", "/week"):
            send(chat.status(db))
        elif cmd == "/start" and _new_person():  # a brand-new person: the CV, then one sentence, then jobs
            send(chat.quick_start())
        elif cmd in ("/start", "/help") or not text:
            send([{"text": HELP, "html": True}])
        elif not cmd and (agent_said := _best(db, text)):  # "apply to the best 3 Odoo jobs in Chennai"
            send(agent_said)
        elif not cmd and (said := chat.reply(db, text)):
            send(said)
        elif not cmd and not re.search(r"https?://", text) and (said := _agent(db, text)):  # the AI picks a tool
            send(said)
        else:
            answer = telegram.answer(text)
            send([{"text": answer + ("\n\n" + chat.EXAMPLES if answer.startswith("I didn't get that") else "")}])
    finally:
        VIA.reset(token)
        db.close()


def board(db) -> list[dict]:
    """/board: where every application stands, like the web's board, with the ones that need you first."""
    from . import display
    from .db import Job
    cols = display.board(db.query(Job).all())
    order = [k for k in ("saved", "applied", "interview", "offer", "closed") if k in cols]
    line = " · ".join(f"{cols[k]['label']} {len(cols[k]['jobs'])}" for k in order)
    lines = [f"📋 <b>Your board</b>\n{_esc(line)}"]
    for k in ("interview", "offer", "applied"):
        for j in (cols.get(k) or {}).get("jobs", [])[:3]:
            due = f" · follow up {j.follow_up_date:%d %b}" if getattr(j, "follow_up_date", None) else ""
            lines.append(f"• {_esc(cols[k]['label'])}: {_esc(j.title)} at {_esc(j.company)}{due}")
    return [{"text": "\n".join(lines), "html": True,
             "buttons": [[("📋 Open the board", _link("/tracker"))], [("📄 CVs waiting", "rv"), ("🃏 Swipe", "nx")]]}]


def _new_person() -> bool:
    from .profile import load_profile
    from .profile_form import is_new_profile
    try:
        return is_new_profile(load_profile())
    except Exception:
        return False


def _best(db, text: str):
    from . import agent
    m = agent.BEST.search(text or "")
    return agent.prepare_best(db, m.group(4) or "jobs", int(m.group(3) or 3)) if m else None


def _agent(db, text: str):
    from . import agent
    try:
        return agent.understand(db, text)
    except Exception as e:  # the assistant is extra: the plain answer follows
        log.info("Agent failed: %s", type(e).__name__)
        return None


PRACTICE_WORDS = ("practice", "practise", "interview practice", "practice interview", "practise interview", "mock interview")
NUMBERS_WORDS = ("numbers", "add numbers", "add my numbers", "sharpen", "sharpen my cv", "better cv")

HELP = ("👋 <b>Elakku: your job assistant</b>\n\n"
        "Every morning I find jobs and make CVs. For each one:\n"
        "1️⃣ You say if you want it\n2️⃣ You check the CV and tap Approve\n3️⃣ You tap Submit, and I send the application\n\n"
        "<b>Just talk to me:</b>\n• apply to the best 3 Odoo jobs in Chennai\n• find Odoo jobs in Chennai\n• show 2 · apply to it · skip 3\n• what's waiting\n"
        "• how am I doing\n• remember I won't relocate\n• don't show Acme\n• pause for a week\n"
        "• numbers (add figures to your CV lines)\n• practice (interview questions, one at a time)\n\n"
        "<b>Commands:</b> /review /swipe /board /status /profile /numbers /practice /setup /live /remake\n\n"
        "Send me any job link to save it, or your CV (PDF or DOCX) to fill in your profile. "
        "Nothing is ever sent without your tap.")


def preview_done(job_id: int) -> None:
    """Called when the form picture is ready (app/approve.py): send it to your chat."""
    from . import approve
    from .db import Job, SessionLocal
    db = SessionLocal()
    try:
        job = db.get(Job, job_id)
        preview = approve.preview_for(job)
        if job and preview:
            send(form_messages(job, preview))
    finally:
        db.close()


def review_cards(db, limit: int = 5) -> list[dict]:
    """The morning push: a short hello, then the best CVs waiting for your OK as cards."""
    from . import chat, morning
    if chat.paused():
        return []
    waiting = [j for j in morning.waiting(db) if not chat.hidden(j)]
    if not waiting:
        return []
    # One-tap jobs first (email or their own form), then job sites; best score first within each.
    waiting.sort(key=lambda j: (how_it_goes(j)[0] == "site", -(j.score or 0)))
    out = [{"text": f"☀️ Good morning! {len(waiting)} CV{'s' if len(waiting) > 1 else ''} ready for your OK. Here are the best "
                    f"{min(limit, len(waiting))}: read each CV and tap the green button to approve and send."
                    + (f" Send /review for the other {len(waiting) - limit}." if len(waiting) > limit else "")
                    + (f"\n{test_line()}" if test_line() else "")}]
    for job in waiting[:limit]:  # the CV itself, ready to read: one tap per job
        out += cv_messages(job)
    return out
