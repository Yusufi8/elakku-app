"""Elakku web app. Start with ./run.sh (or: .venv/bin/python -m app.main)."""
import json
import os
import re
import secrets
import subprocess
import time
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import quote, unquote, urlsplit

import httpx

from fastapi import Depends, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from starlette.middleware.gzip import GZipMiddleware
from sqlalchemy.orm import Session

from .static_files import CachedStatic
from .config import APP_NAME, DATA_DIR, GATEWAY_SECRET, HOSTED, HOST, ONLINE_URL, PORT, PROJECT_URL, PUBLIC_URL, ROOT, log
from .base_cvs import BASE_CVS, bases_for, choose_base
from .capture import from_link, guess_fields
from .channels import CHANNELS, detect as detect_channel, mailto
from .db import CVVersion, DiscoveryRun, Feedback, Job, SessionLocal, STATUSES, init_db
from .sources import ats
from .discovery import import_alert, is_running, load_config, save_config, source_trouble, start_background
from .exports import to_csv, to_xlsx
from .letters import application_email, follow_up_email, portal_kit, quick_copy, thank_you_email
from . import android, auth, cvcheck, cvdoc, cvimport, display, extension_api, fields, interview, network, notify, offers, referrals, settings, signals
from .ai import ai_status
from .connectors import gmail
from .packages import OUTPUT, generate_base_cvs, generate_package, latest_version, output_path, review, save_edits
from .profile import current_city, experience_claim, experience_months, experience_years, load_profile, save_profile
from .profile_form import SKILL_GROUPS, TAGS as PROFILE_TAGS, apply_profile_form, international_to_text, is_new_profile
from .dedup import dedup_key
from .services import add_job, change_status, rescore, verify_link
from .meaning import level as meaning_level
from .swipe import coverage as skill_coverage, needs_details
from .translate import NAMES as LANG_NAMES
from .tracking import (apply_list, close_no_reply, follow_up_done, insights, mark_applied, no_reply_days, today_queue,
                       week_progress)

from contextlib import asynccontextmanager


@asynccontextmanager
async def lifespan(_app):
    startup()  # defined below; FastAPI's on_event style is deprecated (a warning in every start's log)
    yield


app = FastAPI(title="Elakku", lifespan=lifespan)
app.add_middleware(GZipMiddleware, minimum_size=1000)  # a jobs page is 269 KB as HTML, about 20 KB compressed
app.mount("/static", CachedStatic(directory=ROOT / "app" / "static"), name="static")
app.include_router(extension_api.router)
templates = Jinja2Templates(directory=ROOT / "app" / "templates")
templates.env.filters["fromjson"] = lambda s: json.loads(s) if s else {}
# A base CV's name from its key, for any version ever made (one whose base isn't among today's bases, after a change of
# field, crashed the CVs page: found by tests/test_every_page.py on 25 Dec).
templates.env.filters["base_label"] = lambda key: (BASE_CVS.get(key) or {}).get("label") or (key or "").replace("_", " ").title()
templates.env.filters["day"] = lambda iso: date.fromisoformat(iso[:10]).strftime("%d %b").lstrip("0")  # "2026-11-28" -> "28 Nov"
for _name in ("label", "cv_label", "verdict", "tone", "salary", "posted", "place"):
    templates.env.filters[_name] = getattr(display, _name)
templates.env.filters["flag_label"] = lambda kind: signals.SHORT.get(kind, kind)
templates.env.filters["skills"] = lambda items: __import__("app.tgui", fromlist=["_short"])._short(list(items or []), 8)
templates.env.filters["regex_email"] = lambda text: (re.search(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", text or "") or [""])[0]
# Changes whenever the CSS/JS change, so browsers never keep an old copy.
asset_version = lambda: max(int(f.stat().st_mtime) for f in (ROOT / "app" / "static").iterdir())
templates.env.globals["asset_v"] = asset_version()
templates.env.globals["lang_names"] = LANG_NAMES  # "de" -> "German"
templates.env.globals["coverage"] = skill_coverage  # "Covers 8 of the 10 skills this job asks for"
templates.env.globals["meaning_level"] = meaning_level  # "close to your work"
templates.env.globals["is_odoo"] = fields.is_odoo  # Odoo-only profile fields
templates.env.globals["app_name"] = APP_NAME  # every page, the sign-in page too

# Things that only make sense on your own laptop (passwords for other devices, the laptop's job schedule, AI apps
# started from this folder). Online, the gateway and the server do these jobs instead.
LAPTOP_ONLY = {"/login", "/logout", "/connections/devices"}
# /connections/online: a laptop connecting to an online Elakku. Online it would send the server's Telegram bot to
# whatever address it was given (telegram.hand_over).
LAPTOP_ONLY_PREFIXES = ("/connections/telegram", "/connections/online")

NOT_INTERESTED_REASONS = ["salary too low", "location", "too senior", "not Odoo/ERP", "company", "contract/freelance", "other"]


def reasons_for(profile: dict) -> list[str]:
    from .fields import is_odoo
    return NOT_INTERESTED_REASONS if is_odoo(profile) else [r if r != "not Odoo/ERP" else "not my field" for r in NOT_INTERESTED_REASONS]


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@app.middleware("http")
async def require_sign_in(request: Request, call_next):
    """This computer never needs a password; every other device signs in, and no other website can send changes
    (see auth.py).
    Online, the gateway has already signed the person in; this workspace answers only the gateway."""
    path = request.url.path
    if HOSTED:
        given = request.headers.get("x-elakku-gateway", "")
        if not GATEWAY_SECRET or not secrets.compare_digest(given, GATEWAY_SECRET):
            return Response("Not allowed.", status_code=403)
        if path in LAPTOP_ONLY or any(path.startswith(p) for p in LAPTOP_ONLY_PREFIXES):
            return Response("Not available in the online version.", status_code=404)
        return await call_next(request)
    if not auth.allowed_host(request.headers.get("host", "")):
        return Response("Open Elakku at its own address, such as http://127.0.0.1:8000.", status_code=403)
    if auth.from_other_site(request):
        log.warning("Refused a %s to %s sent by another website (%s)", request.method, path,
                    request.headers.get("origin") or request.headers.get("referer") or "unknown")
        return Response("Elakku refused this change because another website sent it.", status_code=403)
    if auth.is_local(request) or path.startswith("/static/") or path in ("/login", "/sw.js", "/.well-known/assetlinks.json"):
        return await call_next(request)
    if auth.valid_session(request.cookies.get(auth.COOKIE) or request.cookies.get(auth.OLD_COOKIE)):
        return await call_next(request)
    if request.method == "GET":
        return RedirectResponse("/login?next=" + quote(auth.safe_next(path + (f"?{request.url.query}" if request.url.query else ""))),
                                status_code=303)
    return Response("Sign in first.", status_code=401)


def startup() -> None:
    init_db()
    load_profile()
    from .scoring import SCORING_VERSION
    if settings.load()["scoring_version"] != SCORING_VERSION:  # the rules changed: bring every saved score up to date
        from .services import rescore_all_jobs
        db = SessionLocal()
        try:
            log.info("Scoring rules updated: re-scored %s saved jobs", rescore_all_jobs(db))
        finally:
            db.close()
        settings.save(scoring_version=SCORING_VERSION)
    from . import discord_bot, telegram, worker
    telegram.start_polling()
    discord_bot.start()  # Discord too, when its bot is connected (app/discord_bot.py)
    worker.start()  # fills forms for the online Elakku while this laptop is on (app/worker.py)
    worker.watch()  # a connection request waiting for your Connect online
    start_daily_loop()  # the daily search where there is no crontab (Windows) or for the double-click Elakku
    log.info("Elakku started")


def _date(value: str):
    return date.fromisoformat(value) if value else None


def _float(value: str):
    return float(value) if value not in (None, "") else None


def _job_or_404(db: Session, job_id: int) -> Job:
    job = db.get(Job, job_id)
    if not job:
        raise HTTPException(404, "Job not found")
    return job


def waiting_count() -> int:
    """How many jobs wait for you (a CV to approve, or approved and not sent): the Approve tab's number."""
    db = SessionLocal()
    try:
        return db.query(Job).filter(Job.status.in_(("Awaiting Review", "Approved"))).count()
    except Exception:  # a page still shows when the count can't be had
        return 0
    finally:
        db.close()


def _plain(text: str) -> str:
    """A sentence from a lower-case error phrase (worker.plain_error), for the page's message box."""
    return text[:1].upper() + text[1:] + ("" if text.endswith(".") else ".")


def _online_url() -> str:
    """Your online Elakku's address: the one this laptop connected to, else ELAKKU_ONLINE_URL (none by default)."""
    from . import worker
    return worker.load().get("url") or ONLINE_URL


def page(request: Request, name: str, **ctx):
    from . import worker
    return templates.TemplateResponse(request, name, {"statuses": STATUSES, "now_hour": datetime.now().hour, "waiting_n": waiting_count(),
                                                      "helper": worker.helper_only() and {**worker.load(), "online": _online_url()},
                                                      "asset_v": asset_version(), "project_url": PROJECT_URL,
                                                      "apk_url": android.download_url(), "render_url": android.render_deploy_url(), "remote": HOSTED or not auth.is_local(request),
                                                      "reasons": reasons_for(load_profile()), "hosted": HOSTED, "app_name": APP_NAME,
                                                      "inbox": request.headers.get("x-elakku-inbox", "") if HOSTED else "",
                                                      "account": request.headers.get("x-elakku-user", "") if HOSTED else "",
                                                      **ctx})


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request, msg: str = "", db: Session = Depends(get_db)):
    jobs = db.query(Job).all()
    if not jobs and is_new_profile(load_profile()) and not cvimport.load_draft():
        return RedirectResponse("/welcome", status_code=303)  # a fresh install starts with the welcome wizard
    after = lambda s: STATUSES.index(s)
    counts = {
        "discovered": len(jobs),
        "verified": sum(j.verify_state == "active" for j in jobs),
        "high_match": sum((j.score or 0) >= 60 for j in jobs),
        "prepared": sum(after(j.status) >= after("CV Generated") and j.status not in ("Rejected", "Not Interested") for j in jobs),
        "applied": sum(after("Applied") <= after(j.status) <= after("Offer Received") for j in jobs),
        "interviews": sum(j.status in ("Interview Scheduled", "Interview Completed") for j in jobs),
        "offers": sum(j.status == "Offer Received" for j in jobs),
    }
    active = [j for j in jobs if j.status not in ("Rejected", "Not Interested")]
    top = sorted(active, key=lambda j: j.score or 0, reverse=True)[:10]
    due = sorted((j for j in active if j.follow_up_date and j.follow_up_date <= date.today()), key=lambda j: j.follow_up_date)
    profile = load_profile()
    prefs = settings.load()
    last_run = db.query(DiscoveryRun).order_by(DiscoveryRun.started_at.desc()).first()
    from .connectors import gmail
    from .db import EmailEvent
    email_on = gmail.is_connected() or (HOSTED and db.query(EmailEvent).filter(EmailEvent.message_id.like("fwd:%")).count() > 0)
    setup = setup_checklist(profile, jobs, email_on)
    return page(request, "dashboard.html", counts=counts, top=top, due=due, profile=profile,
                years=experience_years(profile), last_run=last_run, running=is_running(),
                queue=today_queue(jobs, bar=prefs["apply_bar"]), week=week_progress(jobs, prefs["weekly_applications"]),
                prefs=prefs, missing_n=len(needs_details(jobs, limit=len(jobs))), new_profile=is_new_profile(profile),
                no_reply_days=no_reply_days, ref_due=referrals.due([c for j in jobs for c in j.contacts]),
                email_pending=gmail.pending(db), gmail_on=email_on, gmail=gmail.load_settings(), gmail_imap=gmail.is_connected(),
                setup=setup, msg=msg, active_jobs=[j for j in jobs if j.status not in ("Rejected", "Not Interested")],
                search_health=search_health(last_run), source_trouble=source_trouble(db), golive=_golive(db), remake=_remake_state(db),
                apply_list=apply_list(jobs, size=max(5, min(10, prefs["weekly_applications"]))),
                today_iso=date.today().isoformat(), interviews=_interviews_soon(db, jobs))


def _remake_state(db) -> dict:
    """For Today: waiting CVs your profile no longer backs (approving them would stop), and a remake running now."""
    from . import remake
    return {"n": remake.known(db) or 0, "running": remake._RUN["running"], "result": remake._RUN["result"]}


@app.post("/cvs/remake")
def cvs_remake():
    """Make the waiting CVs your profile no longer backs again from it, in the background (app/remake.py)."""
    from . import remake
    started = remake.start()
    msg = ("Making those CVs again from your profile: a few minutes. Nothing is sent; they come back to you to approve."
           if started else "They're already being made again.")
    return RedirectResponse("/?msg=" + quote(msg), status_code=303)


def _golive(db) -> dict | None:
    """While test mode is on: where the waiting CVs would go once it's off, for Today's notice (app/golive.py)."""
    if not settings.test_mode():
        return None
    from . import golive
    r = golive.readiness(db)
    return {**r, "text": golive.summary(r)}


def _interviews_soon(db, jobs: list) -> dict:
    """For Today: interviews in the next three days (to prepare for) and booked ones with no time yet (to add it)."""
    from . import stories
    from .notify import interview_times
    soon = []
    for j in stories.upcoming(db):
        days = [t.date() if isinstance(t, datetime) else t for t in interview_times(j.interview_dates)]
        if days and (days[0] - date.today()).days <= 3:
            soon.append(j)
    return {"soon": soon, "no_time": [j for j in jobs if j.status == "Interview Scheduled" and not (j.interview_dates or "").strip()]}


def telegram_linked() -> bool:
    from . import telegram
    return bool(os.environ.get("ELAKKU_TELEGRAM_CHAT") if HOSTED else telegram.load().get("chat_id"))


def _whatsapp_offered() -> bool:
    """Online, when the server has a WhatsApp number: Telegram or WhatsApp, either does the mornings."""
    return HOSTED and os.environ.get("ELAKKU_WHATSAPP_OFFERED") == "1"


def _whatsapp_linked() -> bool:
    from . import whatsapp
    return HOSTED and whatsapp.linked()


def setup_checklist(profile: dict, jobs: list, gmail_connected: bool) -> list[dict]:
    """First-run steps, each checked from real data."""
    return [
        {"label": "Add your details (import your CV, then check them)",
         "done": not is_new_profile(profile) and not profile.get("review_flags"), "href": "/setup" if is_new_profile(profile) else "/profile"},
        {"label": "Connect Gmail for LinkedIn, Indeed and Naukri alerts",
         "done": gmail_connected, "href": "/connections#gmail"},
        {"label": "Get your jobs and approve CVs in Telegram" + (" or WhatsApp" if _whatsapp_offered() else ""),
         "done": telegram_linked() or _whatsapp_linked(),
         "href": "/account#telegram" if HOSTED else "/connections#telegram"},
        *([] if HOSTED else [{"label": "Turn on the daily job search", "done": schedule_status() == "installed", "href": "/discovery"}]),
        {"label": "Approve your first tailored CV", "done": any(v.status == "Approved" for j in jobs for v in j.cv_versions),
         "href": "/jobs"},
        {"label": "Record your first application", "done": any(j.applied_date for j in jobs), "href": "/jobs"},
    ]


@app.get("/jobs", response_class=HTMLResponse)
def job_list(request: Request, q: str = "", status: str = "", min_score: str = "", arrangement: str = "",
             link: str = "", sort: str = "score", pay: str = "", safe: str = "", place: str = "", country: str = "",
             shown: int = 30, db: Session = Depends(get_db)):
    from urllib.parse import urlencode
    from . import geo
    query = db.query(Job)
    if q:
        like = f"%{q}%"
        query = query.filter((Job.title.ilike(like)) | (Job.company.ilike(like)) | (Job.location.ilike(like)))
    if status == "new":
        query = query.filter(Job.status.in_(display.NEW))
    elif status:
        query = query.filter(Job.status == status)
    else:
        query = query.filter(Job.status != "Not Interested")
    if min_score:
        query = query.filter(Job.score >= int(min_score))
    if arrangement:
        query = query.filter(Job.work_arrangement == arrangement)
    if link:
        query = query.filter(Job.verify_state == link)
    order = {"score": Job.score.desc(), "posted": Job.posted_date.desc(), "added": Job.created_at.desc(),
             "salary": Job.salary_max_annual.desc(), "company": Job.company.asc()}.get(sort, Job.score.desc())
    jobs = query.order_by(order).all()
    profile = load_profile()
    flags = {j.id: signals.job_flags(j, profile) for j in jobs}
    if safe:
        jobs = [j for j in jobs if not signals.risky(flags[j.id])]
    if pay:
        jobs = [j for j in jobs if pays_enough(j, profile, stated_only=pay == "stated")]
    hidden = db.query(Job).filter(Job.status == "Not Interested").count()
    f = {"q": q, "status": status, "min_score": min_score, "arrangement": arrangement, "link": link, "sort": sort,
         "pay": pay, "safe": safe, "place": place, "country": country}
    # Where: tabs counted on the jobs the other filters left, then the chosen tab (and country) applied
    tabs, places = geo.tiers(jobs, profile)
    keep = {k: v for k, v in f.items() if v and k not in ("place", "country") and not (k == "sort" and v == "score")}
    for t in tabs:
        t["href"] = "/jobs?" + urlencode({**keep, "place": t["key"]})
        for i, (name, n) in enumerate(t.get("countries", [])):
            t["countries"][i] = (name, n, "/jobs?" + urlencode({**keep, "place": "abroad", "country": name}))
    all_href = "/jobs" + ("?" + urlencode(keep) if keep else "")
    if place:
        jobs = [j for j in jobs if places[j.id]["tier"] == place and (not country or places[j.id]["country"] == country)]
    shown = max(30, min(shown, 1000))  # a page of 30 at a time: drawing all 150 made the page slow on a phone
    more = urlencode({**dict(request.query_params), "shown": shown + 30})
    return page(request, "jobs.html", jobs=jobs, hidden=hidden, flags=flags, prefs=settings.load(), f=f,
                place_tabs=tabs, places=places, all_places_href=all_href, shown=shown, more_href=f"/jobs?{more}#job-more")


def pays_enough(job: Job, profile: dict, stated_only: bool = False) -> bool:
    """The posting states pay and its top end reaches your minimum (other currencies converted roughly)."""
    from . import pay
    if not (job.salary_max_annual or job.salary_min_annual):
        return False
    if stated_only:
        return True
    cur, floor, _ = pay.wanted(profile)
    top = pay.convert(job.salary_max_annual or job.salary_min_annual, job.salary_currency or "INR", cur)
    return top is not None and top >= floor


@app.post("/settings")
def settings_save(apply_bar: str = Form(""), weekly_applications: str = Form(""), auto_prepare: str = Form(""),
                  deck_size: str = Form(""), auto_tailor: str = Form(""), auto_email: str = Form(""),
                  auto_submit: str = Form(""), approval_email: str = Form(""), test_mode: str = Form(""),
                  back: str = Form("/")):
    settings.save(**{k: v for k, v in {"apply_bar": apply_bar, "weekly_applications": weekly_applications,
                                       "auto_prepare": auto_prepare, "deck_size": deck_size, "auto_tailor": auto_tailor,
                                       "auto_email": auto_email, "auto_submit": auto_submit,
                                       "approval_email": approval_email, "test_mode": test_mode}.items() if v.strip().isdigit()})
    return RedirectResponse(auth.safe_next(back), status_code=303)


@app.get("/swipe", response_class=HTMLResponse)
def swipe_deck(request: Request, db: Session = Depends(get_db)):
    """Today's best jobs as cards: Yes, No, Later, one at a time (app/swipe.py)."""
    from . import swipe
    prefs = settings.load()
    jobs = db.query(Job).all()
    by_id = {j.id: j for j in jobs}
    said_no = [(by_id[f.job_id], f.detail) for f in db.query(Feedback).filter(Feedback.kind == "not_interested")
               if f.job_id in by_id]
    cards = swipe.deck(jobs, load_profile(), size=max(1, prefs["deck_size"]), said_no=said_no)
    return page(request, "swipe.html", cards=cards, progress=swipe.progress(db), deck_size=prefs["deck_size"],
                auto_email=prefs["auto_email"], missing=swipe.needs_details(jobs, limit=len(jobs)))


@app.get("/ready")
def ready_page(msg: str = ""):
    """Ready to send is a section of Approve now: one place for everything waiting for you."""
    return RedirectResponse("/approve" + (f"?msg={quote(msg)}" if msg else "") + "#send", status_code=303)


@app.post("/swipe/{job_id}")
def swipe_act(job_id: int, action: str = Form(...), reason: str = Form(""), db: Session = Depends(get_db)):
    from . import swipe
    return swipe.act(db, _job_or_404(db, job_id), action, reason)


@app.post("/swipe/{job_id}/make")
def swipe_make(job_id: int, db: Session = Depends(get_db)):
    from . import swipe
    try:
        return swipe.make_cv(db, _job_or_404(db, job_id))
    except Exception as e:  # a CV that can't be made is reported on the card, the deck keeps working
        db.rollback()
        log.exception("Swipe deck: couldn't make the CV for job #%s", job_id)
        return {"ok": False, "message": f"Couldn't make the CV: {str(e)[:160]}", "fix": f"/jobs/{job_id}#cv"}


@app.post("/swipe/{job_id}/tailor")
async def swipe_tailor(job_id: int, db: Session = Depends(get_db)):
    """Tailor it now: the AI rewords the job's waiting CV toward the job (app/autotailor.py). A local AI can take
    minutes, so it runs off the event loop."""
    from starlette.concurrency import run_in_threadpool
    from . import autotailor
    job = _job_or_404(db, job_id)
    v = job.cv_versions[0] if job.cv_versions else None
    if not v:
        return {"ok": False, "message": "This job has no CV yet."}
    return await run_in_threadpool(autotailor.tailor_version, db, v)


@app.post("/cv/{version_id}/untailor")
def cv_untailor(version_id: int, db: Session = Depends(get_db)):
    """Use the CV without the AI changes: the version as it was before the AI tailored it."""
    from . import autotailor
    v = _version_or_404(db, version_id)
    return {"ok": autotailor.undo(db, v)}


@app.post("/queue/approve")
def queue_approve(job_id: str = Form(""), db: Session = Depends(get_db)):
    """The morning queue's Approve (one job) and Approve all (no job_id)."""
    from . import morning
    lines = [morning.approve(db, _job_or_404(db, int(job_id)))] if job_id.strip().isdigit() else morning.approve_all(db)
    return RedirectResponse("/?msg=" + quote(" ".join(lines) or "Nothing was waiting.") + "#morning", status_code=303)


@app.post("/queue/skip")
def queue_skip(job_id: int = Form(...), db: Session = Depends(get_db)):
    from . import morning
    return RedirectResponse("/?msg=" + quote(morning.skip(db, _job_or_404(db, job_id))) + "#morning", status_code=303)


@app.get("/jobs/new", response_class=HTMLResponse)
def job_new_form(request: Request):
    return page(request, "job_new.html", f={}, note="")


@app.post("/capture", response_class=HTMLResponse)
def capture(request: Request, url: str = Form(""), page_title: str = Form(""), h1: str = Form(""),
            text: str = Form(""), selected: str = Form("")):
    """Prefill the Add-job form from the capture button, or from a link Elakku may fetch. Nothing is saved yet."""
    if text or selected:
        f = guess_fields(url, page_title, h1)
        f.update(job_url=url, description=(selected or text).strip()[:20000],
                 source=f"Captured from {urlsplit(url).netloc.removeprefix('www.') or 'browser'}")
        note = ("Captured from your browser. Check the title, company and location, then add the job."
                + ("" if selected else " Tip: select the job description before clicking the capture button to leave out page menus."))
    else:
        f = from_link(url)
        note = f.pop("note", "") or "Filled from the link. Check the fields, then add the job."
        f["source"] = f"Link: {urlsplit(url).netloc.removeprefix('www.')}"
    return page(request, "job_new.html", f=f, note=note)


@app.get("/clip", response_class=HTMLResponse)
def clip(request: Request):
    """Landing page of the capture button: forwards the captured page to /capture in the same browser."""
    return page(request, "clip.html")


@app.get("/answers", response_class=HTMLResponse)
def answers_page(request: Request, msg: str = "", db: Session = Depends(get_db)):
    """Your saved answers to application-form questions (app/answers.py): see, change or remove them."""
    from .db import Answer
    rows = db.query(Answer).order_by(Answer.company, Answer.updated_at.desc()).all()
    return page(request, "answers.html", rows=rows, msg=msg)


@app.post("/answers/{answer_id}")
def answer_save(answer_id: int, answer: str = Form(""), delete: str = Form(""), db: Session = Depends(get_db)):
    from .db import Answer
    row = db.get(Answer, answer_id)
    if not row:
        raise HTTPException(404)
    if delete or not answer.strip():
        db.delete(row)
        msg = "Removed. Forms asking it are left for you again."
    else:
        row.answer = answer.strip()[:3000]
        msg = "Saved. The next form asking it gets this answer."
    db.commit()
    return RedirectResponse("/answers?msg=" + quote(msg), status_code=303)


@app.post("/answers")
def answer_add(question: str = Form(...), answer: str = Form(...), company: str = Form(""), db: Session = Depends(get_db)):
    from .answers import learn
    if not learn(db, question, answer, scope=company):
        return RedirectResponse("/answers?msg=" + quote("That question isn't one Elakku fills (personal, ID, consent or a "
                                                         "profile detail): answer it on the form."), status_code=303)
    db.commit()
    return RedirectResponse("/answers?msg=" + quote("Saved."), status_code=303)


@app.get("/tools", response_class=HTMLResponse)
def tools(request: Request):
    profile = load_profile()
    return page(request, "tools.html", bookmarklet=bookmarklet_js(), kit=portal_kit(profile), quick=quick_copy(profile),
                public_url=PUBLIC_URL)


def bookmarklet_js() -> str:
    """The capture button: reads the job page you are viewing and opens Elakku with it."""
    origin = PUBLIC_URL if HOSTED and PUBLIC_URL else f"http://{'127.0.0.1' if HOST in ('0.0.0.0', '') else HOST}:{PORT}"
    code = ("(()=>{const s=String(getSelection()||'').trim();const h=document.querySelector('h1');"
            "const m=document.querySelector('main')||document.body;"
            "const d={url:location.href,page_title:document.title,h1:h?h.innerText.trim():'',"
            "selected:s.slice(0,20000),text:s?'':m.innerText.slice(0,20000)};"
            f"window.open('{origin}/clip#'+encodeURIComponent(JSON.stringify(d)),'_blank');}})();")
    return "javascript:" + code


@app.post("/jobs/new")
def job_new(title: str = Form(...), company: str = Form(...), location: str = Form(""),
            work_arrangement: str = Form("unknown"), posted_date: str = Form(""), job_url: str = Form(""),
            apply_url: str = Form(""), description: str = Form(""), source: str = Form("manual"),
            db: Session = Depends(get_db)):
    job = Job(title=title.strip(), company=company.strip(), location=location.strip(),
              work_arrangement=work_arrangement, posted_date=_date(posted_date), job_url=job_url.strip(),
              apply_url=apply_url.strip(), description=description.strip(), source=source.strip() or "manual")
    job, created = add_job(db, job)
    return RedirectResponse(f"/jobs/{job.id}" + ("" if created else "?duplicate=1"), status_code=303)


@app.post("/jobs/{job_id}/analyse")
def job_analyse(job_id: int, db: Session = Depends(get_db)):
    """The AI's second read of the posting (app/analysis.py): here, or by your laptop for the online Elakku."""
    from . import analysis
    job = _job_or_404(db, job_id)
    msg = analysis.request(db, job, load_profile())
    return RedirectResponse(f"/jobs/{job.id}?msg=" + quote(msg) + "#fit", status_code=303)


def _pitch_page(request: Request, db: Session, f: dict, error: str = ""):
    from . import pitch
    profile = load_profile()
    jobs = db.query(Job).all()
    pitched = sorted((j for j in jobs if pitch.is_pitch(j)), key=lambda j: j.created_at, reverse=True)
    return page(request, "pitch.html", f=f, error=error, partners=pitch.odoo_partners(profile, jobs),
                role=pitch.default_role(profile),
                city=current_city(profile),
                ideas=pitch.suggestions(jobs, profile, said_no={f.job_id: f.detail for f in db.query(Feedback).filter(
                    Feedback.kind == "not_interested")}), pitched=pitched)


@app.get("/pitch", response_class=HTMLResponse)
def pitch_page(request: Request, company: str = "", role: str = "", website: str = "", db: Session = Depends(get_db)):
    """Write to a company with no opening (app/pitch.py)."""
    return _pitch_page(request, db, {"company": company, "role": role, "website": website})


@app.post("/pitch", response_class=HTMLResponse)
def pitch_create(request: Request, company: str = Form(""), why: str = Form(""), role: str = Form(""),
                 email: str = Form(""), contact: str = Form(""), location: str = Form(""), website: str = Form(""),
                 db: Session = Depends(get_db)):
    from . import pitch
    f = {"company": company, "why": why, "role": role, "email": email, "contact": contact, "location": location,
         "website": website}
    try:
        job, created = pitch.create(db, load_profile(), **f)
    except ValueError as e:
        return _pitch_page(request, db, f, str(e))
    return RedirectResponse(f"/jobs/{job.id}" + ("#cv" if created else "?duplicate=1"), status_code=303)


@app.get("/jobs/{job_id}", response_class=HTMLResponse)
def job_detail(request: Request, job_id: int, duplicate: int = 0, channel: str = "", msg: str = "",
               db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    auto_key, auto_reason = choose_base(job.title, job.location, job.work_arrangement, job.description, load_profile())
    profile = load_profile()
    detected = detect_channel(job)
    key = channel if channel in CHANNELS else (job.apply_channel or detected["key"])
    kit = CHANNELS[key]
    approved = next((v for v in job.cv_versions if v.status == "Approved"), None)
    v = approved or (job.cv_versions[0] if job.cv_versions else None)
    pkg = json.loads(v.package_json) if v else {}
    files = json.loads(v.files_json) if v else {}
    # What goes to the employer comes only from the approved version, as edited.
    cv_pdf = (files.get(f"cv_{kit['cv']}page_pdf") or files.get(f"cv_{kit['cv']}page_docx")) if approved else None
    match = None
    email = None
    if v:
        meta = (((pkg.get("formats") or {}).get(str(kit["cv"])) or {}).get("meta") or {})  # a half-made CV has none
        if meta.get("jd_keywords"):
            match = round(100 * len(meta["keywords_in_cv"]) / len(meta["jd_keywords"]))
    if approved:
        cv_obj = (cvdoc.letter_source(json.loads(approved.doc_json)) if approved.doc_json
                  else SimpleNamespace(**pkg["formats"]["2"]["tailored"]))
        email = application_email(profile, job, cv_obj)
        email["mailto"] = mailto(detected.get("email") or "", email["subject"], email["body"])
        email["to"] = detected.get("email") or ""
        from . import mailer
        email["can_send"], email["sent"] = mailer.ready(), mailer.sent_for(job.id)
    flags = signals.job_flags(job, profile)
    prefs = settings.load()
    step = display.next_action(job, v, approved, bar=prefs["apply_bar"], flags=flags)
    offer = offers.load(job)
    all_offers = offers.compare(db.query(Job).filter(Job.offer_json != "").all())
    first_tab = step.get("tab") or ("prep" if step["href"].endswith("/prep") else "cv")
    from .db import CONTACT_STATUSES
    from . import analysis, approve, sponsors
    second = {"read": analysis.load(job), "waiting": bool(approve.queued(job.id, analysis.KIND)),
              "can": analysis.can_read(job)}
    return page(request, "job_detail.html", no_tax=offers.NO_INCOME_TAX, visa=sponsors.visa_box(job, profile), job=job,
                second=second, step=step, first_tab=first_tab, flags=flags, prefs=prefs,
                events=notify.events(job, PUBLIC_URL if HOSTED else ""),
                ref_links=referrals.search_links(profile, job), ref_message=referrals.message(profile, job),
                ref_short=referrals.message(profile, job, short=True), contact_statuses=CONTACT_STATUSES,
                known=network.people_at(job.company or ""), worked_there=network.worked_there(profile, job.company or ""),
                applied_there=network.applied_there(job, db.query(Job).filter(Job.company != "").all()),
                has_network=bool(network.load()),
                follow_up=follow_up_email(profile, job), thank_you=thank_you_email(profile, job),
                follow_send=_follow_send(job, profile),
                no_reply=no_reply_days(job), offer=offer, pay=offers.take_home(offer) if offer and offer.currency == "INR" else None,
                script=offers.negotiation(job, offer, profile, all_offers) if offer and offer.ctc else None,
                tax_year=offers.TAX_YEAR, s=json.loads(job.score_json or "{}"), duplicate=duplicate,
                reasons=NOT_INTERESTED_REASONS, bases=BASE_CVS, choices=bases_for(profile), auto_key=auto_key, auto_reason=auto_reason,
                channels=CHANNELS, channel_key=key, detected=detected, kit=kit, v=v, approved=approved, pkg=pkg,
                files=files, cv_pdf=cv_pdf, match=match, email=email, quick=quick_copy(profile),
                portal=portal_kit(profile), today=date.today(), msg=msg)


@app.post("/jobs/{job_id}/translate")
def job_translate(job_id: int, db: Session = Depends(get_db)):
    """Translate a job posted in another language into English (app/translate.py)."""
    from .translate import NAMES, translate_job
    job = _job_or_404(db, job_id)
    problem = translate_job(job)
    db.commit()
    msg = problem or (f"Translated from {NAMES.get(job.lang, job.lang)}." if job.description_original else "It's already in English.")
    return RedirectResponse(f"/jobs/{job.id}?msg={quote(msg)}", status_code=303)


@app.post("/jobs/{job_id}/applied")
def job_applied(job_id: int, channel: str = Form(...), applied_date: str = Form(""), follow_up_days: int = Form(7),
                cv_version: str = Form(""), note: str = Form(""), back: str = Form(""), db: Session = Depends(get_db)):
    from .tracking import cv_sent
    job = _job_or_404(db, job_id)
    m = re.fullmatch(r"v\d+(?: ([12])-page)?", cv_version.strip())
    if m:  # "v3" or "v3 2-page" from a page: keep the base CV's name too, as Insights reads it
        cv_version = cv_sent(job, {"1": "cv_1page_pdf", "2": "cv_2page_pdf"}.get(m.group(1) or "", "")) or cv_version
    mark_applied(db, job, channel, _date(applied_date), follow_up_days, cv_version.strip(), note.strip())
    if back:
        return RedirectResponse(auth.safe_next(back) + "?msg=" + quote(f"Marked as applied: {job.title} at {job.company}. "
                                                                        "Follow-up reminder in a week."), status_code=303)
    return RedirectResponse(f"/jobs/{job.id}?msg=Marked as applied. Follow-up reminder set.#track", status_code=303)


@app.post("/jobs/{job_id}/contacts")
def contact_add(job_id: int, name: str = Form(...), link: str = Form(""), relation: str = Form(""),
                db: Session = Depends(get_db)):
    from .db import Contact
    job = _job_or_404(db, job_id)
    db.add(Contact(job=job, name=name.strip()[:200], link=link.strip()[:500], relation=relation.strip()[:60]))
    db.commit()
    return RedirectResponse(f"/jobs/{job_id}#referral", status_code=303)


@app.post("/contacts/{contact_id}")
def contact_update(contact_id: int, status: str = Form(""), notes: str = Form(None), delete: str = Form(""),
                   db: Session = Depends(get_db)):
    from .db import CONTACT_STATUSES, Contact
    c = db.get(Contact, contact_id)
    if not c:
        raise HTTPException(404)
    job_id = c.job_id
    if delete:
        db.delete(c)
    else:
        if status in CONTACT_STATUSES and status != c.status:
            c.status = status
            if status == "Asked":
                c.asked_on = date.today()
            if status == "Referred me":
                db.add(Feedback(job_id=job_id, kind="referred", detail=c.relation or c.name))
        if notes is not None:
            c.notes = notes.strip()
    db.commit()
    return RedirectResponse(f"/jobs/{job_id}#referral", status_code=303)


@app.post("/jobs/{job_id}/interview")
def job_interview(job_id: int, when: str = Form(...), db: Session = Depends(get_db)):
    """Add an interview time ('2026-11-20T14:30' from the form). Moves the job to Interview booked."""
    job = _job_or_404(db, job_id)
    try:
        t = datetime.fromisoformat(when)
    except ValueError:
        return RedirectResponse(f"/jobs/{job_id}?msg=" + quote("That date wasn't understood.") + "#track", status_code=303)
    stamp = t.strftime("%Y-%m-%d %H:%M")
    if stamp not in (job.interview_dates or ""):
        job.interview_dates = ", ".join(x for x in ((job.interview_dates or "").strip(" ,"), stamp) if x)
    if job.status not in ("Interview Scheduled", "Offer Received", "Rejected", "Not Interested"):
        change_status(db, job, "Interview Scheduled", f"Interview on {stamp}")
    db.commit()
    return RedirectResponse(f"/jobs/{job_id}?msg=" + quote(f"Interview added: {t:%a %d %b, %H:%M}.") + "#track", status_code=303)


@app.post("/jobs/{job_id}/no-reply")
def job_no_reply(job_id: int, back: str = Form(""), db: Session = Depends(get_db)):
    close_no_reply(db, _job_or_404(db, job_id))
    return RedirectResponse(auth.safe_next(back) if back else f"/jobs/{job_id}#track", status_code=303)


def _money(value: str) -> float:
    """'5.5 LPA', '5,50,000', '550000' -> 550000. Plain numbers under 100 are read as lakhs."""
    v = (value or "").lower().replace(",", "").replace("₹", "").strip()
    m = re.match(r"([\d.]+)\s*(l|lpa|lakh|lakhs|lac)?\b", v)
    if not m:
        return 0
    n = float(m.group(1))
    return n * 100000 if m.group(2) or n < 100 else n


@app.post("/jobs/{job_id}/offer")
def job_offer(job_id: int, ctc: str = Form(""), variable: str = Form(""), basic: str = Form(""),
              pf_in_ctc: str = Form(""), pf_full_basic: str = Form(""), gratuity_in_ctc: str = Form(""),
              professional_tax: str = Form(str(offers.DEFAULT_PROFESSIONAL_TAX)), currency: str = Form("INR"),
              joining: str = Form(""), deadline: str = Form(""), notes: str = Form(""), db: Session = Depends(get_db)):
    from . import pay
    job = _job_or_404(db, job_id)
    cur = (currency or "INR").upper()[:3]
    money = (lambda v: pay.read(v, cur)) if cur != "INR" else _money  # "120k" or "120,000" a year; lakhs for rupees
    try:
        o = offers.Offer(ctc=money(ctc), variable=money(variable), basic=money(basic), pf_in_ctc=bool(pf_in_ctc),
                         pf_full_basic=bool(pf_full_basic), gratuity_in_ctc=bool(gratuity_in_ctc),
                         professional_tax=float(professional_tax or 0) if professional_tax.replace(".", "", 1).isdigit() else 0,
                         currency=cur, joining=joining.strip(), deadline=deadline.strip(), notes=notes.strip())
    except ValueError as e:
        return RedirectResponse(f"/jobs/{job_id}?msg={quote('Offer not saved: ' + str(e))}#track", status_code=303)
    job.offer_json = offers.dump(o)
    if o.ctc and not job.salary_offered:
        job.salary_offered = offers.amount(o.ctc, o.currency)
    if job.status != "Offer Received":
        change_status(db, job, "Offer Received", "Offer details added")
    db.commit()
    return RedirectResponse(f"/jobs/{job_id}?msg=Offer saved.#track", status_code=303)


@app.get("/offers", response_class=HTMLResponse)
def offers_page(request: Request, db: Session = Depends(get_db)):
    from . import pay
    rows = offers.compare(db.query(Job).filter(Job.offer_json != "").all(), pay.wanted(load_profile())[0])
    return page(request, "offers.html", rows=rows, tax_year=offers.TAX_YEAR, today=date.today())


def _follow_send(job: Job, profile: dict) -> dict | None:
    from . import mailer
    return mailer.follow_up_draft(job, profile) if job.status in ("Applied", "Recruiter Contacted") else None


@app.post("/jobs/{job_id}/followup/send")
def job_followup_send(job_id: int, body: str = Form(""), db: Session = Depends(get_db)):
    """Send the follow-up you checked, from your Gmail, in the application's own thread."""
    from . import mailer
    job = _job_or_404(db, job_id)
    try:
        msg = mailer.send_follow_up(db, job, load_profile(), body=body)
    except ValueError as e:
        msg = f"Not sent: {e}"
    return RedirectResponse(f"/jobs/{job.id}?msg=" + quote(msg) + "#track", status_code=303)


@app.post("/jobs/{job_id}/followup")
def job_followup(job_id: int, next_in_days: int = Form(7), note: str = Form(""), back: str = Form(""),
                 db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    follow_up_done(db, job, next_in_days, note.strip())
    return RedirectResponse(auth.safe_next(back) if back else f"/jobs/{job.id}#track", status_code=303)


@app.get("/connections", response_class=HTMLResponse)
def connections_page(request: Request, msg: str = "", error: str = "", db: Session = Depends(get_db)):
    from .connectors import gmail, secrets
    from .connectors.mailparse import PLATFORMS
    claude_config = json.dumps({"mcpServers": {"elakku": {"command": str(ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")),
                                                           "args": ["-m", "app.mcp_server"],
                                                           "env": {"PYTHONPATH": str(ROOT)}}}}, indent=2)
    from . import ai as ai_mod, telegram
    ai_extra = {"ai": ai_mod.ai_status(), "ai_cfg": ai_mod.ai_settings(), "claude_models": ai_mod.CLAUDE_MODELS,
                "has_key": ai_mod.has_any_key(), "free_ai": ai_mod.FREE, "ai_advice": None if HOSTED else ai_mod.recommend()}
    from . import mailer
    ai_extra["mail"] = {"ready": mailer.ready(), "how": mailer.how(), "laptop": mailer.waiting_note(), "script": mailer.script_text(), "limit": mailer.DAILY_LIMIT,
                        "auto": settings.load()["auto_email"]}
    return page(request, "connections.html", **ai_extra, claude_config=claude_config, root=str(ROOT), phone=notify.load_phone(),
                tg=telegram.load(), tg_on=bool(telegram.token()) and not HOSTED,
                has_password=auth.has_password(), listen_host=HOST, links=auth.addresses(PORT), apk_qr=qr_svg(android.download_url()),
                saved_host=os.environ.get("ELAKKU_HOST_SAVED", ""),
                g=gmail.load_settings(), connected=gmail.is_connected(),
                platforms=list(PLATFORMS), storage=secrets.backend_name(), events=gmail.recent(db),
                msg=msg, error=error, schedule=schedule_status(), online_worker=_worker_state(),
                online_url=_online_url(), telegram_online=bool(telegram.load().get("online")), prefs=settings.load(),
                relay=_relay_state(), discord=_discord_state(), autostart=_autostart_state(request),
                forms_cmd="py start.py forms" if os.name == "nt" else "python3 start.py forms")


def _discord_state() -> dict:
    from . import discord_bot
    if HOSTED:
        return {"on": False, "can": False}
    d = discord_bot.load()
    return {"can": True, "on": bool(discord_bot.token()), "bot": d.get("bot", ""), "linked": bool(d.get("user_id")),
            "code": d.get("code", ""), "invite": discord_bot.invite_url(d.get("app_id", "")) if d.get("app_id") else ""}


def _relay_state() -> dict:
    from . import relay
    can = not HOSTED or os.environ.get("ELAKKU_OWNER") == "1"
    st = relay.status() if can and relay.configured() else {"on": False}
    return {**st, "can": can}


def _worker_state() -> dict:
    from . import autoapply, worker
    return {**worker.load(), "browser": autoapply.available()}


@app.post("/connections/online")
def connections_online(action: str = Form("connect"), url: str = Form(""), key: str = Form("")):
    """Let this laptop fill forms for the online Elakku (app/worker.py)."""
    import httpx
    from . import worker
    if action == "disconnect":
        worker.disconnect()
        return RedirectResponse("/connections?msg=" + quote("This laptop no longer fills forms for the online Elakku.") + "#online", status_code=303)
    try:
        worker.connect(url, key)
    except (ValueError, httpx.HTTPError) as e:
        return RedirectResponse("/connections?error=" + quote(_plain(worker.plain_error(e))) + "#online", status_code=303)
    worker.start()
    return RedirectResponse("/connections?msg=" + quote("Connected. Now press Copy my jobs online, once.") + "#online",
                            status_code=303)


@app.post("/connections/online/pair")
def connections_online_pair(request: Request, url: str = Form("")):
    """Connect to the online Elakku with no key to copy: it opens there, you press Connect, this laptop collects its key."""
    import httpx
    from . import worker
    try:
        page_url = worker.pair_start(url or _online_url())
    except (ValueError, httpx.HTTPError) as e:
        return RedirectResponse("/connections?error=" + quote(_plain(worker.plain_error(e))) + "#online", status_code=303)
    back = str(request.base_url).rstrip("/") + "/connections/online/claim"
    return RedirectResponse(page_url + "&back=" + quote(back, safe=""), status_code=303)


@app.get("/connections/online/claim")
def connections_online_claim():
    import httpx
    from . import worker
    try:
        done = worker.pair_claim()
    except (ValueError, httpx.HTTPError) as e:
        return RedirectResponse("/connections?error=" + quote(f"Not connected yet: {worker.plain_error(e)}. This laptop tries again "
                                                              "every minute.") + "#online", status_code=303)
    if done == "waiting":
        return RedirectResponse("/connections?error=" + quote("Press Connect on the online Elakku's page first. This laptop "
                                                              "finishes by itself within a minute after you do.") + "#online", status_code=303)
    if not done:
        return RedirectResponse("/connections?error=" + quote("No connection request is waiting. Press Connect again.") + "#online",
                                status_code=303)
    return RedirectResponse("/connections?msg=" + quote(done) + "#online", status_code=303)


@app.post("/connections/online/copy")
def connections_online_copy(profile: str = Form(""), db: Session = Depends(get_db)):
    """Copy this laptop's jobs, CVs and saved answers (and the profile, if ticked) to the online Elakku."""
    import httpx
    from . import transfer, worker
    from .connectors.secrets import get_secret
    s, key = worker.load(), get_secret(worker.SECRET)
    if not s.get("url") or not key:
        return RedirectResponse("/connections?error=" + quote("Connect the online Elakku first.") + "#online", status_code=303)
    try:
        n = transfer.push(db, s["url"], key, profile=profile == "on")
    except httpx.HTTPError as e:
        return RedirectResponse("/connections?error=" + quote(f"Copying stopped: {worker.plain_error(e)}. Press it again "
                                                              "later: it carries on where it stopped, without doubles.") + "#online", status_code=303)
    msg = (f"Copied to the online Elakku: {n['added']} job(s) with {n['cvs']} CV(s), {n['answers']} saved answer(s)"
           + (", and your profile" if n["profile"] else "") + f". {n['already']} were already there"
           + (f"; {n['filled']} CV(s) added to those that had none" if n["filled"] else "") + ".")
    worker.save(copied=datetime.now().isoformat(timespec="minutes"))
    return RedirectResponse("/connections?msg=" + quote(msg) + "#online", status_code=303)


@app.post("/connections/gmail")
def connections_gmail(address: str = Form(...), app_password: str = Form(...), next: str = Form("")):
    from .connectors import gmail
    try:
        gmail.connect(address, app_password)
    except gmail.GmailError as e:
        return _back(next or "/connections", error=str(e))
    return _back(next or "/connections", msg="Gmail connected. Click Sync now to read your job emails."
                 if not next else "Gmail connected: job alerts are read from it, and applications can be sent from it.")


@app.post("/connections/gmail/settings")
def connections_gmail_settings(lookback_days: int = Form(14), platforms: list[str] = Form([])):
    from .connectors import gmail
    s = gmail.load_settings()
    s["lookback_days"] = max(1, min(60, lookback_days))
    s["platforms"] = platforms
    gmail.save_settings(s)
    return RedirectResponse("/connections?msg=Settings saved.", status_code=303)


@app.post("/connections/gmail/sync")
def connections_gmail_sync(back: str = Form("/connections")):
    from .connectors import gmail
    try:
        c = gmail.sync()
    except gmail.GmailError as e:
        return RedirectResponse(f"/connections?error={e}", status_code=303)
    msg = (f"Read {c['emails']} new job email(s): {c['jobs_added']} new job(s) from {c['alerts']} alert(s), "
           f"{c['suggestions']} status update(s) to review." if c["emails"] else "No new job emails since the last check.")
    target = back if back.startswith("/") else "/connections"
    return RedirectResponse(f"{target}{'&' if '?' in target else '?'}msg={msg}", status_code=303)


@app.post("/connections/gmail/disconnect")
def connections_gmail_disconnect():
    from .connectors import gmail
    gmail.disconnect()
    return RedirectResponse("/connections?msg=Gmail disconnected and its app password deleted from this laptop.", status_code=303)


@app.post("/email/{event_id}/{action}")
def email_event(event_id: int, action: str, job_id: int = Form(0), back: str = Form("/"), db: Session = Depends(get_db)):
    from .connectors import gmail
    from .db import EmailEvent
    ev = db.get(EmailEvent, event_id)
    if not ev:
        raise HTTPException(404)
    try:
        if action == "accept":
            gmail.accept(db, ev)
        elif action == "dismiss":
            gmail.dismiss(db, ev)
        elif action == "link" and job_id:
            gmail.link(db, ev, job_id)
        else:
            raise HTTPException(400)
    except ValueError as e:
        return RedirectResponse(f"/?msg={e}", status_code=303)
    return RedirectResponse(back if back.startswith("/") else "/", status_code=303)


@app.get("/insights", response_class=HTMLResponse)
def insights_page(request: Request, db: Session = Depends(get_db)):
    bar = settings.load()["apply_bar"]
    return page(request, "insights.html", data=insights(db.query(Job).all(), bar), current_bar=bar)


@app.post("/jobs/{job_id}/package")
def job_package(job_id: int, base_key: str = Form("auto"), db: Session = Depends(get_db)):
    v = generate_package(db, _job_or_404(db, job_id), base_key)
    return RedirectResponse(f"/cv/{v.id}", status_code=303)


@app.get("/jobs/{job_id}/prep", response_class=HTMLResponse)
def job_prep(request: Request, job_id: int, msg: str = "", error: str = "", db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    return page(request, "interview.html", job=job, prep=interview.build(job, load_profile()), ai=ai_status(),
                msg=msg, error=error)


@app.post("/jobs/{job_id}/prep/ai")
def job_prep_ai(job_id: int, db: Session = Depends(get_db)):
    """Ask the local AI for likely questions (up to a couple of minutes). Answers are checked, then saved."""
    job = _job_or_404(db, job_id)
    r = interview.generate(job, load_profile())
    if not r["ok"]:
        return RedirectResponse(f"/jobs/{job_id}/prep?error={quote(r['message'])}#ai", status_code=303)
    job.prep_json = json.dumps({k: r[k] for k in ("questions", "model", "generated")}, ensure_ascii=False)
    db.commit()
    return RedirectResponse(f"/jobs/{job_id}/prep?msg={quote(r['message'])}#ai", status_code=303)


@app.get("/cv/{version_id}", response_class=HTMLResponse)
def cv_review(request: Request, version_id: int, error: str = "", msg: str = "", db: Session = Depends(get_db)):
    v = db.get(CVVersion, version_id)
    if not v:
        raise HTTPException(404, "Package not found")
    latest = latest_version(v.job.cv_versions)
    files = json.loads(v.files_json)
    profile = load_profile()
    pdf = files.get("cv_1page_pdf")
    ats_view = cvcheck.ats_check(cvcheck.pdf_text(output_path(pdf)), profile) if pdf else None
    text = cvdoc.plain_text_view(cvdoc.view(json.loads(v.doc_json), 2)) if v.doc_json else ""
    from .evidence import check_cv, check_letter, placeholders
    pkg = json.loads(v.package_json)
    check = check_cv(json.loads(v.doc_json), profile) if v.doc_json else None
    letter_warnings = check_letter(pkg.get("cover_letter", ""), profile, v.job)
    # A CV made before the profile's job titles changed: the way out is a fresh CV, not line-by-line fixes.
    stale = bool(check) and any("job title and company aren't in your profile" in w for r in check["rows"] for w in r["warnings"])
    return page(request, "cv_review.html", stale=stale, v=v, job=v.job, pkg=pkg, files=files,
                bases=BASE_CVS, latest=latest, error=error, msg=msg, ats_view=ats_view, cliches=cvcheck.cliches(text),
                check=check, to_fill=placeholders(pkg), letter_warnings=letter_warnings, rc=cvcheck.recruiter(v, profile))


@app.post("/cv/{version_id}/letter")
def cv_letter_save(version_id: int, text: str = Form(...), db: Session = Depends(get_db)):
    """Your own wording of the cover letter, checked against your profile on the review page."""
    from .packages import save_letter
    v = _version_or_404(db, version_id)
    try:
        save_letter(v, text)
    except ValueError as e:
        return RedirectResponse(f"/cv/{v.id}?error={quote(str(e))}#letter", status_code=303)
    db.commit()
    return RedirectResponse(f"/cv/{v.id}#letter", status_code=303)


def _version_or_404(db: Session, version_id: int) -> CVVersion:
    v = db.get(CVVersion, version_id)
    if not v:
        raise HTTPException(404, "CV not found")
    if not v.doc_json:  # made before the editor existed: build its document now
        from .resume import build_cv
        profile = load_profile()
        pkg = json.loads(v.package_json)
        job = v.job
        two = build_cv(profile, v.base_key, 2, job.title, job.description, job.location)[0]
        one = build_cv(profile, v.base_key, 1, job.title, job.description, job.location)[0]
        v.doc_json = json.dumps(cvdoc.from_content(two, one), ensure_ascii=False)
        db.commit()
    return v


@app.get("/cv/{version_id}/edit", response_class=HTMLResponse)
def cv_edit(request: Request, version_id: int, pages: int = 2, saved: int = 0, error: str = "", db: Session = Depends(get_db)):
    v = _version_or_404(db, version_id)
    doc = json.loads(v.doc_json)
    from .ai import ai_status
    return page(request, "cv_edit.html", v=v, job=v.job, doc=doc, pages=pages if pages in (1, 2) else 2,
                styles=cvdoc.STYLES, accents=cvdoc.ACCENTS, files=json.loads(v.files_json), saved=saved, error=error,
                latest=latest_version(v.job.cv_versions), ai=ai_status(), bases=BASE_CVS)


@app.post("/cv/{version_id}/edit")
async def cv_edit_save(request: Request, version_id: int, db: Session = Depends(get_db)):
    v = _version_or_404(db, version_id)
    form = {k: str(val) for k, val in (await request.form()).items()}
    action = form.get("action", "save")
    pages = form.get("pages", "2")
    doc = cvdoc.apply_form(json.loads(v.doc_json), form)
    if action.startswith("move:"):
        _, key, step = action.split(":")
        doc = cvdoc.move_section(doc, key, int(step))
    elif action.startswith("bmove:"):
        _, ji, bi, step = action.split(":")
        doc = cvdoc.move_bullet(doc, int(ji), int(bi), int(step))
    elif action == "fit":
        cvdoc.fit_one_page(doc)
    if action == "save" or v.status == "Approved":
        doc.pop("draft", None)
        v = save_edits(db, v, doc)
        return RedirectResponse(f"/cv/{v.id}/edit?pages={pages}&saved=1", status_code=303)
    doc["draft"] = True
    v.doc_json = json.dumps(doc, ensure_ascii=False)
    db.commit()
    return RedirectResponse(f"/cv/{v.id}/edit?pages={pages}", status_code=303)


@app.post("/cv/{version_id}/preview", response_class=HTMLResponse)
async def cv_preview_live(request: Request, version_id: int, db: Session = Depends(get_db)):
    """Live preview of unsaved edits: the exact HTML the PDF is made from."""
    v = _version_or_404(db, version_id)
    form = {k: str(val) for k, val in (await request.form()).items()}
    doc = cvdoc.apply_form(json.loads(v.doc_json), form)
    pages = 1 if form.get("pages") == "1" else 2
    return HTMLResponse(cvdoc.render_html(doc, pages))


@app.get("/cv/{version_id}/preview", response_class=HTMLResponse)
def cv_preview(version_id: int, pages: int = 2, db: Session = Depends(get_db)):
    v = _version_or_404(db, version_id)
    return HTMLResponse(cvdoc.render_html(json.loads(v.doc_json), 1 if pages == 1 else 2))


@app.post("/cv/{version_id}/pagecount")
async def cv_pagecount(request: Request, version_id: int, db: Session = Depends(get_db)):
    v = _version_or_404(db, version_id)
    form = {k: str(val) for k, val in (await request.form()).items()}
    doc = cvdoc.apply_form(json.loads(v.doc_json), form)
    pages = 1 if form.get("pages") == "1" else 2
    return {"1": cvdoc.page_count(doc, 1), "2": cvdoc.page_count(doc, 2),
            "match": cvdoc.keyword_match(doc, pages, v.job.description or "", load_profile())}


@app.get("/cv/{version_id}/tailor", response_class=HTMLResponse)
async def cv_tailor(request: Request, version_id: int, db: Session = Depends(get_db)):
    """The job's title as the headline and the AI's wording toward the job, each to tick or leave."""
    from starlette.concurrency import run_in_threadpool
    from . import tailor
    v = _version_or_404(db, version_id)
    result = await run_in_threadpool(tailor.suggest, json.loads(v.doc_json), v.job, load_profile())
    return page(request, "cv_tailor.html", v=v, job=v.job, r=result)


@app.post("/cv/{version_id}/tailor")
async def cv_tailor_apply(request: Request, version_id: int, db: Session = Depends(get_db)):
    """The ticked changes become a new version of the CV (approved versions are never changed)."""
    from . import tailor
    from .packages import save_edits
    v = _version_or_404(db, version_id)
    form = {k: str(val) for k, val in (await request.form()).items()}
    chosen = {k[len("use."):] for k, val in form.items() if k.startswith("use.") and val == "on"}
    values = {fid: form.get(f"text.{fid}", "") for fid in chosen}
    if not values:
        return RedirectResponse(f"/cv/{v.id}/tailor", status_code=303)
    nv = save_edits(db, v, tailor.set_fields(json.loads(v.doc_json), values))
    return RedirectResponse(f"/cv/{nv.id}?msg=" + quote(f"{len(values)} change(s) applied. Check the lines below, then approve."),
                            status_code=303)


@app.post("/cv/{version_id}/ai")
async def cv_ai(request: Request, version_id: int, db: Session = Depends(get_db)):
    """Ask the local AI for a change. Returns proposals; nothing is applied until you accept them."""
    from .ai import propose_changes
    v = _version_or_404(db, version_id)
    from starlette.concurrency import run_in_threadpool
    form = {k: str(val) for k, val in (await request.form()).items()}
    doc = cvdoc.apply_form(json.loads(v.doc_json), form)
    # The local AI can take minutes: run it off the event loop so every other page keeps answering.
    return await run_in_threadpool(propose_changes, doc, form.get("request", ""), load_profile(), v.job)


@app.post("/cv/{version_id}/review")
def cv_review_save(version_id: int, decision: str = Form(...), note: str = Form(""), db: Session = Depends(get_db)):
    v = db.get(CVVersion, version_id)
    if not v:
        raise HTTPException(404, "Package not found")
    try:
        review(db, v, decision == "approve", note.strip())
    except ValueError as e:
        return RedirectResponse(f"/cv/{v.id}?error={str(e)[:200]}", status_code=303)
    if decision == "approve":
        from . import mailer
        sent = mailer.on_approval(db, v.job, load_profile())
        if sent:
            return RedirectResponse(f"/cv/{v.id}?msg=" + quote(sent), status_code=303)
    return RedirectResponse(f"/cv/{v.id}", status_code=303)


@app.get("/approve", response_class=HTMLResponse)
def approve_list(request: Request, msg: str = "", db: Session = Depends(get_db)):
    """Everything waiting for you: CVs to approve (best first, blocked ones marked), then approved jobs with the one
    step left for each (app/ready.py)."""
    from . import mailer, ready
    from .knockout import check
    from .tracking import AFTER_APPLY
    profile, jobs = load_profile(), db.query(Job).all()
    to_approve = []
    for job in jobs:
        v = latest_version(job.cv_versions)
        if job.status not in AFTER_APPLY and v and v.status == "Awaiting Review":
            stop = next((k["text"] for k in check(job, profile) if k["level"] == "stop"), "")
            to_approve.append((job, v, stop))
    to_approve.sort(key=lambda r: (bool(r[2]), -(r[0].score or 0)))
    return page(request, "approve_list.html", to_approve=to_approve, rows=ready.ready_jobs(jobs, profile), msg=msg,
                mail_ready=mailer.ready(), sent_today=mailer.sent_today(), daily_limit=mailer.DAILY_LIMIT, channels=CHANNELS)


@app.get("/jobs/{job_id}/approve", response_class=HTMLResponse)
def approve_page(request: Request, job_id: int, how: str = "", msg: str = "", error: str = "",
                 db: Session = Depends(get_db)):
    """Review and approve: the CV and exactly what Elakku will send, on one screen (app/approve.py)."""
    from . import approve, autoapply, mailer
    from .evidence import check_cv
    from .tracking import AFTER_APPLY
    job = _job_or_404(db, job_id)
    v = latest_version(job.cv_versions)
    if not v:
        return RedirectResponse(f"/jobs/{job.id}?msg=" + quote("Create the CV for this job first.") + "#cv", status_code=303)
    profile = load_profile()
    method = approve.method_for(job, how)
    files = json.loads(v.files_json or "{}")
    pkg = json.loads(v.package_json or "{}")
    check = check_cv(json.loads(v.doc_json), profile) if v.doc_json else None
    cv_obj = (cvdoc.letter_source(json.loads(v.doc_json)) if v.doc_json
              else SimpleNamespace(**pkg["formats"]["2"]["tailored"]))
    email = application_email(profile, job, cv_obj)
    email.update(to=detect_channel(job).get("email") or ((approve.preview_for(job) or {}).get("emails") or [""])[0],
                 can_send=mailer.ready(), sent=mailer.sent_for(job.id))
    from . import cloudbrowser
    form = {"available": autoapply.available() or HOSTED, "here": autoapply.available(), "laptop_on": approve.laptop_on(),
            "cloud": cloudbrowser.configured(),
            "preview": approve.preview_for(job), "running": approve.is_filling(job.id),
            "sending": approve.queued(job.id, "submit"), "submitted": autoapply.submitted_for(job.id)}
    applied = job.status in AFTER_APPLY
    if (method == "form" and form["available"] and not form["preview"] and not form["running"] and not applied
            and not form["submitted"]):
        approve.fill_form(job.id)  # here on the laptop, or online through the laptop's queue
        form["running"] = True
    return page(request, "approve.html", job=job, v=v, files=files, check=check, method=method, email=email, form=form,
                applied=applied, site=approve.site_label(job), link=detect_channel(job)["url"], site_key=detect_channel(job)["key"],
                quick=quick_copy(profile), match=__import__("app.cvmatch", fromlist=["match"]).match(v, job, profile), msg=msg, error=error,
                s=json.loads(job.score_json or "{}"), rc=cvcheck.recruiter(v, profile))


@app.post("/cv/{version_id}/add-skills")
async def cv_add_skills(request: Request, version_id: int, db: Session = Depends(get_db)):
    """Add the job's skills your profile has to this CV (app/cvmatch.py); back to the review screen."""
    from . import cvmatch
    v = _version_or_404(db, version_id)
    skills = [str(s) for s in (await request.form()).getlist("skill")]
    try:
        nv = cvmatch.add_skills(db, v, load_profile(), skills)
        db.commit()
    except ValueError as e:
        return RedirectResponse(f"/jobs/{v.job_id}/approve?error=" + quote(str(e)), status_code=303)
    note = " It's a new version of the CV: approve it again." if nv.id != v.id else ""
    return RedirectResponse(f"/jobs/{v.job_id}/approve?msg=" + quote(f"Added to your CV: {', '.join(cvmatch._name(s) for s in skills)}.{note}"),
                            status_code=303)


@app.post("/jobs/{job_id}/preview")
async def approve_preview(request: Request, job_id: int):
    """Fill the form again (with what you typed so far) and take a new picture."""
    from . import approve
    answers = approve.answers_from(await request.form())
    approve._preview_path(job_id).unlink(missing_ok=True)
    approve.fill_form(job_id, answers)
    return RedirectResponse(f"/jobs/{job_id}/approve?how=form", status_code=303)


@app.post("/jobs/{job_id}/approve")
async def approve_send(request: Request, job_id: int):
    """Approve the CV and apply the way the review screen showed: submit the form, send the email, or (job sites)
    approve the CV for you to upload."""
    from starlette.concurrency import run_in_threadpool
    from . import approve
    form = await request.form()
    how = str(form.get("how", ""))
    answers = approve.answers_from(form)

    def act() -> str:
        from . import autoapply, mailer
        db = SessionLocal()
        try:
            job = _job_or_404(db, job_id)
            v = latest_version(job.cv_versions)
            if not v:
                raise ValueError("There's no CV for this job yet.")
            if v.status != "Approved":
                review(db, v, True, "")
            if how == "form" and not autoapply.available():  # online: the laptop submits it (app/worker.py)
                approve.queue(job.id, "submit", answers, notify=True)
                return ("Approved. Your laptop submits it within a minute while it's on, and the proof comes to "
                        "Telegram and the job's Track tab.")
            if how == "form":
                return autoapply.submit(db, job, answers)
            if how == "email":
                return mailer.send_application(db, job, load_profile(), to=str(form.get("to", "")),
                                               body=str(form.get("body", "")))
            return f"CV approved. Apply on {approve.site_label(job)} with it, then press I applied."
        finally:
            db.close()

    try:
        msg = await run_in_threadpool(act)
    except ValueError as e:
        return RedirectResponse(f"/jobs/{job_id}/approve?how={quote(how)}&error=" + quote(str(e)[:300]), status_code=303)
    return RedirectResponse(f"/jobs/{job_id}/approve?how={quote(how)}&msg=" + quote(msg), status_code=303)


@app.get("/files/{rel:path}")
def files(rel: str):
    try:
        p = output_path(rel)
    except ValueError:
        raise HTTPException(404)
    if not p.is_file():
        raise HTTPException(404)
    return FileResponse(p, filename=p.name)


@app.get("/resumes", response_class=HTMLResponse)
def resumes(request: Request, db: Session = Depends(get_db)):
    base_files = sorted(p.name for p in (OUTPUT / "base").glob("*")) if (OUTPUT / "base").exists() else []
    versions = db.query(CVVersion).order_by(CVVersion.created_at.desc()).all()
    profile = load_profile()
    city = current_city(profile) or "India"
    bases = {k: {**b, "closing": b["closing"].format(city=city)} for k, b in bases_for(profile).items()}
    return page(request, "resumes.html", bases=bases, base_files=base_files, versions=versions)


@app.post("/resumes/base")
def resumes_base():
    generate_base_cvs()
    return RedirectResponse("/resumes", status_code=303)


@app.post("/jobs/{job_id}/edit")
def job_edit(job_id: int, title: str = Form(...), company: str = Form(...), location: str = Form(""),
             work_arrangement: str = Form("unknown"), posted_date: str = Form(""), job_url: str = Form(""),
             apply_url: str = Form(""), description: str = Form(""), experience_text: str = Form(""),
             experience_min_years: str = Form(""), salary_text: str = Form(""), salary_currency: str = Form(""),
             salary_min_annual: str = Form(""), salary_max_annual: str = Form(""), sponsorship: str = Form("unstated"),
             relocation: str = Form("unstated"), eligibility_notes: str = Form(""), db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    job.title, job.company, job.location = title.strip(), company.strip(), location.strip()
    job.work_arrangement, job.posted_date = work_arrangement, _date(posted_date)
    job.job_url, job.apply_url, job.description = job_url.strip(), apply_url.strip(), description.strip()
    job.experience_text, job.experience_min_years = experience_text.strip(), _float(experience_min_years)
    job.salary_text, job.salary_currency = salary_text.strip(), salary_currency.strip().upper()
    job.salary_min_annual, job.salary_max_annual = _float(salary_min_annual), _float(salary_max_annual)
    job.sponsorship, job.relocation, job.eligibility_notes = sponsorship, relocation, eligibility_notes.strip()
    job.dedup_key = dedup_key(job.company, job.title, job.location)  # so a later search finds it under its new name
    rescore(job)
    db.commit()
    return RedirectResponse(f"/jobs/{job.id}#fit", status_code=303)


@app.post("/jobs/{job_id}/status")
def job_status(job_id: int, status: str = Form(...), reason: str = Form(""), back: str = Form(""),
               db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    change_status(db, job, status, reason)
    if status == "Not Interested" and reason:
        db.add(Feedback(job_id=job.id, kind="not_interested", detail=reason))
    elif status in ("Shortlisted", "Interview Scheduled", "Offer Received", "Rejected"):
        db.add(Feedback(job_id=job.id, kind=status.lower().replace(" ", "_"), detail=f"{job.title} @ {job.company}"))
    db.commit()
    return RedirectResponse(auth.safe_next(back) if back else f"/jobs/{job.id}#track", status_code=303)


@app.post("/jobs/{job_id}/tracker")
def job_tracker(job_id: int, cv_version: str = Form(""), applied_date: str = Form(""),
                recruiter_contact: str = Form(""), interview_dates: str = Form(""), follow_up_date: str = Form(""),
                salary_offered: str = Form(""), notes: str = Form(""), db: Session = Depends(get_db)):
    job = _job_or_404(db, job_id)
    job.cv_version, job.applied_date = cv_version.strip(), _date(applied_date)
    job.recruiter_contact, job.interview_dates = recruiter_contact.strip(), interview_dates.strip()
    job.follow_up_date, job.salary_offered, job.notes = _date(follow_up_date), salary_offered.strip(), notes
    db.commit()
    return RedirectResponse(f"/jobs/{job.id}#track", status_code=303)


@app.post("/jobs/{job_id}/verify")
def job_verify(job_id: int, db: Session = Depends(get_db)):
    verify_link(db, _job_or_404(db, job_id))
    return RedirectResponse(f"/jobs/{job_id}#fit", status_code=303)


@app.post("/jobs/{job_id}/delete")
def job_delete(job_id: int, db: Session = Depends(get_db)):
    db.delete(_job_or_404(db, job_id))
    db.commit()
    return RedirectResponse("/jobs", status_code=303)


@app.post("/rescore")
def rescore_all(db: Session = Depends(get_db)):
    from .services import rescore_all_jobs
    rescore_all_jobs(db)
    return RedirectResponse("/jobs", status_code=303)


@app.get("/applications")
def applications_page():
    return RedirectResponse("/tracker", status_code=301)  # the name people expect: the menu calls it Applications


@app.get("/tracker", response_class=HTMLResponse)
def tracker(request: Request, stage: str = "", db: Session = Depends(get_db)):
    jobs = db.query(Job).order_by(Job.follow_up_date.is_(None), Job.follow_up_date, Job.score.desc()).all()
    columns = display.board(jobs)
    saved = len(columns.pop("saved")["jobs"])  # not sent yet: those wait under Approve, not here
    if stage not in columns:  # on a phone one stage shows at a time: start with the first that has something in it
        stage = next((k for k in ("applied", "interview", "offer") if columns[k]["jobs"]), "applied")
    return page(request, "tracker.html", columns=columns, stage=stage, today=date.today(), saved=saved,
                new=sum(j.status in display.NEW for j in jobs))


@app.post("/email/inbound")
async def email_inbound(request: Request):
    """Online version: the gateway passes on an email the person forwarded to their Elakku address."""
    if not HOSTED:
        raise HTTPException(404)
    raw = await request.body()
    if not raw or len(raw) > 5_000_000:
        raise HTTPException(400, "Empty or too large")
    from starlette.concurrency import run_in_threadpool
    return await run_in_threadpool(gmail.receive_forwarded, raw)


@app.get("/extension.zip")
def extension_download():
    """The browser extension, ready to load in Chrome or Edge (Extensions -> Developer mode -> Load unpacked)."""
    return Response(extension_api.extension_zip(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="elakku-extension.zip"'})


@app.get("/more", response_class=HTMLResponse)
def more(request: Request):
    return page(request, "more.html")


@app.get("/.well-known/assetlinks.json")
def assetlinks():
    """Lets the Android app (app/android.py) open this Elakku full screen; public, like the site's icon."""
    return android.asset_links()


@app.get("/sw.js")
def service_worker():
    """Served from the root so it can cover the whole app (needed to install Elakku on a phone's home screen)."""
    return FileResponse(ROOT / "app" / "static" / "sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.get("/network", response_class=HTMLResponse)
def network_page(request: Request, msg: str = "", error: str = "", db: Session = Depends(get_db)):
    """People you know at the companies of your open jobs, from LinkedIn's Connections.csv (app/network.py)."""
    people = network.load()
    return page(request, "network.html", people=len(people), companies=len({network.norm(p["company"]) for p in people}),
                matches=network.matches(db.query(Job).all(), people), help_url=network.EXPORT_HELP, msg=msg, error=error)


@app.post("/network")
async def network_save(file: UploadFile | None = File(None), forget: str = Form("")):
    if forget:
        network.forget()
        return RedirectResponse("/network?msg=" + quote("Your connections file is removed from Elakku."), status_code=303)
    if not file or not file.filename:
        return RedirectResponse("/network?error=" + quote("Choose your Connections.csv first."), status_code=303)
    data = await file.read(5_000_001)
    if len(data) > 5_000_000:
        return RedirectResponse("/network?error=" + quote("That file is over 5 MB: is it Connections.csv?"), status_code=303)
    try:
        people = network.parse_csv(data.decode("utf-8", errors="replace"))
    except ValueError as e:
        return RedirectResponse("/network?error=" + quote(str(e)), status_code=303)
    network.save(people)
    return RedirectResponse("/network?msg=" + quote(f"Saved {len(people)} connections. Every job now shows who you know there."),
                            status_code=303)


@app.get("/profile/numbers", response_class=HTMLResponse)
def numbers_page(request: Request, msg: str = "", error: str = "", fact: str = ""):
    """Numbers in your CV lines, one question per line, asked once (app/sharpen.py)."""
    from . import sharpen
    profile = load_profile()
    have, total = sharpen.counts(profile)
    return page(request, "numbers.html", todo=sharpen.lacking(profile), done=sharpen.added(profile), have=have, total=total,
                msg=msg, error=error, fact=fact)


@app.post("/profile/numbers")
def numbers_save(job: int = Form(...), h: int = Form(...), action: str = Form("save"), fact: str = Form(""),
                 line: str = Form("")):
    from . import sharpen
    if action == "skip":
        sharpen.skip(job, h)
        return RedirectResponse("/profile/numbers?msg=" + quote("Skipped: it won't be asked again."), status_code=303)
    if action == "undo":
        sharpen.undo(job, h)
        return RedirectResponse("/profile/numbers?msg=" + quote("Put back the way it was."), status_code=303)
    try:
        sharpen.add(job, h, fact, line)
    except ValueError as e:
        return RedirectResponse(f"/profile/numbers?error={quote(str(e))}&fact={quote(fact)}#next", status_code=303)
    sharpen.refresh_later()
    return RedirectResponse("/profile/numbers?msg=" + quote("Saved. New CVs use it, and your waiting CVs are being updated.")
                            + "#next", status_code=303)


@app.get("/stories", response_class=HTMLResponse)
def stories_page(request: Request, msg: str = "", db: Session = Depends(get_db)):
    """Interview stories: a story of your own for each usual question, and debriefs after interviews (app/stories.py)."""
    from . import stories
    data = stories.load()
    jobs = {j.id: j for j in db.query(Job).filter(Job.id.in_([int(k) for k in data["debriefs"]] or [0]))}
    done = [(jobs.get(int(k)), d) for k, d in sorted(data["debriefs"].items(), key=lambda kv: kv[1].get("on", ""), reverse=True)
            if not d.get("skipped")]
    return page(request, "stories.html", rows=stories.bank(load_profile()), due=stories.debrief_due(db), done=done,
                upcoming=stories.upcoming(db), debrief=stories.DEBRIEF, msg=msg)


@app.post("/stories")
def stories_save(key: str = Form(...), text: str = Form(""), line: str = Form("")):
    from . import stories
    stories.keep_story(key[:200], text, line[:500])
    return RedirectResponse("/stories?msg=" + quote("Saved." if text.strip() else "Removed.") + "#bank", status_code=303)


@app.post("/stories/debrief/{job_id}")
async def stories_debrief(request: Request, job_id: int, db: Session = Depends(get_db)):
    from . import stories
    form = await request.form()
    if form.get("action") == "skip":
        job = db.get(Job, job_id)
        if job:
            stories.skip_debrief(job)
        return RedirectResponse("/stories", status_code=303)
    stories.save_debrief(db, job_id, {k: str(form.get(k, "")).strip()[:2000] for k, _ in stories.DEBRIEF})
    return RedirectResponse("/stories?msg=" + quote("Debrief saved: the questions they asked are now first in practice.")
                            + "#debriefs", status_code=303)


@app.get("/profile", response_class=HTMLResponse)
def profile_page(request: Request, saved: int = 0, error: str = "", discard: int = 0, edit: str = ""):
    if discard:
        cvimport.discard_draft()
        return RedirectResponse("/profile", status_code=303)
    draft = cvimport.load_draft()
    profile = draft["profile"] if draft else load_profile()
    try:
        months, claim = experience_months(profile), experience_claim(profile)
    except (ValueError, KeyError, TypeError):
        months, claim = 0, "fill in your start dates"
    from .fields import CHOICES, FIELDS, field_ids
    from .profile_form import job_span, profile_strength
    strength, todo = profile_strength(profile)
    from . import pay
    cur, low, aim = pay.wanted(profile)
    pay_want = {"currency": cur, "min": pay.as_typed(low, cur), "target": pay.as_typed(aim, cur), "min_shown": pay.show(low, cur) if low else ""}
    return page(request, "profile.html", profile=profile, draft=bool(draft), notes=(draft or {}).get("notes", []), pay_want=pay_want,
                edit=edit, strength=strength, todo=todo, spans=[job_span(j) for j in profile.get("employment", [])],
                field_labels=[FIELDS[f]["label"] for f in field_ids(profile)],
                field_choices=CHOICES, my_fields=field_ids(profile), fields_auto=not (profile.get("preferences") or {}).get("fields"),
                text=json.dumps(profile, indent=2, ensure_ascii=False), months=months, claim=claim,
                n_highlights=sum(len(j.get("highlights", [])) for j in profile.get("employment", [])),
                n_skills=sum(len(v) for v in profile.get("skills", {}).values()),
                loc=profile.get("locations", {}), prefs=profile.get("preferences", {}),
                facts=profile.get("application_facts", {}), comp=profile.get("compensation", {}),
                intl_text=international_to_text(profile.get("compensation", {}).get("expected_international")),
                tag_options=PROFILE_TAGS, skill_groups=SKILL_GROUPS, saved=saved, error=error)


def _save_and_rescore(profile: dict, db: Session) -> None:
    save_profile(profile)
    for job in db.query(Job).all():
        rescore(job, profile)
    db.commit()


@app.post("/profile")
async def profile_save(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    draft = cvimport.load_draft() if form.get("from_draft") else None
    try:
        profile = apply_profile_form(draft["profile"] if draft else load_profile(), form)
        if draft:  # keep the edits even if they can't be saved yet
            cvimport.save_draft(profile, draft.get("notes", []))
        _save_and_rescore(profile, db)
    except (ValueError, KeyError) as e:
        back = re.sub(r"[^a-z]", "", form.get("section", ""))
        return RedirectResponse(f"/profile?error={quote(str(e)[:200])}" + (f"&edit={back}" if back else ""), status_code=303)
    cvimport.discard_draft()
    if draft and 1 <= settings.load()["onboarding_step"] <= 6:  # the welcome wizard: on to the job search step
        return RedirectResponse("/welcome?step=3&msg=" + quote("Your profile is saved."), status_code=303)
    if draft and not (profile.get("preferences") or {}).get("target_roles"):
        return RedirectResponse("/setup/search", status_code=303)  # a new profile from a CV: one short step to the first jobs
    section = re.sub(r"[^a-z]", "", form.get("section", ""))  # back to the card you edited
    return RedirectResponse("/profile?saved=1" + (f"#{section}" if section else ""), status_code=303)


@app.post("/profile/json")
def profile_save_json(text: str = Form(...), db: Session = Depends(get_db)):
    try:
        _save_and_rescore(json.loads(text), db)
    except (ValueError, KeyError) as e:
        return RedirectResponse(f"/profile?error={quote(str(e)[:200])}", status_code=303)
    cvimport.discard_draft()
    return RedirectResponse("/profile?saved=1", status_code=303)


@app.get("/setup", response_class=HTMLResponse)
def setup_page(request: Request, error: str = "", db: Session = Depends(get_db)):
    profile = load_profile()
    jobs = db.query(Job).all()
    return page(request, "setup.html", new=is_new_profile(profile), profile=profile, ai=ai_status(), error=error,
                steps=setup_checklist(profile, jobs, gmail.is_connected()))


WORK_MODES = {"any": "Any: on-site, hybrid or remote", "remote": "Remote only", "remote_hybrid": "Remote or hybrid",
              "onsite": "On-site"}


def work_mode(text: str) -> str:
    """The key of a saved work preference; a sentence of your own ("Prefers on-site, also open to remote") is "any"."""
    t = (text or "").strip().lower()
    return next((k for k, v in WORK_MODES.items() if k != "any" and t == v.lower()), "any")


def search_defaults(profile: dict) -> dict:
    """What a new person probably wants, from their own CV: its titles as roles, where they live as the place."""
    from . import chat, pay
    from .resume import clean_title
    prefs, loc = profile.get("preferences") or {}, profile.get("locations") or {}
    titles = [profile.get("current_designation") or ""] + [j.get("title") or "" for j in profile.get("employment") or []]
    roles = prefs.get("target_roles") or [t for t in dict.fromkeys(clean_title(t) for t in titles)
                                          if t and not re.search(r"\b(intern|trainee)\b", t, re.I)][:4]
    home = loc.get("current_working") or (profile.get("contact") or {}).get("location") or ""
    places = loc.get("preferred") or [x for x in [home.split(",")[0].strip(), "Remote"] if x]
    cur, low, aim = pay.wanted(profile)
    return {"roles": roles, "places": places, "home": home, "relocate": str(loc.get("willing_to_relocate") or "").lower().startswith("yes"),
            "mode": work_mode(loc.get("remote_preference")), "modes": WORK_MODES, "currency": cur,
            "currency_chosen": cur if (low or aim or prefs.get("salary_currency")) else "", "currencies": sorted(pay.APPROX_INR),
            "pay_min": pay.as_typed(low, cur), "pay_target": pay.as_typed(aim, cur),
            "notice": (profile.get("application_facts") or {}).get("notice_period", ""), "skip": chat.memory()["hide"],
            "countries": (profile.get("application_facts") or {}).get("authorized_to_work_in")
            or ([home.split(",")[-1].strip()] if "," in home else [])}


WELCOME_STEPS = ["Welcome", "Your CV", "Your search", "AI", "Connect", "Ready"]
PULL: dict = {"state": "", "done": 0, "total": 0, "error": ""}  # the local AI model being downloaded


def ollama_install_command() -> str:
    """The one line that installs Ollama (the free local AI) on this kind of computer."""
    import sys
    if os.name == "nt":
        return "winget install --id Ollama.Ollama -e"
    if sys.platform == "darwin":
        return "brew install ollama   (or download it from ollama.com/download)"
    return "curl -fsSL https://ollama.com/install.sh | sh"


def qr_svg(text: str) -> str:
    """A QR code for a link, as an inline picture (scan it with the phone's camera)."""
    import segno
    return segno.make(text, error="m").svg_inline(scale=4, dark="#111", light="#fff", border=2)


@app.get("/welcome", response_class=HTMLResponse)
def welcome(request: Request, step: int = 0, msg: str = "", error: str = "", db: Session = Depends(get_db)):
    """The welcome wizard: six short steps from nothing to the first jobs and a linked phone (Sprint 10)."""
    from . import ai as ai_mod, telegram
    from .connectors import gmail
    from .fields import CHOICES, field_ids
    saved = settings.load()["onboarding_step"]
    step = max(1, min(6, step or (saved if 1 <= saved <= 6 else 1)))
    if saved < 7 and step > saved:
        settings.save(onboarding_step=step)
    draft = cvimport.load_draft()
    profile = draft["profile"] if draft else load_profile()
    ctx = {"step": step, "steps": WELCOME_STEPS, "msg": msg, "error": error, "new": is_new_profile(profile)}
    if step == 2:
        ctx.update(ai=ai_status(), draft=bool(draft), person=profile.get("name", ""))
    elif step == 3:
        ctx.update(d=search_defaults(profile), field_choices=CHOICES, my_fields=field_ids(profile))
    elif step == 4:
        status = ai_mod.ai_status()
        ctx.update(ai=status, advice=ai_mod.recommend(), cfg=ai_mod.ai_settings(), free_ai=ai_mod.FREE,
                   model=ai_mod.OLLAMA_MODEL, install_cmd=ollama_install_command(), pull=PULL,
                   local_ready=status.get("available") and ai_mod.ai_settings()["provider"] == "local")
    elif step == 5:
        tg = telegram.load()
        link = f"https://t.me/{tg['bot']}?start={tg['code']}" if tg.get("bot") and tg.get("code") and not tg.get("chat_id") else ""
        ctx.update(tg=tg, tg_on=bool(telegram.token()) and not HOSTED, tg_link=link, tg_qr=qr_svg(link) if link else "",
                   gmail_on=gmail.is_connected(), g=gmail.load_settings(), discord=_discord_state(), relay=_relay_state(),
                   storage=__import__("app.connectors.secrets", fromlist=["x"]).backend_name())
    elif step == 6:
        from . import share
        here = [a["url"] for a in auth.addresses(PORT) if not LOCAL_LINK.match(a["url"])]
        sh = share.status()
        ctx.update(lan=here, lan_qr=qr_svg(here[0]) if here else "", has_password=auth.has_password(),
                   share=sh, share_qr=qr_svg(sh["url"]) if sh.get("url") else "", tg_linked=telegram_linked(),
                   jobs=db.query(Job).count(), apk_qr=qr_svg(android.download_url()))
    return page(request, "welcome.html", **ctx)


LOCAL_LINK = re.compile(r"https?://(127\.|localhost|\[::1\])")


@app.post("/share")
def share_toggle(action: str = Form("start"), next: str = Form("/connections")):
    """Share this Elakku through a private link (app/share.py), or stop sharing. A password comes first."""
    from . import share, telegram
    if HOSTED:
        raise HTTPException(404)
    if action == "stop":
        share.stop()
        return _back(next, msg="Sharing stopped: the private link no longer works.")
    if not auth.has_password():
        return _back(next, error="Set a password first (Connections → Other devices): anyone with the link would "
                                 "otherwise reach your Elakku.")
    share.start(PORT, notify=telegram.notify)
    return _back(next, msg="Making your private link: it appears here in about half a minute (refresh), and in Telegram.")


@app.post("/welcome/done")
def welcome_done():
    settings.save(onboarding_step=7)
    return RedirectResponse("/?msg=" + quote("You're set up. New jobs come every morning: say yes or no, check the CV, "
                                             "approve, and Elakku does the rest."), status_code=303)


@app.post("/welcome/ai/pull")
def welcome_ai_pull():
    """Download the local AI model in the background (Ollama's own download, with progress)."""
    from . import ai as ai_mod
    if PULL["state"] == "downloading":
        return {"ok": True}
    PULL.update(state="downloading", done=0, total=0, error="")

    def run():
        try:
            with httpx.stream("POST", f"{ai_mod.OLLAMA_URL}/api/pull", json={"model": ai_mod.OLLAMA_MODEL, "stream": True},
                              timeout=httpx.Timeout(30, read=600)) as r:
                for line in r.iter_lines():
                    if not line.strip():
                        continue
                    d = json.loads(line)
                    if d.get("error"):
                        raise ValueError(d["error"])
                    if d.get("total"):
                        PULL.update(done=d.get("completed", 0), total=d["total"])
            ai_mod.save_ai_settings("local", "", "")
            PULL.update(state="ready")
        except Exception as e:  # Ollama not running, no internet, out of disk space
            PULL.update(state="failed", error=str(e)[:200] or type(e).__name__)
    import threading
    threading.Thread(target=run, daemon=True, name="ollama-pull").start()
    return {"ok": True}


@app.get("/welcome/ai/pull")
def welcome_ai_pull_status():
    return PULL


@app.get("/setup/search", response_class=HTMLResponse)
def setup_search_page(request: Request, error: str = ""):
    """The one step between a profile and the first jobs: which jobs, and where."""
    return page(request, "setup_search.html", d=search_defaults(load_profile()), error=error)


@app.post("/setup/search")
def setup_search_save(roles: str = Form(""), places: str = Form(""), relocate: str = Form(""), mode: str = Form(""),
                      pay_min: str = Form(""), pay_target: str = Form(""), notice: str = Form(""), skip: str = Form(""),
                      countries: str = Form(""), currency: str = Form(""), fields: list[str] = Form([]),
                      next: str = Form(""), db: Session = Depends(get_db)):
    from . import firstrun
    from .fields import FIELDS
    try:
        if fields:  # the field(s) you ticked in the welcome wizard: they decide how jobs are scored
            profile = load_profile()
            profile.setdefault("preferences", {})["fields"] = [f for f in fields if f in FIELDS]
            save_profile(profile)
        started = firstrun.save(db, skip=skip, roles=roles, places=places, relocate=relocate, mode=mode, pay_min=pay_min,
                                pay_target=pay_target, notice=notice, countries=countries, currency=currency)
    except ValueError as e:
        return _back(next or "/setup/search", error=str(e))
    msg = ("Looking for your first jobs now: they appear here in a few minutes. Then decide on each one under Swipe."
           if started else "Saved. A job search is already running: its jobs appear here when it ends.")
    return _back(next or "/", msg=msg)


def _back(url: str, msg: str = "", error: str = "", anchor: str = "") -> RedirectResponse:
    """Back to a page of this site with a message: the welcome wizard's next step, or where the form came from."""
    url = auth.safe_next(url)
    words = ("error=" + quote(error)) if error else ("msg=" + quote(msg)) if msg else ""
    if words:
        url += ("&" if "?" in url else "?") + words
    return RedirectResponse(url + (f"#{anchor}" if anchor else ""), status_code=303)


@app.post("/setup/import")
async def setup_import(cv: UploadFile = File(...), next: str = Form("")):
    if next:  # from the welcome wizard: its errors show there
        response = await _setup_import(cv)
        where = response.headers.get("location", "")
        if where.startswith("/setup?error="):
            return _back(next, error=unquote(where.split("=", 1)[1]))
        return response
    return await _setup_import(cv)


async def _setup_import(cv: UploadFile):
    suffix = Path(cv.filename or "").suffix.lower()
    if suffix == ".zip":  # LinkedIn's export of your own data: profile, jobs, education, skills and connections
        from . import linkedin_export
        data = await cv.read(20_000_001)
        if len(data) > 20_000_000:
            return RedirectResponse("/setup?error=" + quote("That zip is over 20 MB. Ask LinkedIn for the smaller archive "
                                                            "(Connections and Profile only)."), status_code=303)
        try:
            profile, people, notes = linkedin_export.build_draft(load_profile(), data)
        except ValueError as e:
            return RedirectResponse("/setup?error=" + quote(str(e)), status_code=303)
        if people:
            network.save(people)
        cvimport.save_draft(profile, notes)
        return RedirectResponse("/profile", status_code=303)
    if suffix not in (".pdf", ".docx", ".txt"):
        return RedirectResponse("/setup?error=" + quote("Upload a PDF, DOCX or TXT file, or LinkedIn's zip."), status_code=303)
    folder = DATA_DIR / "source_cvs"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"imported-{datetime.now():%Y%m%d-%H%M%S}{suffix}"
    dest.write_bytes(await cv.read())
    text = cvimport.extract_text(dest)
    if len(text.strip()) < 100:
        return RedirectResponse("/setup?error=" + quote("Couldn't read text from that file (a scanned image?). Try the DOCX or a text-based PDF."),
                                status_code=303)
    from starlette.concurrency import run_in_threadpool
    profile, notes = await run_in_threadpool(cvimport.build_draft, load_profile(), text)  # the AI read can be slow
    cvimport.save_draft(profile, notes)
    return RedirectResponse("/profile", status_code=303)


@app.get("/discovery", response_class=HTMLResponse)
def discovery_page(request: Request, msg: str = "", error: str = "", db: Session = Depends(get_db)):
    runs = db.query(DiscoveryRun).order_by(DiscoveryRun.started_at.desc()).limit(15).all()
    from .fields import is_odoo
    cfg = load_config()
    names = {"odoo_partners": "Odoo partner career pages", "shine": "Shine", "cutshort": "Cutshort", "remotive": "Remotive",
             "wwr": "We Work Remotely", "himalayas": "Himalayas", "jobicy": "Jobicy", "arbeitnow": "Arbeitnow", "jooble": "Jooble"}
    from .sources import jooble
    has_jooble = bool(jooble.key())
    on = [names[k] for k, v in cfg["sources"].items() if v.get("enabled") and k in names and (k != "jooble" or has_jooble)]
    return page(request, "discovery.html", runs=runs, running=is_running(), msg=msg, error=error, jooble_key=has_jooble,
                config=json.dumps(cfg, indent=2), schedule=schedule_status(), watchlist=_watchlist_rows(),
                schedule_in_app=daily_in_app(), autostart=_autostart_state(request),
                odoo=is_odoo(load_profile()), max_years=cfg["max_years_asked"], sources_on=", ".join(on[:-1]) + (" and " + on[-1] if len(on) > 1 else "".join(on)))


def _autostart_state(request: Request) -> dict:
    """Whether to offer "open by itself when you sign in" (the double-click Elakku, opened on this computer)."""
    if HOSTED or not MINE or not auth.is_local(request):
        return {"offer": False, "on": False}
    from . import autostart
    return {"offer": True, "on": autostart.enabled()}


@app.post("/autostart")
def autostart_switch(request: Request, action: str = Form(...), back: str = Form("/discovery")):
    """Open the double-click Elakku by itself, quietly, when you sign in to this computer (app/autostart.py)."""
    if not _autostart_state(request)["offer"] or action not in ("on", "off"):
        raise HTTPException(404)
    from . import autostart
    path, _, part = auth.safe_next(back).partition("#")  # the message goes before the #section
    try:
        said = "msg=" + quote(autostart.switch(action == "on"))
    except OSError as e:
        said = "error=" + quote(f"Couldn't change it: {e}")
    return RedirectResponse(f"{path}?{said}" + (f"#{part}" if part else ""), status_code=303)


def _watchlist_rows() -> list[dict]:
    rows = []
    for url in load_config()["sources"].get("ats_watchlist", {}).get("companies", []):
        found = ats.detect(url)
        rows.append({"url": url, "system": ats.LABELS[found[0]] if found else "", "slug": found[1] if found else ""})
    return rows


@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, next: str = "/", error: str = ""):
    if auth.is_local(request):
        return RedirectResponse(auth.safe_next(next), status_code=303)
    return templates.TemplateResponse(request, "login.html", {"next": auth.safe_next(next), "error": error,
                                                               "has_password": auth.has_password(), "asset_v": asset_version()})


@app.post("/login")
def login(request: Request, password: str = Form(""), next: str = Form("/")):
    who = request.client.host if request.client else "?"
    if auth.too_many_failures(who):
        error = "Too many wrong passwords. Wait 15 minutes and try again."
    elif auth.has_password() and auth.check_password(password):
        r = RedirectResponse(auth.safe_next(next), status_code=303)
        https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
        r.set_cookie(auth.COOKIE, auth.new_session(), max_age=auth.SESSION_DAYS * 86400, httponly=True,
                     samesite="lax", secure=https)
        log.info("Signed in from %s", who)
        return r
    else:
        auth.record_failure(who)
        log.warning("Wrong password from %s", who)
        error = "Wrong password."
    return RedirectResponse(f"/login?next={quote(auth.safe_next(next))}&error={quote(error)}", status_code=303)


@app.post("/logout")
def logout():
    r = RedirectResponse("/login", status_code=303)
    r.delete_cookie(auth.COOKIE)
    return r


@app.post("/connections/devices")
def devices_save(request: Request, action: str = Form(...), password: str = Form(""), confirm: str = Form(""),
                 current: str = Form("")):
    local = auth.is_local(request)
    back = lambda text, kind="msg": RedirectResponse(f"/connections?{kind}={quote(text)}#devices", status_code=303)
    if action == "password":
        if auth.has_password() and not local and not auth.check_password(current):
            return back("Your current password is wrong.", "error")
        if password != confirm:
            return back("The two passwords don't match.", "error")
        try:
            auth.set_password(password)  # also signs out every other device
        except ValueError as e:
            return back(str(e), "error")
        r = back("Password saved. Other devices must sign in again.")
        if not local:  # keep this device signed in
            r.set_cookie(auth.COOKIE, auth.new_session(), max_age=auth.SESSION_DAYS * 86400, httponly=True, samesite="lax")
        return r
    if action == "sign_out_all":
        auth.sign_out_everywhere()
        return back("All other devices are signed out.")
    if not local:
        return back("Only possible on the computer Elakku runs on.", "error")
    if action == "allow":
        if not auth.has_password():
            return back("Set a password first.", "error")
        auth.set_listen_host("0.0.0.0")
        os.environ["ELAKKU_HOST_SAVED"] = "0.0.0.0"
        return back("Saved. Restart Elakku (Ctrl+C, then ./run.sh) and your other devices can open it.")
    if action == "local_only":
        auth.set_listen_host("127.0.0.1")
        os.environ["ELAKKU_HOST_SAVED"] = "127.0.0.1"
        return back("Saved. After a restart, only this computer can open Elakku.")
    if action == "remove_password":
        auth.remove_password()
        return back("Password removed. Other devices can't open Elakku until you set one.")
    return back("Unknown action.", "error")


@app.post("/connections/telegram")
def telegram_save(action: str = Form(...), bot_token: str = Form(""), next: str = Form("")):
    from . import telegram
    try:
        if action == "connect":
            telegram.connect(bot_token)
            telegram.start_polling()
            msg = "Bot connected. Now open the link below on your phone and press Start."
        elif action == "test":
            msg = "Test message sent." if telegram.notify("Elakku test", "Telegram alerts work.") else "Couldn't send: link your chat first."
        else:
            telegram.disconnect()
            msg = "Telegram disconnected. Delete the bot in @BotFather if you don't need it any more."
    except Exception as e:
        return _back(next or "/connections", error=f"Telegram: {e}", anchor="" if next else "telegram")
    return _back(next or "/connections", msg=msg, anchor="" if next else "telegram")


@app.post("/connections/discord")
def discord_save(action: str = Form("connect"), bot_token: str = Form("")):
    """Discord as another chat app (app/discord_bot.py): connect its bot with the token you pasted, or disconnect."""
    from . import discord_bot
    try:
        if action == "disconnect":
            discord_bot.disconnect()
            msg = "Discord disconnected."
        else:
            got = discord_bot.connect(bot_token)
            discord_bot.start()
            msg = f"Bot @{got['bot']} connected. Now: " + got["steps"].replace("\n", " ")
    except ValueError as e:
        return RedirectResponse("/connections?error=" + quote(f"Discord: {e}") + "#discord", status_code=303)
    return RedirectResponse("/connections?msg=" + quote(msg) + "#discord", status_code=303)


@app.post("/connections/relay")
def relay_save(action: str = Form("setup"), token: str = Form("")):
    """The always-on relay (app/relay.py): set it up in your Cloudflare account with the token you pasted, or off."""
    import httpx
    from . import relay, telegram
    try:
        if HOSTED:  # the server's bot belongs to the server: its owner asks the gateway
            r = httpx.post(os.environ["ELAKKU_GATEWAY_URL"] + "/internal/relay", timeout=180,
                           headers={"x-elakku-gateway": os.environ.get("ELAKKU_GATEWAY_SECRET", "")},
                           json={"uid": int(os.environ.get("ELAKKU_UID") or 0), "action": action, "token": token})
            d = r.json() if r.status_code == 200 else {"ok": False, "message": f"The server refused ({r.status_code})."}
            if not d.get("ok"):
                raise ValueError(d.get("message"))
            msg = d["message"]
        elif action == "off":
            relay.forget()
            msg = "Relay turned off. Restart Elakku to take the bot back from it."
        else:
            if not telegram.token():
                raise ValueError("Connect your Telegram bot first (the Telegram section above).")
            cfg = relay.deploy(token, telegram.token(), telegram.load().get("chat_id") or "")
            msg = f"Always on: your bot now goes through {cfg['url']}. Restart Elakku once so it collects from there."
    except (ValueError, httpx.HTTPError, KeyError) as e:
        return RedirectResponse("/connections?error=" + quote(f"Relay: {e}") + "#relay", status_code=303)
    return RedirectResponse("/connections?msg=" + quote(msg) + "#relay", status_code=303)


@app.post("/connections/mail")
def mail_save(action: str = Form("save"), address: str = Form("")):
    """The Google Apps Script that sends applications from your Gmail: save its address (checked), or forget it."""
    from . import mailer
    try:
        if action == "disconnect":
            mailer.disconnect()
            msg = "Email sending is off. Elakku keeps only the script's secret, which does nothing on its own."
        else:
            sender = mailer.connect(address)
            msg = f"Email sending is ready: applications go from {sender or 'your Gmail'}."
    except ValueError as e:
        return RedirectResponse("/connections?error=" + quote(f"Email sending: {e}") + "#mail", status_code=303)
    return RedirectResponse("/connections?msg=" + quote(msg) + "#mail", status_code=303)


@app.post("/jobs/{job_id}/send")
def job_send(job_id: int, to: str = Form(""), with_letter: str = Form(""), body: str = Form(""), back: str = Form(""),
             db: Session = Depends(get_db)):
    """Send the approved application by email, from your Gmail. Only when you press Send."""
    from . import mailer
    job = _job_or_404(db, job_id)
    try:
        msg = mailer.send_application(db, job, load_profile(), to=to, with_letter=with_letter == "on", body=body)
    except ValueError as e:
        if back:
            return RedirectResponse(auth.safe_next(back) + "?msg=" + quote(f"Not sent ({job.title}): {e}") + f"#ready-{job.id}", status_code=303)
        return RedirectResponse(f"/jobs/{job.id}?channel=email&msg=" + quote(f"Not sent: {e}") + "#apply", status_code=303)
    if back:
        return RedirectResponse(auth.safe_next(back) + "?msg=" + quote(msg), status_code=303)
    return RedirectResponse(f"/jobs/{job.id}?msg=" + quote(msg) + "#track", status_code=303)


@app.post("/connections/ai")
def ai_save(action: str = Form("save"), provider: str = Form("local"), model: str = Form(""), api_key: str = Form(""),
            free_key: str = Form(""), next: str = Form("")):
    """Choose local AI, a free online AI or Claude (with the person's own key), test it, or remove the keys."""
    from . import ai
    try:
        if action == "forget":
            ai.forget_claude_key()
            msg = "Keys removed. Elakku uses the local AI again."
        else:
            ai.save_ai_settings(provider, model, free_key if provider in ai.FREE else api_key)
            msg = "AI settings saved."
            if action == "test":
                status = ai.ai_status()
                if not status["available"]:
                    raise ValueError(status["message"])
                reply = ai.chat_json('Reply with JSON only: {"ok": true}', "Are you there?", status["model"], timeout=60)
                if not (isinstance(reply, dict) and reply.get("ok")):
                    raise ValueError("The AI answered, but not as expected. Try again.")
                msg = f"{status['message'].split('.')[0]}: it answered."
    except (ValueError, ai.AIError) as e:
        return _back(next or "/connections", error=f"AI: {e}", anchor="" if next else "ai")
    except Exception as e:  # e.g. Ollama not running during a test
        return _back(next or "/connections", error=f"AI: {type(e).__name__}", anchor="" if next else "ai")
    return _back(next or "/connections", msg=msg, anchor="" if next else "ai")


@app.post("/telegram/command")
async def telegram_command(request: Request):
    """Online version: a message from the person's linked Telegram chat, passed on by the gateway."""
    if not HOSTED:
        raise HTTPException(404)
    from starlette.concurrency import run_in_threadpool
    from . import telegram
    text = (await request.json()).get("text", "")
    return {"reply": await run_in_threadpool(telegram.answer, text)}


@app.post("/telegram/update")
async def telegram_update(request: Request):
    """Online version: a button tap, a reply or /swipe from the person's linked chat, passed on by the gateway.
    The answer (cards, the CV, the form's picture) goes to the chat from here (app/tgui.py)."""
    if not HOSTED:
        raise HTTPException(404)
    from starlette.concurrency import run_in_threadpool
    from . import tgui
    body = await request.json()
    os.environ["ELAKKU_TELEGRAM_CHAT"] = str(body.get("chat") or "")  # linked after this workspace started
    await run_in_threadpool(tgui.handle, body.get("update") or {})
    return {"ok": True}


@app.post("/whatsapp/update")
async def whatsapp_update(request: Request):
    """Online version: a message or tap from the person's linked WhatsApp, passed on by the gateway. Answered with the
    same steps as Telegram, on WhatsApp (app/whatsapp.py)."""
    if not HOSTED:
        raise HTTPException(404)
    from starlette.concurrency import run_in_threadpool
    from . import whatsapp
    os.environ["ELAKKU_WHATSAPP"] = "1"  # linked after this workspace started
    await run_in_threadpool(whatsapp.handle, await request.json())
    return {"ok": True}


@app.post("/connections/phone")
def phone_save(action: str = Form("save"), server: str = Form("https://ntfy.sh")):
    phone = notify.load_phone()
    if action == "off":
        phone["enabled"] = False
    else:
        server = server.strip().rstrip("/") or "https://ntfy.sh"
        if not server.startswith("https://") and (HOSTED or not server.startswith("http://127.0.0.1:")):
            return RedirectResponse("/connections?error=" + quote("The ntfy server must be an https:// address."), status_code=303)
        if HOSTED:
            from .sources.fetch import _public
            try:
                _public(server)  # not the server itself or the network it sits in
            except ValueError as e:
                return RedirectResponse("/connections?error=" + quote(str(e)) + "#phone", status_code=303)
        phone = {"enabled": True, "server": server, "topic": phone.get("topic") or notify.new_topic()}
        if action == "new_topic":
            phone["topic"] = notify.new_topic()
    notify.save_phone(phone)
    if action == "test":
        ok = notify.push("Elakku test", "Phone alerts work. You'll get one after each daily search that finds jobs.",
                         settings=phone)
        return RedirectResponse("/connections?msg=" + quote("Test alert sent." if ok else "Couldn't reach the ntfy server.")
                                + "#phone", status_code=303)
    return RedirectResponse("/connections?msg=" + quote("Phone alerts saved.") + "#phone", status_code=303)


@app.get("/calendar.ics")
def calendar_file(db: Session = Depends(get_db)):
    return Response(notify.calendar(db.query(Job).all(), PUBLIC_URL if HOSTED and PUBLIC_URL else f"http://{HOST}:{PORT}"), media_type="text/calendar",
                    headers={"Content-Disposition": 'attachment; filename="elakku.ics"'})


@app.post("/discovery/watchlist")
def discovery_watchlist(companies: str = Form("")):
    cfg = load_config()
    urls = list(dict.fromkeys(u.strip() for u in companies.splitlines() if u.strip()))
    cfg["sources"]["ats_watchlist"] = {**cfg["sources"].get("ats_watchlist", {}), "enabled": True, "companies": urls}
    save_config(cfg)
    unknown = [u for u in urls if not ats.detect(u)]
    msg = f"Watchlist saved: {len(urls) - len(unknown)} compan{'y' if len(urls) - len(unknown) == 1 else 'ies'} will be searched."
    if unknown:
        msg += f" {len(unknown)} link(s) aren't a supported job system."
    return RedirectResponse("/discovery?msg=" + quote(msg), status_code=303)


@app.post("/discovery/jooble")
def discovery_jooble(key: str = Form(""), action: str = Form("save")):
    """Your free Jooble API key, kept with your other passwords (never in the search settings or the log)."""
    from .connectors.secrets import delete_secret, set_secret
    from .sources import jooble
    if action == "remove":
        delete_secret(jooble.SECRET)
        return RedirectResponse("/discovery?msg=" + quote("Jooble key removed: Jooble is left out of the search.") + "#jooble",
                                status_code=303)
    key = key.strip()
    if not re.fullmatch(r"[A-Za-z0-9-]{16,80}", key):
        return RedirectResponse("/discovery?error=" + quote("That doesn't look like a Jooble key: copy the whole key from "
                                                             "Jooble's email or page, letters, digits and dashes.") + "#jooble",
                                status_code=303)
    set_secret(jooble.SECRET, key)
    return RedirectResponse("/discovery?msg=" + quote("Jooble key saved. The next search includes Jooble's jobs.") + "#jooble",
                            status_code=303)


@app.post("/discovery/run")
def discovery_run():
    from . import worker
    if worker.helper_only():
        return RedirectResponse("/?msg=" + quote("Searches run on the online Elakku now: open it to see new jobs."), status_code=303)
    started = start_background("manual")
    return RedirectResponse("/discovery?msg=" + ("Search started. It takes a few minutes; refresh this page to see progress."
                                                  if started else "A search is already running."), status_code=303)


@app.post("/discovery/schedule")
def discovery_schedule(action: str = Form(...), back: str = Form("/discovery")):
    """Turn the daily automatic search on or off on this computer (schedule.sh, your crontab). Laptop only."""
    if HOSTED or action not in ("install", "remove"):
        raise HTTPException(404)
    if daily_in_app():  # no crontab here, or the double-click Elakku: Elakku starts the search itself while it's open
        settings.save(daily_in_app=int(action == "install"))
        _clear_old_cron_line()
        start_daily_loop()
        msg = ("The daily search is on: Elakku starts it each morning while it's open (from 08:00, or as soon as it's "
               "open after that)." if action == "install" else "The daily search is off.")
        return RedirectResponse(auth.safe_next(back) + "?msg=" + quote(msg), status_code=303)
    try:
        out = subprocess.run([str(ROOT / "schedule.sh"), action], capture_output=True, text=True, timeout=20)
        msg = (out.stdout or out.stderr).strip().splitlines()[-1] if (out.stdout or out.stderr) else "Done."
    except (OSError, subprocess.TimeoutExpired) as e:
        msg = f"Couldn't change the schedule: {e}"
    _SCHEDULE["status"] = ""  # ask the crontab again
    return RedirectResponse(auth.safe_next(back) + "?msg=" + quote(msg), status_code=303)


def search_health(last_run, now: datetime | None = None) -> dict | None:
    """Is the daily search working on this computer? None when it is. Otherwise what's wrong, for the Today page:
    the schedule is off, or it's on but nothing has run for more than a day (laptop off, or a failing search).
    Online the search is started by GitHub each morning, so only a missing or failing run is reported."""
    now = now or datetime.now()
    since = last_run.started_at if last_run else None
    stale = since is None or (now - since).total_seconds() > 30 * 3600
    from . import worker
    if not HOSTED and worker.load().get("on"):  # this laptop helps the online Elakku, which runs the daily search
        return None
    schedule = "online" if HOSTED else schedule_status()
    if HOSTED and (not stale or since is None):  # online, a new account simply hasn't had its first morning yet
        return None
    if schedule == "installed" and not stale:
        return None
    return {"schedule": schedule, "since": since, "stale": stale,
            "failed": bool(last_run and last_run.status not in ("done", "running"))}


@app.post("/discovery/alert")
def discovery_alert(text: str = Form(...)):
    found, added = import_alert(text)
    msg = f"Found {found} job link(s) in the email; added {added} new relevant job(s)."
    if found == 0:
        msg = "No LinkedIn, Naukri or Indeed job links found. Paste the whole alert email, including its links."
    return RedirectResponse(f"/discovery?msg={msg}", status_code=303)


@app.post("/discovery/config")
def discovery_config(text: str = Form(...)):
    try:
        save_config(json.loads(text))
    except (ValueError, KeyError, re.error) as e:
        return RedirectResponse(f"/discovery?error=Not saved: {str(e)[:200]}", status_code=303)
    return RedirectResponse("/discovery?msg=Search settings saved.", status_code=303)


_SCHEDULE = {"at": 0.0, "status": ""}


MINE = os.environ.get("ELAKKU_MINE") == "1"  # started by `python start.py mine` (the double-click Elakku)
DAILY_EVERY = 30 * 60  # seconds between the in-app loop's checks; app.discover --if-due decides whether to search


def daily_in_app() -> bool:
    """Whether the daily search is started by Elakku itself while it's open, instead of the crontab: on a computer
    without one (Windows), and for the double-click Elakku, whose data folder the crontab line doesn't know."""
    import shutil
    return not HOSTED and (MINE or os.name == "nt" or shutil.which("crontab") is None)


def run_daily_here(run=subprocess.run) -> int | None:
    """What the crontab line runs, once: `app.discover --if-due` with this Elakku's own settings (its data folder
    included), its output added to logs/discovery-cron.log. None when it's off, or this laptop helps the online
    Elakku (the search runs there)."""
    from . import worker
    from .config import LOG_DIR
    import sys
    if not (daily_in_app() and settings.load()["daily_in_app"]) or worker.helper_only():
        return None
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    with open(LOG_DIR / "discovery-cron.log", "a", encoding="utf-8") as out:
        try:
            return run([sys.executable, "-m", "app.discover", "--if-due"], cwd=ROOT, env=dict(os.environ),
                       stdout=out, stderr=subprocess.STDOUT, timeout=3 * 3600).returncode
        except (OSError, subprocess.SubprocessError) as e:
            out.write(f"{datetime.now():%Y-%m-%d %H:%M} The daily search didn't start: {e}\n")
            return None


_DAILY = {"started": False}


def start_daily_loop() -> None:
    """Checks every half hour while Elakku is open (the first 2 minutes after it starts); one search at a time,
    since each check waits for its run. Not online, and not in tests (ELAKKU_DAILY_LOOP=0)."""
    import threading
    if _DAILY["started"] or HOSTED or os.environ.get("ELAKKU_DAILY_LOOP") == "0" or not daily_in_app():
        return
    _DAILY["started"] = True

    def loop():
        sleep_awake(120)
        while True:
            try:
                run_daily_here()
            except Exception as e:  # never stops the loop
                log.warning("Daily search check: %s", e)
            sleep_awake(DAILY_EVERY)
    threading.Thread(target=loop, daemon=True, name="elakku-daily").start()


def sleep_awake(seconds: float, step: float = 60, clock=time.time, nap=time.sleep) -> None:
    """Wait `seconds` by the wall clock: a computer's sleep doesn't count for time.sleep, so after a night asleep the
    daily search waited up to another half hour once the lid opened; this checks every `step` seconds."""
    end = clock() + seconds
    while (left := end - clock()) > 0:
        nap(min(step, left))


def _clear_old_cron_line(run=subprocess.run) -> None:
    """The double-click Elakku once used the crontab too, but its line searched the program folder, not your data
    folder. Removed when you switch the daily search here, if the program folder has no profile of its own (nobody
    uses that folder's data); only Elakku's own marked line is touched (schedule.sh remove)."""
    if not MINE or os.name == "nt" or (ROOT / "data" / "master_profile.json").exists():
        return
    try:
        out = run([str(ROOT / "schedule.sh"), "status"], capture_output=True, text=True, timeout=20).stdout
        if "elakku-discovery" in out or "jobpilot-discovery" in out:
            run([str(ROOT / "schedule.sh"), "remove"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        pass


def schedule_status() -> str:
    """Whether the daily search is in this computer's crontab; asked at most once a minute (Today asks on every load).
    Where Elakku starts it itself (daily_in_app), whether that is switched on."""
    if daily_in_app():
        return "installed" if settings.load()["daily_in_app"] else "not installed"
    if _SCHEDULE["status"] and time.monotonic() - _SCHEDULE["at"] < 60:
        return _SCHEDULE["status"]
    try:
        out = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    status = "installed" if ("elakku-discovery" in out or "jobpilot-discovery" in out) else "not installed"
    _SCHEDULE.update(at=time.monotonic(), status=status)
    return status


@app.get("/export.csv")
def export_csv(db: Session = Depends(get_db)):
    jobs = db.query(Job).order_by(Job.id).all()
    name = f"elakku-{datetime.now():%Y%m%d}.csv"
    return Response(to_csv(jobs), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/export.xlsx")
def export_xlsx(db: Session = Depends(get_db)):
    jobs = db.query(Job).order_by(Job.id).all()
    name = f"elakku-{datetime.now():%Y%m%d}.xlsx"
    return Response(to_xlsx(jobs), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("app.main:app", host=HOST, port=PORT)
