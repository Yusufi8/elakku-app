"""Elakku applies on a company's own application form by itself, on the laptop. A browser in the background opens the
job's apply page and fills it with the same filler the extension uses (extension/page.js): your details, your saved
answers, the job's answers and your approved CV. You get a picture of the filled form and the questions it couldn't
answer. Only when you approve does it open the form again, fill it with your answers too, run the extension's checks
(no CAPTCHA, no sign-in box, no error, nothing required left empty: trySubmit), press Submit once, and keep the page
that follows as proof.

Never twice for the same job: each submit is written down as "submitting" before the click (data/form_submits.json),
like the email send ledger. Online there's no browser to run (Render's 512 MB), so this is laptop-only.
"""
import base64
import difflib
import json
import re
import threading
from datetime import datetime

from .config import DATA_DIR, HOSTED, OUTPUT_DIR, ROOT, log

PAGE_JS = ROOT / "extension" / "page.js"
LEDGER = DATA_DIR / "form_submits.json"
SHOTS = OUTPUT_DIR / "form-previews"
ROLE_QUESTION = re.compile(r"which (role|position|job|opening)|position (applied|applying)|role (applied|applying)|"
                           r"applying for|job title you", re.I)
# What the form will send: every box Elakku filled, and the page's own dropdowns (often already on the right choice).
FILLED_JS = """() => [...new Set(document.querySelectorAll('[data-elakku], form select'))].filter((el) => !el.disabled && (el.offsetParent !== null || el.type === 'file')).map((el) => ({
  q: (el.dataset.elakkuQ || [...(el.labels || [])].map((l) => l.innerText).join(' ') || el.name || '').replace(/\\s+/g, ' ').trim(),
  a: el.type === 'file' ? (el.files && el.files[0] ? el.files[0].name : '')
     : el.tagName === 'SELECT' ? (el.selectedIndex >= 0 ? el.options[el.selectedIndex].text.trim() : '')
     : el.type === 'radio' || el.type === 'checkbox' ? (el.checked ? 'Yes' : '') : String(el.value || '').trim()
})).filter((x) => x.a)"""


def available() -> bool:
    """Can this Elakku fill forms by itself: on the laptop, with the background browser installed. The online version
    on Render can't (no room for a browser), but the same online version run on your own computer can
    (ELAKKU_LOCAL_BROWSER, set by the gateway there: app/hosted/workspaces.py)."""
    from .config import on_computer
    if not on_computer():
        return False
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return False
    return True


# --- the ledger -----------------------------------------------------------------------------------------------

def _log() -> list:
    try:
        return json.loads(LEDGER.read_text())
    except (FileNotFoundError, ValueError):
        return []


def _write(entries: list) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    LEDGER.write_text(json.dumps(entries, indent=1))


def submitted_for(job_id: int) -> dict | None:
    """The last submit that reached the Submit button for this job (not one stopped by the checks)."""
    done = [e for e in _log() if e.get("job_id") == job_id and e.get("status") in ("submitting", "submitted", "uncertain")]
    return done[-1] if done else None


# --- filling --------------------------------------------------------------------------------------------------

def _role_answer(question: str, options: list[str], title: str) -> str:
    """"Which role are you applying for?" with a list: the option closest to the job's title."""
    if not options or not ROLE_QUESTION.search(question):
        return ""
    best = max(options, key=lambda o: difflib.SequenceMatcher(None, o.lower(), title.lower()).ratio())
    return best if difflib.SequenceMatcher(None, best.lower(), title.lower()).ratio() >= 0.6 else ""


def _cv_file(job):
    return _cv_choice(job)[1]


def _cv_choice(job) -> tuple[str, object]:
    """The CV a form gets, as (its files_json key, path): the approved version's 2-page PDF, else its 1-page one."""
    from .packages import output_path
    v = next((v for v in job.cv_versions if v.status == "Approved"), None) or \
        next((v for v in sorted(job.cv_versions, key=lambda v: v.id, reverse=True)), None)
    files = json.loads(v.files_json or "{}") if v else {}
    for key in ("cv_2page_pdf", "cv_1page_pdf"):
        if files.get(key):
            p = output_path(files[key])
            if p.is_file():
                return key, p
    return "", None


def _fill(page, data: dict, yours: dict, title: str, match, cv) -> dict:
    """Fill the open page: details, then typed and saved answers (`match(questions)` gives {question: answer} from
    your saved answers), then dropdowns and the CV (`cv`: (file name, bytes) or None)."""
    page.add_script_tag(path=str(PAGE_JS))
    r = page.evaluate("(d) => fillPage(d)", data)
    found, rest = {}, []
    for item in r.get("ask") or []:
        a = yours.get(item["q"]) or _role_answer(item["q"], item.get("options") or [], title)
        if a:
            found[item["q"]] = a
        else:
            rest.append(item)
    if rest:
        found.update({q: a for q, a in (match(rest) or {}).items() if a})
    if found:
        again = page.evaluate("(d) => fillPage(d)", {**data, "memory": found, "prior": len(r.get("filled") or [])})
        r = {**again, "filled": (r.get("filled") or []) + (again.get("filled") or [])}
    if r.get("combos"):
        c = page.evaluate("(c) => fillCombos(c)", r["combos"])
        r["needs"] = (r.get("needs") or []) + (c.get("failed") or [])
    if r.get("fileBoxes") and cv:
        page.evaluate("([b, n]) => attachFile(b, n)", [base64.b64encode(cv[1]).decode(), cv[0]])
    page.evaluate("() => { const b = document.getElementById('elakku-banner'); if (b) b.remove(); }")
    return r


def _picture(page) -> bytes:
    chosen = page.locator("form[data-elakku-form]")
    form = chosen.first if chosen.count() else page.locator("form:has(input, textarea, select)").first
    try:
        return (form if form.count() else page).screenshot(type="jpeg", quality=70)
    except Exception:  # the form is hidden or moved: the whole page instead
        return page.screenshot(type="jpeg", quality=70, full_page=True)


def run(url: str, data: dict, yours: dict, title: str, match, cv=None, send: bool = False, before_click=None) -> dict:
    """The browser part, with no database, so the laptop can also run it for the online Elakku (app/worker.py).
    send=False: fill and take a picture -> {"url", "filled", "ask", "blockers", "picture": bytes}.
    send=True: fill and press Submit after the checks -> {"submitted", "reasons", "text", "picture"};
    `before_click()` runs just before the click (to write the ledger)."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser, page = _open(pw, url)
        try:
            refused = blocked(page)
            why = GONE.format(code=gone(page)) if gone(page) else BLOCKED.format(what=refused) if refused else ""
            if why:  # honest about it, instead of "no form found"
                return ({"submitted": False, "reasons": [why], "text": "", "picture": b""} if send
                        else {"url": url, "filled": [], "ask": [], "blockers": [why], "picture": _picture(page), "emails": []})
            _find_application(page)
            blockers = _blockers(page)
            if not page.evaluate("() => pickApplyForm().found"):
                blockers.append(NOT_APPLICATION)
            if send and blockers:
                return {"submitted": False, "reasons": blockers, "text": "", "picture": b""}
            no_form = "Elakku found no application form on this page" in blockers or NOT_APPLICATION in blockers
            r = {} if no_form else _fill(page, data, yours, title, match, cv)
            if not send:
                filled = page.evaluate(FILLED_JS) if r else []
                have = {f["q"] for f in filled}
                ask = [a for a in (r.get("ask") or []) if a["q"] not in have and not yours.get(a["q"])]
                return {"url": url, "filled": filled, "ask": ask, "blockers": blockers, "picture": _picture(page),
                        "emails": page.evaluate(EMAILS_JS)}
            host = re.sub(r"^www\.", "", page.url.split("/")[2])
            if before_click:
                before_click()
            before = set(page.inner_text("body").splitlines())
            result = page.evaluate("([h]) => trySubmit(0, h, true)", [host])
            if not result.get("submitted"):
                return {"submitted": False, "reasons": result.get("reasons") or ["the form wasn't ready"], "text": "", "picture": b""}
            page.wait_for_timeout(6000)
            after = page.inner_text("body")
            # What the page said after the click: the lines that weren't there before (the thank-you, or an error)
            new = "\n".join(line for line in after.splitlines() if line.strip() and line not in before)
            return {"submitted": True, "reasons": [], "text": (new + "\n---\n" + after)[:6000], "new": new[:2000],
                    "picture": page.screenshot(type="jpeg", quality=60)}
        finally:
            browser.close()


def keep_picture(job_id: int, kind: str, data: bytes) -> str:
    """Save a form picture under output/form-previews; returns its path under output/."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    path = SHOTS / f"job-{job_id}-{kind}-{datetime.now():%Y%m%d-%H%M%S}.jpg"
    path.write_bytes(data)
    return str(path.relative_to(OUTPUT_DIR))


def _open(pw, url: str):
    browser = pw.chromium.launch()
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    response = page.goto(url, wait_until="domcontentloaded", timeout=45000)
    _STATUS[id(page)] = response.status if response else 0
    try:
        page.wait_for_load_state("networkidle", timeout=10000)
    except Exception:
        pass  # pages that keep loading (chat widgets, trackers): fill what's there
    page.wait_for_timeout(1500)
    return browser, page


# Hiring addresses printed on the page (hr@, careers@, jobs@…): the email to send to when the form can't be used
EMAILS_JS = r"""() => [...new Set((document.body.innerText.match(/[\w.+-]+@[\w-]+(\.[\w-]+)+/g) || [])
  .filter((e) => /^(hr|careers?|jobs?|recruit\w*|talent|hiring|people)[.@_-]/i.test(e)))].slice(0, 3)"""
NOT_APPLICATION = ("this page has a contact or booking form, not the job application: Elakku won't fill it. Open the "
                   "job and apply there, or send it by email")


BLOCKED = ("this site blocks automatic browsers (it answered \"{what}\"), so Elakku can't fill its form. Apply there "
           "yourself with the CV, or send it by email")
BLOCK_PAGE = re.compile(r"^\s*(403 forbidden|access denied|request forbidden|attention required|just a moment|"
                        r"forbidden|you have been blocked|are you a robot|verify you are human)", re.I)


_STATUS: dict[int, int] = {}  # the job page's HTTP status, by page
GONE = "the job page is gone (the site answered {code}): the job is most likely closed. Mark it Not for me, or apply by email"


def gone(page) -> int:
    """404 or 410: the posting was taken down."""
    code = _STATUS.get(id(page), 0)
    return code if code in (404, 410) else 0


def blocked(page) -> str:
    """The site refused the browser (a 403 page, Cloudflare's check): what it said, else ""."""
    try:
        title = (page.title() or "").strip()
        first = (page.inner_text("body") or "").strip().splitlines()[:1]
    except Exception:
        return ""
    for text in [title] + first:
        if BLOCK_PAGE.match(text or ""):
            return text.strip()[:60]
    return ""


def _find_application(page) -> None:
    """Get to the job's application form: if the page has none but has an Apply link or button, follow it. Odoo's job
    pages (most Odoo partners' sites: /jobs/…) link to their form at /jobs/apply/<id>: followed first, because the
    page's own search or newsletter form would otherwise be taken for it."""
    odoo = page.evaluate("""() => { const a = [...document.querySelectorAll('a[href*="/jobs/apply/"]')][0];
                                  return a ? a.href : ''; }""")
    if odoo and "/jobs/apply/" not in page.url:
        page.goto(odoo, wait_until="domcontentloaded", timeout=45000)
        try:
            page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:
            pass
        page.wait_for_timeout(1000)
        page.add_script_tag(path=str(PAGE_JS))
        return
    page.add_script_tag(path=str(PAGE_JS))
    if page.evaluate("() => pickApplyForm().found && document.querySelectorAll('form').length > 0"):
        return
    step = page.evaluate("() => applyStep()")
    if step.get("kind") == "link":
        page.goto(step["href"], wait_until="domcontentloaded", timeout=45000)
    elif step.get("kind") != "clicked":
        return
    try:
        page.wait_for_load_state("networkidle", timeout=10000)
    except Exception:
        pass
    page.wait_for_timeout(1500)
    page.add_script_tag(path=str(PAGE_JS))


def _blockers(page) -> list[str]:
    out = []
    if page.locator("iframe[src*=captcha], iframe[src*=hcaptcha], iframe[src*=turnstile], .g-recaptcha, .h-captcha, "
                    ".cf-turnstile, [data-sitekey]").count():
        out.append("the form has a CAPTCHA: Elakku won't get past it, so this one is yours to send")
    if page.locator("input[type=password]:visible").count():
        out.append("the page asks you to sign in: Elakku never signs in for you")
    if not page.locator("form input:visible, form textarea:visible, input[type=email]:visible").count():
        out.append("Elakku found no application form on this page")
    return out


def _matcher(db, company: str, job=None):
    """Answers for the form's open questions: your saved answers first (app/answers.py), then, for a job, what the
    AI drafts from your profile (app/drafts.py), which you see on the picture before Submit."""
    from . import answers as memory

    def match(asks):
        found = {a["q"]: memory.match(db, a["q"], company, a.get("options") or []) for a in asks}
        rest = [a for a in asks if not found.get(a["q"])]
        if job is not None and rest:
            from . import drafts
            from .profile import load_profile
            try:
                found.update(drafts.answer(load_profile(), job, rest))
            except Exception as e:  # the AI is extra: without it the questions come to you
                log.info("No AI answers for job %s: %s", job.id, e)
        return found
    return match


def drafted_for(job) -> dict:
    """The AI's answers for this job's form, as shown on its picture."""
    from . import drafts
    return drafts.kept(job.id)


def _cv(job):
    """The CV a form gets, as (the name the employer sees, bytes): "Asha Rao - Senior Odoo Developer.pdf"."""
    from .cvpics import send_name
    from .profile import load_profile
    path = _cv_file(job)
    if not path:
        return None
    try:
        name = send_name(load_profile().get("name") or "", job.title)
    except Exception:  # no profile yet: the file's own name
        name = path.name
    return name, path.read_bytes()


def preview(db, job, yours: dict | None = None) -> dict:
    """Fill the form without sending it. Returns {"filled": [{q, a}], "ask": [{q, options}], "blockers", "shot",
    "url"}: what you check before approving."""
    from .extension_api import fill
    url = job.apply_url or job.job_url
    r = run(url, fill(url=url, job_id=job.id, db=db), yours or {}, job.title or "", _matcher(db, job.company or "", job), _cv(job))
    picture = r.pop("picture")
    if any(b.startswith("the job page is gone") for b in r.get("blockers") or []) and db is not None:
        job.verify_state, job.verify_note = "expired", "the job page is gone (found while filling its form)"
        db.commit()  # it leaves the queue: nothing to approve for a closed job
    return {**r, "drafted": drafted_for(job), "shot": keep_picture(job.id, "preview", picture) if picture else ""}


def record(db, job, yours: dict, text: str, picture: bytes, new: str | None = None) -> str:
    """After Submit: keep the proof, your answers, and the job as applied. Returns what to tell you."""
    from . import proof
    from .answers import learn
    from .tracking import cv_sent, mark_applied
    ok = proof.save(db, job, text, base64.b64encode(picture).decode() if picture else "", new=new)
    for q, a in yours.items():
        if a.strip():
            learn(db, q, a.strip(), job.company or "")
    mark_applied(db, job, "company_website", cv_version=cv_sent(job, _cv_choice(job)[0]),
                 note="submitted by Elakku on the company's form after your approval")
    log.info("Submitted the form for job %s (%s)", job.id, "confirmed" if ok else "not confirmed")
    if ok:
        return "Applied: Elakku submitted the form and the page confirmed it. The proof is on the job's Track tab."
    return ("Elakku pressed Submit, but the page didn't clearly say it arrived. Look at the proof on the job's Track tab; "
            "Elakku won't press Submit again for this job.")


_claims = threading.Lock()


def claim(job_id: int, url: str) -> None:
    """Take this job's one Submit, or raise ValueError when it was already taken (or sent)."""
    with _claims:
        earlier = submitted_for(job_id)
        if earlier:
            raise ValueError(f"Elakku already pressed Submit on this form on {earlier['at'][:10]}: it never sends twice.")
        mark(job_id, url, "submitting")


def mark(job_id: int, url: str, status: str, reasons=None) -> None:
    """Write (or update) this job's latest ledger entry."""
    entries = _log()
    last = next((e for e in reversed(entries) if e.get("job_id") == job_id), None)
    if status == "submitting" or not last:
        entries.append({"job_id": job_id, "url": url, "at": datetime.now().isoformat(timespec="seconds"), "status": status})
    else:
        last["status"] = status
        if reasons:
            last["reasons"] = reasons
    _write(entries)


def submit(db, job, yours: dict) -> str:
    """Fill the form with your answers and press Submit once, after the extension's checks. Returns what happened;
    raises ValueError with the reason when nothing was sent."""
    from . import settings
    from .extension_api import fill
    url = job.apply_url or job.job_url
    yours = {**drafted_for(job), **(yours or {})}  # the AI's answers you saw on the picture, then your own
    if settings.test_mode():  # filled again with your answers, never submitted: nothing reaches the employer
        from . import approve
        approve.start_preview(job.id, yours, notify=True)
        return "🧪 Test mode: the form is filled with your answers but not submitted. A new picture comes in a moment."
    claim(job.id, url)  # before the browser even opens: a second tap gets "already", never a second send
    r = run(url, fill(url=url, job_id=job.id, db=db), yours, job.title or "", _matcher(db, job.company or "", job), _cv(job),
            send=True)
    if not r["submitted"]:
        if submitted_for(job.id):  # the checks stopped it after the ledger was written: it may be tried again
            mark(job.id, url, "stopped", r["reasons"])
        raise ValueError("Not sent: " + "; ".join(r["reasons"]) + ".")
    from . import proof
    mark(job.id, url, "submitted" if proof.confirmed(r.get("new") or r["text"]) else "uncertain")
    return record(db, job, yours, r["text"], r["picture"], r.get("new"))
