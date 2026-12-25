"""Numbers in your CV lines. Recruiters skim for figures first: people trained, requests handled, time saved.

Elakku never invents one. It finds the lines in your profile with no figure, asks you once per line with a question
that fits it ("How many people did you train?"), and adds your answer to that line in your profile, where every new
CV takes it from. "Skip" is remembered too, so a line is never asked about twice. The CVs still waiting for your OK
get the new wording in the background; approved CVs are never changed.

On a highlight: "metric" is your answer ("" when skipped); "before" keeps the line as it was, so the waiting CVs
can be updated and the change undone.
"""
import json
import re
import threading

from .config import log
from .profile import highlights, load_profile, save_profile

# Version numbers and years aren't measures: "Odoo 16", "Python 3.11", "2023".
_NOT_A_MEASURE = re.compile(r"\b(odoo|python|postgresql|postgres|v|version|ubuntu|windows|html|es)\s?\d+(\.\d+)*\b"
                            r"|\b(19|20)\d{2}\b", re.I)

QUESTIONS = [  # (what the line is about, the question, an example answer); the first that fits wins
    (r"replaced manual|cut manual|paperwork|automat",
     "How much time does it save, or how many requests go through it?", "about 150 requests a month"),
    (r"\btrain|\bsessions?\b|\bsops?\b|onboard", "How many people did you train, or how many sessions or SOPs?",
     "about 40 users in 5 teams"),
    (r"dashboard|\breports?\b|reporting", "How many people use it, or how often?", "used weekly by 8 managers"),
    (r"master data|duplicates|\bclean|migrat|import", "How many records?", "4,000+ contacts and products"),
    (r"plan each|releases?\b|deploy", "How many changes or releases, and how often?", "30+ releases a year"),
    (r"portal|directory|\bapi\b|endpoints?", "How many users, endpoints or screens?", "used by 120 employees"),
    (r"access rights|role-based|\broles?\b|logins?", "How many users or roles does it cover?", "45 users in 9 roles"),
    (r"\bsupport\b|tickets?|debug|issues?", "How many users, or how many issues a week or month?", "60+ users, about 20 issues a week"),
    (r"traceab|serial|variants?|products?", "How many products, items or orders?", "2,000+ variants"),
    (r"built|customi|extend|addons?|modules?|components?",
     "How many modules, screens or users?", "6 modules used by 50 people"),
]
GENERIC = ("Is there a number for this: people, records, time saved, or how often?", "used by 30 people")


def measured(text: str) -> bool:
    """The line has a real figure (a count, a percentage, time), not just a version number or a year."""
    return bool(re.search(r"\d", _NOT_A_MEASURE.sub(" ", text or "")))


def question_for(*texts: str) -> tuple[str, str]:
    """The question for a line: judged on the CV's short wording first, then the full line."""
    for text in texts:
        for rx, q, example in QUESTIONS:
            if text and re.search(rx, text, re.I):
                return q, example
    return GENERIC


def lacking(profile: dict) -> list[dict]:
    """The lines with no figure that you haven't answered or skipped yet, latest job first."""
    out = []
    for ji, job in enumerate(profile.get("employment") or []):
        for hi, h in enumerate(highlights(job)):
            if "metric" in h or measured(h["text"]) or measured(h.get("short", "")):
                continue
            q, example = question_for(h.get("short", ""), h["text"])
            out.append({"job": ji, "h": hi, "company": job.get("company", ""), "text": h.get("short") or h["text"],
                        "question": q, "example": example})
    return out


def added(profile: dict) -> list[dict]:
    """The lines you've added a number to, for the page's undo list."""
    return [{"job": ji, "h": hi, "company": job.get("company", ""), "text": h.get("short") or h["text"], "metric": h["metric"]}
            for ji, job in enumerate(profile.get("employment") or []) for hi, h in enumerate(highlights(job)) if h.get("metric")]


def counts(profile: dict) -> tuple[int, int]:
    """(lines with a figure, all lines) in the profile."""
    hs = [h for job in profile.get("employment") or [] for h in highlights(job)]
    return sum(1 for h in hs if measured(h.get("short") or h["text"])), len(hs)


def with_fact(line: str, fact: str) -> str:
    return f"{line.rstrip(' .')} ({fact})."


def check_fact(fact: str) -> str:
    """Why this answer can't be used as it is, or "" when it can."""
    fact = fact.strip()
    if not re.search(r"\d", fact):
        return "Write the number with digits, for example: 25 users"
    if not re.search(r"[A-Za-z%₹$€+]", fact):
        return f"{fact} what? Add what it counts, for example: {fact} users"
    if len(fact) > 60:
        return "Keep it short: the number and what it counts (under 60 characters)."
    return ""


def _highlight(profile: dict, ji: int, hi: int) -> dict:
    job = profile["employment"][ji]
    hs = job.setdefault("highlights", [])
    if not isinstance(hs[hi], dict):
        hs[hi] = {"text": hs[hi], "tags": []}
    return hs[hi]


def add(ji: int, hi: int, fact: str, line: str = "") -> dict:
    """Add your figure to one line of your profile. `line`: your own wording of the CV line with it (optional).
    Raises ValueError with what to fix."""
    fact = re.sub(r"\s+", " ", fact).strip().strip(".()")
    problem = check_fact(fact)
    if problem:
        raise ValueError(problem)
    profile = load_profile()
    try:
        h = _highlight(profile, ji, hi)
    except (IndexError, KeyError):
        raise ValueError("That line isn't in your profile any more.")
    if "before" not in h:
        h["before"] = {"text": h["text"], "short": h.get("short", "")}
    line = re.sub(r"\s+", " ", line).strip()
    digits = re.findall(r"\d+", fact)
    if line and not all(d in line for d in digits):
        raise ValueError("Your wording of the line lost the number. Keep the number in it.")
    h["text"] = with_fact(h["before"]["text"], fact)
    if h["before"]["short"] or line:
        h["short"] = line or with_fact(h["before"]["short"], fact)
    h["metric"] = fact
    save_profile(profile)
    return h


def skip(ji: int, hi: int) -> None:
    """No number for this line: never asked about again."""
    profile = load_profile()
    try:
        h = _highlight(profile, ji, hi)
    except (IndexError, KeyError):
        return
    h.setdefault("metric", "")
    save_profile(profile)


def undo(ji: int, hi: int) -> None:
    """Put the line back the way it was, and ask about it again."""
    profile = load_profile()
    try:
        h = _highlight(profile, ji, hi)
    except (IndexError, KeyError):
        return
    before = h.pop("before", None)
    h.pop("metric", None)
    if before:
        back = {h["text"]: before["text"]}
        if h.get("short"):
            back[h["short"]] = before.get("short") or before["text"]
        h["text"] = before["text"]
        if before.get("short"):
            h["short"] = before["short"]
        else:
            h.pop("short", None)
    save_profile(profile)
    if before:
        refresh_later(back)  # the waiting CVs go back to the old wording too


# --- the CVs waiting for your OK ----------------------------------------------------------------------------------

def refresh_waiting(db, profile: dict | None = None, extra: dict | None = None) -> int:
    """Swap the old wording for the new in every CV still waiting for your OK, and re-make its PDFs. Approved CVs
    keep what you approved. `extra`: more {old line: new line} swaps (an undo). Returns how many CVs changed."""
    from . import cvdoc
    from .db import CVVersion
    from .packages import save_edits
    profile = profile or load_profile()
    swaps = dict(extra or {})
    for job in profile.get("employment") or []:
        for h in highlights(job):
            if h.get("metric") and h.get("before"):
                line = h.get("short") or h["text"]  # what a new CV prints for this highlight
                swaps[h["before"]["text"]] = h["text"] if h["before"].get("short") else line
                if h["before"].get("short"):
                    swaps[h["before"]["short"]] = line
    swaps = {old: new for old, new in swaps.items() if old != new}
    if not swaps:
        return 0
    changed = 0
    for v in db.query(CVVersion).filter(CVVersion.status == "Awaiting Review").all():
        if not v.doc_json:
            continue
        doc = json.loads(v.doc_json)
        hit = False
        for s in doc["sections"]:
            if s["key"] != "experience":
                continue
            for job in s["items"]:
                for b in job["bullets"]:
                    if b["text"] in swaps:
                        b["text"] = swaps[b["text"]]
                        hit = True
        if not hit:
            continue
        try:
            if cvdoc.page_count(doc, 1) > 1:
                cvdoc.fit_one_page(doc)  # the longer lines mustn't push the 1-page CV onto a second page
        except Exception as e:  # no PDF engine here: the CV's own page check will say if it runs over
            log.warning("Couldn't count the 1-page CV's pages: %s", e)
        save_edits(db, v, doc)
        changed += 1
    return changed


_lock = threading.Lock()
_run = {"running": False, "again": False, "extra": {}}


def refresh_later(extra: dict | None = None) -> None:
    """refresh_waiting in the background (re-making PDFs takes a few seconds per CV); one run at a time."""
    with _lock:
        _run["extra"].update(extra or {})
        if _run["running"]:
            _run["again"] = True
            return
        _run["running"] = True

    def run():
        from .db import SessionLocal
        while True:
            with _lock:
                extra, _run["extra"] = _run["extra"], {}
            db = SessionLocal()
            try:
                n = refresh_waiting(db, extra=extra)
                if n:
                    log.info("Numbers added to %s waiting CV(s)", n)
            except Exception as e:
                log.warning("Updating the waiting CVs failed: %s", e)
            finally:
                db.close()
            with _lock:
                if not _run["again"]:
                    _run["running"] = False
                    return
                _run["again"] = False

    threading.Thread(target=run, daemon=True, name="cv-numbers").start()


# --- asking in Telegram ("numbers") -------------------------------------------------------------------------------

def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _ask(item: dict, left: int) -> dict:
    return {"text": (f"📈 <b>{_esc(item['company'])}</b> · {left} line{'s' if left != 1 else ''} to go\n\n"
                     f"“{_esc(item['text'])}”\n\n<b>{_esc(item['question'])}</b>\n(for example: {_esc(item['example'])})\n\n"
                     "👉 Type it, or say <b>skip</b> (no number for this one) or <b>stop</b>."),
            "html": True, "ask": item["example"]}


def chat_start() -> list[dict]:
    from .chat import _put
    todo = lacking(load_profile())
    if not todo:
        have, total = counts(load_profile())
        return [{"text": f"✅ Nothing to ask: {have} of {total} lines on your CV have a number, and you've answered the rest."}]
    _put("_numbers", True)
    return [{"text": ("Recruiters look for numbers first. I'll show each CV line that has none and ask one question. "
                      "Only real figures, roughly is fine. Each line is asked about once."), "html": True},
            _ask(todo[0], len(todo))]


def chat_answer(text: str) -> list[dict]:
    from .chat import _put
    t = text.strip()
    todo = lacking(load_profile())
    if t.lower() in ("stop", "cancel", "done") or not todo:
        _put("_numbers", None)
        refresh_later()
        return [{"text": "OK, stopped. Your waiting CVs are being updated with what you added. Say <b>numbers</b> to carry on later.",
                 "html": True}]
    item = todo[0]
    if t.lower() in ("skip", "no", "none", "-", "n/a"):
        skip(item["job"], item["h"])
        reply = "⏭ Skipped."
    else:
        try:
            h = add(item["job"], item["h"], t)
        except ValueError as e:
            return [{"text": str(e)}]
        reply = f"✅ Now: “{_esc(h.get('short') or h['text'])}”"
    todo = lacking(load_profile())
    if not todo:
        _put("_numbers", None)
        refresh_later()
        return [{"text": reply + "\n\n🎉 That's every line. Your waiting CVs are being updated now; new CVs use the numbers too.",
                 "html": True}]
    return [{"text": reply, "html": True}, _ask(todo[0], len(todo))]
