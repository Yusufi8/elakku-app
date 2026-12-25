"""Talk to Elakku in plain words, in Telegram (the idea of OpenClaw, made for one job: getting hired). No AI is needed
for these: simple rules read what you mean, so it's free and quick.

    "find Odoo jobs in Chennai"     a numbered list (best match first)
    "show 2" / "the second one"     that job's card, with its buttons
    "apply to it" / "apply 2"       its next step: make the CV, approve it, or send it
    "skip 3" / "later 1"            not for me / tomorrow
    "what's waiting"                CVs waiting for your OK
    "how am I doing"                the week's numbers
    "remember I won't relocate"     kept in your notes (/profile shows them); "forget …" removes one
    "don't show Acme"               Acme's jobs stop appearing; "show Acme again" brings them back
    "pause for a week" / "resume"   no morning messages until then

The last list and the job you're on are kept per chat, so "it" and "the second one" mean what you just saw.
"""
import json
import re
from datetime import date, timedelta

from .config import DATA_DIR

MEMORY = DATA_DIR / "memory.json"  # what you told Elakku to remember: readable, and yours to change
ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
            "ninth": 9, "tenth": 10, "last": -1, "1st": 1, "2nd": 2, "3rd": 3, "4th": 4, "5th": 5}
STOP = {"find", "search", "show", "me", "get", "list", "any", "some", "new", "jobs", "job", "roles", "role", "openings",
        "opening", "in", "at", "for", "near", "around", "the", "a", "an", "please", "best", "top", "good", "i", "want",
        "looking", "positions", "position", "vacancies", "vacancy", "with", "and", "or", "of", "on", "from", "to"}
NUMBER = r"(?:#?(\d{1,2})\b|(" + "|".join(ORDINALS) + r")\b(?: one)?)"


# --- memory ---------------------------------------------------------------------------------------------------

def memory() -> dict:
    try:
        m = json.loads(MEMORY.read_text())
    except (FileNotFoundError, ValueError):
        m = {}
    return {"notes": m.get("notes", []), "hide": m.get("hide", []), "paused_until": m.get("paused_until", "")}


def _save(m: dict) -> None:
    MEMORY.write_text(json.dumps(m, ensure_ascii=False, indent=1))


def paused(today: date | None = None) -> bool:
    until = memory()["paused_until"]
    return bool(until) and (today or date.today()).isoformat() < until


def hidden(job, hide: list[str] | None = None) -> bool:
    """A company you said not to show (by its name, any case): in chat, or under the first-run questions."""
    name = (job.company or "").lower()
    return any(h.lower() in name for h in (memory()["hide"] if hide is None else hide))


def shown(jobs: list) -> list:
    """The jobs that aren't at a company you said not to show."""
    hide = memory()["hide"]
    return [j for j in jobs if not hidden(j, hide)] if hide else list(jobs)


# --- the conversation's state ---------------------------------------------------------------------------------

def _state():
    from . import tgui
    return tgui._state()


def _put(key: str, value) -> None:
    from . import tgui
    s = tgui._state()
    s[key] = value
    tgui.STATE.write_text(json.dumps(s, ensure_ascii=False))


def _pick(db, text: str):
    """The job "it", "2", "the second one" or "#3" points at, from the last list or the job you're on."""
    from .db import Job
    s = _state()
    m = re.search(NUMBER, text.lower())
    items = s.get("_list") or []
    if m and items:
        n = int(m.group(1)) if m.group(1) else ORDINALS[m.group(2)]
        if n == -1:
            n = len(items)
        if 1 <= n <= len(items):
            return db.get(Job, items[n - 1])
        return None
    return db.get(Job, s["_current"]) if s.get("_current") else None


# --- lists ------------------------------------------------------------------------------------------------------

def _place_wanted(words: list[str], profile: dict) -> tuple[str, str]:
    """("tier" or "", country or city label) from the words of a search: Chennai, Tamil Nadu, India, remote, abroad,
    Germany…"""
    from .geo import EUROPE_COUNTRIES, OTHER_COUNTRIES, STATES, _home
    home = _home(profile)
    text = " ".join(words)
    if home["city"].lower() in text or "chennai" in text:
        return "home", ""
    if "remote" in text or "work from home" in text or "wfh" in text:
        return "remote", ""
    if "abroad" in text or "international" in text or "overseas" in text:
        return "abroad", ""
    for country in {**EUROPE_COUNTRIES, **OTHER_COUNTRIES}:
        if country.lower() in text or any(re.search(rf"\b{re.escape(n)}\b", text) for n in OTHER_COUNTRIES.get(country, [])[:2]):
            return "abroad", country
    for state in STATES:
        if state.lower() in text:
            return ("state" if state == home["state"] else "country"), state
    if "india" in text:
        return "india", ""
    return "", ""


def find(db, text: str) -> list[dict]:
    """A numbered list of the best live jobs for what you asked."""
    from .db import Job
    from .geo import where
    from .profile import load_profile
    from .tracking import AFTER_APPLY
    profile = load_profile()
    words = re.findall(r"[a-z0-9+#.-]+", text.lower())
    tier, label = _place_wanted(words, profile)
    place_words = set((label or "").lower().split()) | {"chennai", "remote", "abroad", "india", "international",
                                                        "overseas", "wfh", "tamil", "nadu", "home", "work"}
    keywords = [w for w in words if w not in STOP and w not in place_words and not w.isdigit() and len(w) > 1]
    jobs = []
    for j in db.query(Job).filter(Job.status.notin_(list(AFTER_APPLY) + ["Not Interested", "Rejected"])).all():
        if hidden(j):
            continue
        w = where(j, profile)
        if tier == "india" and w["country"] != "India":
            continue
        if tier and tier != "india" and (w["tier"] != tier or (label and label not in (w["country"], w["label"]))):
            continue
        hay = f"{j.title} {j.company} {j.description or ''}".lower()
        if any(k not in hay for k in keywords if k != "odoo"):
            continue
        jobs.append((j, w))
    jobs.sort(key=lambda jw: -(jw[0].score or 0))
    shown = jobs[:8]
    _put("_list", [j.id for j, _ in shown])
    if not shown:
        return [{"text": "No live jobs match that. Try fewer words, like \"Odoo jobs in India\" or \"remote jobs\"."}]
    from .geo import _home
    n = len(jobs)
    head = (f"{n} remote job{'s' if n != 1 else ''}" if tier == "remote" else
            f"{n} job{'s' if n != 1 else ''} " + (f"in {label}" if label else {"home": f"in {_home(profile)['city']}", "abroad": "abroad",
                                                                                "india": "in India"}.get(tier, "")).strip())
    lines = [f"🔎 <b>{_esc(head.strip())}</b>, best first" + (":" if n <= 8 else " (the top 8):"), ""]
    for i, (j, w) in enumerate(shown, 1):
        lines.append(f"<b>{i}.</b> {_esc(j.title)} · {_esc(j.company)}\n     {j.score or '?'}/100 · {_esc(w['label'])}{_stage(j)}")
    lines += ["", "👉 Say <b>show 1</b> to see one, or <b>apply 2</b>."]
    return [{"text": "\n".join(lines), "html": True,
             "buttons": [[(str(i), f"pk:{j.id}") for i, (j, _) in enumerate(shown, 1)][:4],
                         [(str(i), f"pk:{j.id}") for i, (j, _) in enumerate(shown, 1)][4:]]}]


def _stage(job) -> str:
    v = job.cv_versions[0] if job.cv_versions else None
    return " · 📄 CV ready" if v and v.status == "Awaiting Review" else " · ✅ approved" if v and v.status == "Approved" else ""


def _esc(s: str) -> str:
    from .tgui import _esc as esc
    return esc(s)


def waiting_list(db) -> list[dict]:
    from . import morning
    every = [j for j in morning.waiting(db) if not hidden(j)]
    jobs = every[:8]
    _put("_list", [j.id for j in jobs])
    if not jobs:
        return [{"text": "Nothing is waiting for your OK. Say <b>find jobs</b> to look for more.", "html": True}]
    lines = [f"📄 <b>{len(every)} CV{'s' if len(every) > 1 else ''} waiting for your OK</b>" + (":" if len(every) <= 8 else ", the best 8:"), ""]
    lines += [f"<b>{i}.</b> {_esc(j.title)} · {_esc(j.company)} ({j.score or '?'}/100)" for i, j in enumerate(jobs, 1)]
    lines += ["", "👉 Say <b>show 1</b> to check one."]
    return [{"text": "\n".join(lines), "html": True, "buttons": [[(str(i), f"pk:{j.id}") for i, j in enumerate(jobs, 1)][:4]]}]


def status(db) -> list[dict]:
    from . import settings
    from .db import Job
    from .tracking import AFTER_APPLY, week_progress
    jobs = db.query(Job).all()
    w = week_progress(jobs, settings.load()["weekly_applications"])
    from . import morning
    waiting = sum(1 for j in morning.waiting(db) if not hidden(j))
    talks = sum(1 for j in jobs if j.status in ("Recruiter Contacted", "Interview Scheduled", "Interview Completed"))
    due = sum(1 for j in jobs if j.follow_up_date and j.follow_up_date <= date.today() and j.status in AFTER_APPLY)
    lines = [f"📊 <b>This week:</b> {w['sent']} of {w['goal']} applications sent.", "",
             f"📄 {waiting} CV{'s' if waiting != 1 else ''} waiting for your OK",
             f"💬 {talks} in talks or interviews", f"⏰ {due} follow-up{'s' if due != 1 else ''} due"]
    if paused():
        lines.append(f"⏸ Morning messages paused until {memory()['paused_until']}.")
    return [{"text": "\n".join(lines), "html": True}]


def profile_text() -> list[dict]:
    from .profile import load_profile
    p = load_profile()
    m = memory()
    prefs = p.get("preferences") or {}
    lines = [f"👤 <b>{_esc(p.get('name', ''))}</b> · {_esc((p.get('contact') or {}).get('location', ''))}",
             f"Roles: {_esc(', '.join((prefs.get('target_roles') or [])[:4]))}",
             f"Places, in order: {_esc(', '.join(((p.get('locations') or {}).get('preferred') or prefs.get('location_priority') or [])[:5]))}",
             f"Notice period: {_esc((p.get('application_facts') or {}).get('notice_period', '') or 'not set')}"]
    if m["notes"]:
        lines += ["", "<b>You told me to remember:</b>"] + [f"• {_esc(n)}" for n in m["notes"]]
    if m["hide"]:
        lines += ["", "<b>Not showing:</b> " + _esc(", ".join(m["hide"]))]
    lines += ["", "Say <b>remember …</b> or <b>forget …</b> to change it, or /setup to answer the questions again."]
    return [{"text": "\n".join(lines), "html": True}]


# --- understanding a message ------------------------------------------------------------------------------------

def reply(db, text: str) -> list[dict] | None:
    """What to send back for a plain-words message, or None when it isn't one of these (the caller answers it)."""
    from . import tgui
    t = (text or "").strip()
    low = t.lower().rstrip("?!. ")
    if not low:
        return None

    m = re.match(r"(?:please )?remember(?: that)? (.+)", t, re.I)
    if m:
        mem = memory()
        mem["notes"] = [n for n in mem["notes"] if n.lower() != m.group(1).lower()] + [m.group(1).strip()]
        _save(mem)
        return [{"text": f"📝 Noted: {m.group(1).strip()}\nSay /profile to see everything I remember."}]
    m = re.match(r"forget (?:that )?(.+)", t, re.I)
    if m:
        mem, gone = memory(), m.group(1).strip().lower()
        kept = [n for n in mem["notes"] if gone not in n.lower()]
        hide = [h for h in mem["hide"] if gone not in h.lower()]
        if len(kept) == len(mem["notes"]) and len(hide) == len(mem["hide"]):
            return [{"text": "I don't have that in my notes. /profile shows what I remember."}]
        mem.update(notes=kept, hide=hide)
        _save(mem)
        return [{"text": "🗑 Forgotten."}]
    m = re.match(r"(?:don'?t|do not|never|stop) show(?:ing)?(?: me)?(?: jobs from| any)? (.+)", t, re.I)
    if m and not re.search(NUMBER, m.group(1).lower()):
        mem = memory()
        name = re.sub(r"\s*(jobs?|again)$", "", m.group(1).strip(), flags=re.I)
        mem["hide"] = sorted(set(mem["hide"]) | {name})
        _save(mem)
        return [{"text": f"🙈 OK, I won't show jobs from {name}. Say \"show {name} again\" to undo."}]
    m = re.match(r"show (.+?) again$", t, re.I)
    if m:
        mem = memory()
        mem["hide"] = [h for h in mem["hide"] if h.lower() != m.group(1).strip().lower()]
        _save(mem)
        return [{"text": f"👀 OK, {m.group(1).strip()} jobs will show again."}]
    m = re.match(r"pause(?: for)?(?: (a|one|\d+))? ?(day|week|month)?s?", low)
    if m and low.startswith("pause"):
        n = 1 if (m.group(1) or "a") in ("a", "one") else int(m.group(1))
        days = {"day": 1, "week": 7, "month": 30}.get(m.group(2) or "week", 7) * n
        mem = memory()
        mem["paused_until"] = (date.today() + timedelta(days=days)).isoformat()
        _save(mem)
        return [{"text": f"⏸ Paused: no morning messages until {mem['paused_until']}. Say <b>resume</b> any time.", "html": True}]
    if low in ("resume", "unpause", "start again", "continue"):
        mem = memory()
        mem["paused_until"] = ""
        _save(mem)
        return [{"text": "▶️ Back on: you'll get the morning jobs again."}]

    if re.search(r"\b(waiting|pending|to approve|to check|my queue)\b", low):
        return waiting_list(db)
    if re.search(r"\b(how am i doing|status|progress|this week|my week|stats|summary)\b", low):
        return status(db)
    if low in ("profile", "my profile", "what do you know", "what do you know about me"):
        return profile_text()

    verb = re.match(r"(show|open|see|view|check|apply(?: to| for)?|send|submit|skip|not for me|later|tomorrow|cv for|make (?:my |a )?cv for)\b", low)
    if verb or re.fullmatch(NUMBER + r"|(?:the )?" + NUMBER, low):
        job = _pick(db, low)
        word = verb.group(1) if verb else "show"
        if job is None and (re.search(NUMBER, low) or re.search(r"\b(it|that|this)\b", low) or not verb):
            return [{"text": "Which job? Say <b>find jobs</b> first, then <b>show 1</b>.", "html": True}]
        if job is not None:
            _put("_current", job.id)
            if word.startswith(("apply", "send", "submit")):
                v = job.cv_versions[0] if job.cv_versions else None
                if not v:
                    return tgui.on_tap(db, f"cv:{job.id}")
                if v.status == "Awaiting Review":
                    return tgui.cv_messages(job)
                return tgui.apply_step(db, job)
            if word in ("skip", "not for me"):
                return tgui.on_tap(db, f"no:{job.id}")
            if word in ("later", "tomorrow"):
                return tgui.on_tap(db, f"lt:{job.id}")
            if "cv" in word:
                return tgui.on_tap(db, f"cv:{job.id}")
            return [tgui.card(job)]

    if re.search(r"\b(find|search|look for|any|show me|get me|list)\b.*\b(jobs?|roles?|openings?|vacanc\w*|positions?)\b", low) \
            or re.match(r"(odoo|erp|python|functional|technical|remote)\b.*\bjobs?\b", low) or low in ("jobs", "new jobs") \
            or re.match(r"(jobs?|openings?|roles?|vacancies) (in|at|near|for|from)\b", low):
        return find(db, low)
    return None


EXAMPLES = ("Try:\n• find Odoo jobs in Chennai\n• show 2\n• apply to it\n• what's waiting\n• how am I doing\n"
            "• remember I won't relocate\n• don't show Acme\n• pause for a week")


# --- setting up by chatting (/setup) ------------------------------------------------------------------------------

# Your CV first (a file: on_document in app/tgui.py), then the web's first-run questions one at a time. The answers
# are kept until the last one and saved together by the same function as the web page (app/firstrun.py).

SETUP = [  # (what the answer is, the question)
    ("cv", "Send me your CV as a file, PDF or DOCX (up to 10 MB), and I'll fill in your profile from it.\n"
           "(tap 📎, choose the file and send it; or say skip)"),
    ("roles", "Which job titles do you want? Separate them with commas.\n(for example: Odoo Functional Consultant, ERP Consultant)"),
    ("places", "Where do you want to work, best first? Cities, countries or Remote, with commas.\n(for example: Chennai, Remote, Dubai)"),
    ("countries", "Where can you work without a visa? The country you live in first.\n(for example: India)"),
    ("mode", "How do you want to work?"),
    ("pay", "What pay a year do you want? The least, then what you aim for."),
    ("notice", "When can you start? Your notice period.\n(for example: immediate joiner, or 30 days)"),
    ("goal", "How many applications a week is your goal?\n(a number, for example 10)"),
]
SKIP_WORDS = ("skip", "same", "-")


def _defaults() -> dict:
    """What's there now, from the CV waiting to be checked or else the profile (as the web page shows it)."""
    from . import cvimport
    from . import main as web
    from .profile import load_profile
    draft = cvimport.load_draft()
    return web.search_defaults(draft["profile"] if draft else load_profile())


WISH = ("Last question: <b>which job, and where?</b> One sentence is enough.\n"
        "(for example: Odoo Developer or ERP Consultant in Chennai, or remote)")


def parse_wish(text: str) -> dict:
    """"Odoo Developer or ERP Consultant in Chennai, or remote" → roles and places, the way /setup keeps them.
    Each piece is a place when it reads as one (a city, a country, remote), otherwise a job title."""
    from types import SimpleNamespace
    from .geo import where
    t = re.sub(r"\s+", " ", text or "").strip(" .!")
    roles, places = [], []
    tier = lambda p: where(SimpleNamespace(location=p, work_arrangement=""))["tier"]
    pieces = []
    for piece in re.split(r",|/|;|\bor\b|\s+in\s+", t, flags=re.I):
        parts = [x.strip() for x in re.split(r"\band\b|&", piece, flags=re.I)]
        # "Dubai and Germany" are two places; "Research and Development engineer" stays one title
        pieces += parts if len(parts) > 1 and all(tier(x) != "unknown" for x in parts if x) else [piece]
    for piece in pieces:
        p = piece.strip(" .").strip()
        if not p:
            continue
        kind = tier(p)
        (places if kind != "unknown" else roles).append("Remote" if kind == "remote" and p.lower() in ("remote", "anywhere", "wfh") else p)
    out = {}
    if roles:
        out["roles"] = "\n".join(dict.fromkeys(r[:1].upper() + r[1:] for r in roles))
    if places:
        out["places"] = "\n".join(dict.fromkeys(places))
    return out


def quick_start() -> list[dict]:
    """A brand-new person's first minutes: the CV, then one sentence about the job and place. The rest comes from the
    CV and sensible defaults; /setup goes through every question whenever wanted."""
    _put("_setup", 0)
    _put("_setup_answers", {})
    _put("_quick", True)
    return [{"text": "👋 <b>Hi! I'm Elakku, your free job assistant.</b>\n\nI find jobs that fit you, make a CV for each one, "
                     "and apply when you tap ✅. Nothing goes out without your tap.\n\n<b>Two steps to start:</b>\n"
                     "1️⃣ Send me your CV (tap 📎 and choose the PDF or Word file)\n2️⃣ Tell me which job, and where\n\n"
                     "No CV at hand? Say <b>skip</b>.", "html": True}]


def setup_start() -> list[dict]:
    _put("_setup", 0)
    _put("_setup_answers", {})
    _put("_quick", False)
    return [{"text": "👋 Let's set you up: your CV, then a few questions about the jobs you want. Say <b>skip</b> to keep "
                     "what's there, <b>stop</b> to finish.", "html": True}, _setup_question(0)]


def _setup_question(i: int) -> dict:
    key, text = SETUP[i]
    head = f"<b>{i + 1} of {len(SETUP)}.</b> "
    if key in ("cv", "goal"):
        return {"text": head + _esc(text), "html": True, **({"ask": "Your answer"} if key == "goal" else {})}
    d = _defaults()
    now = {"roles": ", ".join(d["roles"]), "places": ", ".join(d["places"]), "countries": ", ".join(d["countries"]),
           "notice": d["notice"]}.get(key, "")
    if key == "mode":
        return {"text": head + _esc(text) + f"\nNow: {_esc(d['modes'][d['mode']])}. Tap one, or say skip.", "html": True,
                "buttons": [[(name, f"su:{k}")] for k, name in d["modes"].items()]}
    if key == "pay":
        cur = d["currency"]
        text += (f"\nIn {cur}, for example: {'6 to 9 (lakhs)' if cur == 'INR' else '120k to 150k'}. "
                 "Another currency? Write it first, like AED 120k to 150k.")
        if d["pay_min"] or d["pay_target"]:
            now = f"{cur} {d['pay_min'] or '?'} to {d['pay_target'] or '?'}"
    return {"text": head + _esc(text) + (f"\n\nNow: <b>{_esc(now)}</b>. Say skip to keep it." if now else ""), "html": True,
            "ask": "Your answer"}


def _mode(text: str) -> str:
    from . import main as web
    t = text.lower().strip()
    if t in web.WORK_MODES:
        return t
    if "hybrid" in t:
        return "remote_hybrid"
    if "remote" in t or "home" in t:
        return "remote"
    if re.search(r"on.?site|office", t):
        return "onsite"
    return "any" if re.search(r"\b(any|all|either)\b", t) else ""


def _pay(text: str, currency: str) -> dict:
    """"6 to 9", "120k - 150k" or "AED 120000": the least and the aim, in that currency. ValueError when unreadable."""
    from . import pay
    t = text.strip()
    m = re.match(r"([A-Za-z]{3})\b\s*(.*)", t)
    if m and m.group(1).upper() in pay.APPROX_INR:
        currency, t = m.group(1).upper(), m.group(2)
    parts = [x.strip() for x in re.split(r"\s+to\s+|\s*[-–—]\s*", t) if x.strip()]
    if not 1 <= len(parts) <= 2:
        raise ValueError(t)
    for x in parts:
        pay.read(x, currency)
    return {"currency": currency, "pay_min": parts[0], "pay_target": parts[1] if len(parts) > 1 else ""}


def setup_answer(text: str, db=None) -> list[dict]:
    """One answer to /setup's questions. Kept until the last one, then saved like the web's first-run page."""
    from . import settings
    i = _state().get("_setup")
    t = text.strip()
    if i is None or not 0 <= i < len(SETUP):
        _put("_setup", None)
        return [{"text": "Say /setup to start the questions."}]
    if t.lower() in ("stop", "cancel", "done"):
        return _setup_finish(db, stopped=True)
    if _state().get("_quick") and i >= 1:  # the quick start's one question: which job, and where
        wish = parse_wish(t)
        if not wish.get("roles"):
            return [{"text": "Which job? Write the job title too, for example: Odoo Developer in Chennai."}]
        _put("_setup_answers", {**(_state().get("_setup_answers") or {}), **wish})
        _put("_quick", False)
        return _setup_finish(db)
    key = SETUP[i][0]
    answers = _state().get("_setup_answers") or {}
    if t.lower() not in SKIP_WORDS:
        if key == "cv":
            return [{"text": "Send the CV as a file: tap 📎, choose the PDF or DOCX and send it. Or say skip."}]
        if key == "goal":
            if not t.split()[0].isdigit():
                return [{"text": "A number, please (for example 10). Or say skip."}]
            settings.save(weekly_applications=int(t.split()[0]))
        elif key == "mode":
            if not _mode(t):
                return [{"text": "Tap one of the buttons, or say skip."}, _setup_question(i)]
            answers["mode"] = _mode(t)
        elif key == "pay":
            try:
                answers.update(_pay(t, _defaults()["currency"]))
            except ValueError:
                return [{"text": "I couldn't read that as pay a year. Write it like 6 to 9 (lakhs), or 120k to 150k. Or say skip."}]
        elif key in ("roles", "places"):
            answers[key] = "\n".join(x.strip() for x in t.split(","))
        else:
            answers[key] = t
        _put("_setup_answers", answers)
    return setup_go(i + 1, db)


def setup_go(i: int, db=None) -> list[dict]:
    """On to question i, or the end."""
    if i >= len(SETUP):
        return _setup_finish(db)
    _put("_setup", i)
    if _state().get("_quick") and i >= 1:
        return [{"text": "👍"}, {"text": WISH, "html": True}]
    return [{"text": "👍"}, _setup_question(i)]


def setup_tap(db, code: str) -> list[dict]:
    """A button under a /setup question (how you want to work)."""
    i = _state().get("_setup")
    if i is None or not 0 <= i < len(SETUP) or SETUP[i][0] != "mode":
        return [{"text": "That question is already answered. Say /setup to go through them again."}]
    return setup_answer(code, db)


def after_cv() -> list[dict]:
    """After your CV is read: on to the questions, from where /setup is, or from the first for a new profile."""
    from .profile import load_profile
    from .profile_form import is_new_profile
    i = _state().get("_setup")
    if i is None:
        if not is_new_profile(load_profile()):
            return [{"text": "Say /setup to answer the job-search questions too."}]
        _put("_setup_answers", {})
        i = 0
    return setup_go(max(i, 1))[1:]


def _setup_finish(db=None, stopped: bool = False) -> list[dict]:
    from . import cvimport, firstrun
    from .db import SessionLocal
    answers = _state().get("_setup_answers") or {}
    _put("_setup", None)
    if not answers:
        return [{"text": "OK, stopped. Say /setup any time."} if stopped else
                {"text": "✅ All set. Say <b>find jobs</b> to see some, or /profile to check.", "html": True}]
    d = _defaults()
    full = {"roles": "\n".join(d["roles"]), "places": "\n".join(d["places"]), "relocate": "1" if d["relocate"] else "",
            "mode": d["mode"], "currency": d["currency_chosen"], "pay_min": d["pay_min"], "pay_target": d["pay_target"],
            "notice": d["notice"], "countries": ", ".join(d["countries"]), **answers}
    draft = cvimport.load_draft()
    try:
        if draft:  # the CV isn't accepted yet: the answers go with it, and both are saved on Use it
            firstrun.answer(draft["profile"], **full)
            cvimport.save_draft(draft["profile"], draft.get("notes", []))
            _put("_setup_answers", None)
            _put("_search_after_use", True)
            from .tgui import draft_buttons
            return [{"text": "✅ Answers kept with your CV. Tap <b>Use it</b> to save both and find your first jobs, or "
                             "check it on the web first.", "html": True, "buttons": draft_buttons()}]
        own = db is None
        db = db or SessionLocal()
        try:
            started = firstrun.save(db, **full)
        finally:
            if own:
                db.close()
    except ValueError as e:
        if stopped:
            return [{"text": f"OK, stopped. Nothing saved: {e} Say /setup any time."}]
        _put("_setup", 1)
        return [{"text": f"Not saved yet: {e}"}, _setup_question(1)]
    _put("_setup_answers", None)
    if stopped:
        return [{"text": "OK, stopped. Your answers so far are saved. Say /setup any time."}]
    return [{"text": ("✅ All set. " + ("Looking for your first jobs now: they come here in a few minutes."
                                       if started else "A job search is already running: its jobs come here when it ends.")
                      + "\n\nSay <b>find jobs</b> or /swipe, or /profile to check."), "html": True}]
