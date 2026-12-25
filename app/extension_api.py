"""What the browser extension (extension/) talks to: save the job you're looking at, get your details to fill
the application form on the page, and record the application once you have pressed Submit yourself. Nothing here
submits or sends anything to an employer.

Every request must carry the header X-Elakku-Extension. A web page can't add that header to a request to
Elakku without the browser first asking Elakku's permission (CORS), which it never gives, so other sites
can't read your details or add jobs. Online, the gateway also requires the account's extension key.
"""
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from .auth import from_extension as extension_header
from .capture import guess_fields
from .channels import ATS_HOSTS, CHANNELS, PORTALS
from .config import ROOT
from .db import CVVersion, Job, SessionLocal
from .dedup import canonical_url
from .eligibility import decide_for
from .letters import application_answers, cover_letter, quick_copy
from .profile import experience_years, load_profile
from .services import add_job
from .signals import job_flags
from .tracking import AFTER_APPLY, cv_sent, mark_applied

router = APIRouter(prefix="/api")
EXTENSION_DIR = ROOT / "extension"


def extension_zip() -> bytes:
    import io
    import zipfile
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(EXTENSION_DIR.rglob("*")):
            if f.is_file() and "tests" not in f.relative_to(EXTENSION_DIR).parts:  # the jsdom checks stay out
                z.write(f, Path("elakku-extension") / f.relative_to(EXTENSION_DIR))
    return buf.getvalue()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def from_extension(request: Request) -> None:
    if not extension_header(request.headers):
        raise HTTPException(403, "Only the Elakku browser extension can use this.")


@router.get("/ping", dependencies=[Depends(from_extension)])
def ping():
    p = load_profile()
    return {"ok": True, "name": p.get("name", "")}


@router.post("/jobs", dependencies=[Depends(from_extension)])
async def save_job(request: Request, db: Session = Depends(get_db)):
    """The page you're on, as the Save button sends it: url, page_title, h1, selected and text, plus what the
    extension found on a job board's page (title, company, location, description, apply_url). A job Elakku already
    has from an alert email (only a title and company) gets the full details instead."""
    d = await request.json()
    url = (d.get("url") or "")[:1000]
    description = ((d.get("selected") or "").strip() or (d.get("description") or "").strip()
                   or (d.get("text") or "").strip())[:20000]
    if not url or not description:
        raise HTTPException(400, "Open a job page first.")
    apply_url = (d.get("apply_url") or "")[:1000] if (d.get("apply_url") or "").startswith("http") else ""
    existing = _job_for(db, url)
    if existing:
        updated = fill_in(existing, description, apply_url)
        if updated:
            db.commit()
        return _saved(existing, created=False, updated=updated, check_fields=False)
    f = guess_fields(url, d.get("page_title", ""), d.get("h1", ""))
    title, company = (d.get("title") or f["title"] or "").strip(), (d.get("company") or f["company"] or "").strip()
    job, created = add_job(db, Job(title=(title or "Untitled job")[:300], company=(company or "Unknown company")[:300],
                                   location=(d.get("location") or f["location"] or "")[:300], job_url=url,
                                   apply_url=apply_url, description=description,
                                   source=f"Browser extension ({urlsplit(url).netloc.removeprefix('www.')})"))
    if not created and fill_in(job, description, apply_url):
        db.commit()
    return _saved(job, created=created, updated=False, check_fields=not (title and company))


def fill_in(job: Job, description: str, apply_url: str = "") -> bool:
    """Give a saved job the full text and apply link from its page, when it only had an email snippet (or less).
    Re-reads and re-scores it. Returns True when anything changed."""
    from datetime import datetime
    from .services import apply_extraction, rescore
    changed = False
    if len(description) > max(len(job.description or "") + 200, SHORT):
        job.description = description
        changed = True
    if apply_url and not job.apply_url and canonical_url(apply_url) != canonical_url(job.job_url):
        job.apply_url = apply_url
        changed = True
    if changed:
        job.verify_state, job.last_verified = "active", datetime.now()
        job.verify_note = "Details read from the job page in your browser."
        apply_extraction(job)
        rescore(job)
    return changed


SHORT = 300  # characters: an alert email's snippet, not a job description


def _saved(job: Job, created: bool, updated: bool, check_fields: bool) -> dict:
    flags = job_flags(job, load_profile())
    return {"id": job.id, "created": created, "updated": updated, "title": job.title, "company": job.company,
            "score": job.score, "recommendation": job.recommendation, "warnings": [f["text"] for f in flags],
            "path": f"/jobs/{job.id}", "check_fields": check_fields}


def _job_for(db: Session, url: str) -> Job | None:
    """The saved job whose posting or apply link is this page (or the page's site and path start)."""
    want = canonical_url(url)
    if not want:
        return None
    jobs = db.query(Job).filter((Job.job_url != "") | (Job.apply_url != "")).all()
    for j in jobs:
        if want in (canonical_url(j.job_url), canonical_url(j.apply_url)):
            return j
    # Otherwise the saved link this page sits under ("…/odoo-developer" for "…/odoo-developer/apply"): whole path
    # segments only, the longest link wins, and a site-wide link such as /careers never counts.
    host_path = (urlsplit(want).netloc + urlsplit(want).path).rstrip("/")
    best, best_len, tie = None, 0, False
    for j in jobs:
        for link in (j.apply_url, j.job_url):
            c = canonical_url(link)
            segments = [x for x in urlsplit(c).path.lower().split("/") if x]
            if not segments or (len(segments) == 1 and segments[0] in SITE_WIDE):
                continue
            prefix = (urlsplit(c).netloc + urlsplit(c).path).rstrip("/")
            if host_path != prefix and not host_path.startswith(prefix + "/"):
                continue
            if len(prefix) > best_len:
                best, best_len, tie = j, len(prefix), False
            elif len(prefix) == best_len and j is not best:
                tie = True
    return None if tie else best


# A saved link this general is the whole careers site, not one job.
SITE_WIDE = {"careers", "career", "jobs", "job", "openings", "vacancies", "positions", "opportunities", "join-us", "join",
             "work-with-us", "hiring", "apply"}
PLACEHOLDER = re.compile(r"\s*\[(?:ADD|CHECK):[^\]]*\]")


def _no_placeholders(text: str) -> str:
    """Text safe to put in an employer's form: [ADD: …] and [CHECK: …] notes removed ('' if nothing is left)."""
    return PLACEHOLDER.sub("", text or "").strip()


def _split_name(name: str) -> tuple[str, str]:
    parts = name.split()
    return (parts[0], " ".join(parts[1:])) if len(parts) > 1 else (name, "")


def platform_for(url: str) -> dict:
    """The site the form is on: its name, and the apply channel an application there is recorded under."""
    host = urlsplit(url or "").netloc.lower()
    for key, channel in PORTALS.items():
        if key in host and channel in CHANNELS:
            return {"name": CHANNELS[channel]["label"], "channel": channel}
    for key, name in ATS_HOSTS.items():
        if key in host:
            return {"name": name, "channel": "ats"}
    return {"name": "", "channel": "company_website"}


def yes_no(profile: dict, job: Job) -> dict:
    """Yes/No answers for the questions forms ask as buttons or dropdowns. A question is left out (for you to
    answer) whenever the visa decision for this job isn't clear, so the extension never guesses."""
    auth = decide_for(job, profile)
    out = {}
    if auth.sponsorship_required in ("yes", "no"):
        out["needs_sponsorship"] = "Yes" if auth.sponsorship_required == "yes" else "No"
    if auth.scope == "home":
        out["authorized_here"] = "Yes"
    elif auth.sponsorship_required == "yes":
        out["authorized_here"] = "No"
    willing = str(profile.get("locations", {}).get("willing_to_relocate", "")).strip().lower()
    moving_needed = not (auth.remote_from_home or job.work_arrangement == "remote")
    if willing.startswith("yes") and moving_needed and auth.sponsorship_required != "review":
        out["willing_relocate"] = "Yes"
    elif willing.startswith("no") and moving_needed:
        out["willing_relocate"] = "No"
    return out


def lists_for(profile: dict) -> dict:
    """What "select all that apply" questions can be answered from: your skills (not the ones you only know a
    little), the languages you speak, where you'd like to work and the countries you may work in, as the profile
    says them. Nothing is guessed: a list the profile leaves empty is left out."""
    skills = profile.get("skills") or {}
    places = (profile.get("locations") or {}).get("preferred") or []
    out = {"skills": [s for g in ("technical", "functional", "tools") for s in skills.get(g) or [] if str(s).strip()],
           "languages": [x for x in profile.get("languages") or [] if str(x).strip()],
           "locations": [x for x in places if str(x).strip()],
           "countries": (profile.get("application_facts") or {}).get("authorized_to_work_in") or []}
    return {k: v for k, v in out.items() if v}


def dates_for(profile: dict) -> dict:
    """The dates a form may ask about that the profile really knows: each job's start and end month (YYYY-MM) and
    the year your degree was finished (not one still in progress)."""
    jobs = [{"company": e.get("company", ""), "title": e.get("title", ""), "start": e.get("start", ""), "end": e.get("end") or ""}
            for e in profile.get("employment") or [] if e.get("start")]
    years = str(((profile.get("education") or [{}])[0]).get("years", ""))
    done = re.findall(r"\b(?:19|20)\d\d\b", years)
    out = {"jobs": jobs}
    if done and not re.search(r"progress|present|pursuing|current|ongoing|expected", years, re.I):
        out["graduated"] = done[-1]
    return out


# Sites whose terms forbid automating them: the apply queue opens these pages but never fills them by itself.
NO_AUTOFILL = re.compile(r"(^|\.)(linkedin|indeed|glassdoor)\.", re.I)
# The only forms the queue may submit for you (when you turned that on): public one-page application forms of these
# job systems, which need no account. Workday and other sign-in or multi-step systems never.
AUTO_SUBMIT_HOSTS = re.compile(r"(^|\.)(greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com)$", re.I)
AUTO_SUBMIT_DAILY = 10
AUTO_NOTE = "submitted by Elakku's apply queue"


def auto_submitted_today(db: Session) -> int:
    from datetime import date, datetime, time
    from .db import StatusChange
    start = datetime.combine(date.today(), time.min)
    return db.query(StatusChange).filter(StatusChange.changed_at >= start, StatusChange.note.like(f"%{AUTO_NOTE}%")).count()


def auto_submit_for(db: Session, url: str, knockouts: list[dict], how: str) -> str:
    """"" when the queue may submit this job's form for you; else why not (shown in the queue)."""
    from . import settings
    if not settings.load().get("auto_submit"):
        return "Submit for you is off."
    if how != "fill" or not AUTO_SUBMIT_HOSTS.search(urlsplit(url).netloc.split(":")[0]):
        return "Only Greenhouse, Lever, Ashby and Workable forms are submitted for you."
    if any(k["level"] == "stop" for k in knockouts):
        return "Something may stop this application: you submit it."
    if auto_submitted_today(db) >= AUTO_SUBMIT_DAILY:
        return f"Today's {AUTO_SUBMIT_DAILY} submissions for you are done: you submit the rest."
    return ""


def queue_jobs(db: Session) -> list[Job]:
    """Jobs whose CV you approved and that aren't applied to yet, best first: the apply queue."""
    jobs = [j for j in db.query(Job).all() if j.status not in AFTER_APPLY + ["Rejected", "Not Interested"]
            and any(v.status == "Approved" for v in j.cv_versions)]
    return sorted(jobs, key=lambda j: -(j.score or 0))


@router.get("/queue", dependencies=[Depends(from_extension)])
def queue(db: Session = Depends(get_db)):
    """The apply queue for the extension: each approved job and where it is applied to. `how` says whether the
    extension fills the page by itself when it opens (company and ATS forms), or only opens it (LinkedIn, Indeed),
    or whether it's applied to from Elakku (an email). `knockouts`: what may stop the application (app/knockout.py)."""
    from .knockout import check
    from .swipe import apply_target
    profile = load_profile()
    out = []
    for j in queue_jobs(db):
        target = apply_target(j)
        url = target["url"]
        if url.startswith("/"):
            how = "elakku"
        else:
            how = "open" if NO_AUTOFILL.search(urlsplit(url).netloc) else "fill"
        knockouts = check(j, profile)
        why_not = auto_submit_for(db, url, knockouts, how)
        out.append({"id": j.id, "title": j.title_en or j.title, "company": j.company, "score": j.score, "url": url,
                    "how": how, "site": platform_for(url)["name"] if how != "elakku" else "email", "path": f"/jobs/{j.id}",
                    "knockouts": knockouts, "auto_submit": not why_not, "auto_submit_note": why_not})
    return {"jobs": out}


@router.get("/fill", dependencies=[Depends(from_extension)])
def fill(url: str = "", job_id: int = 0, db: Session = Depends(get_db)):
    """Your details for the form on this page, and, when the page is a job you saved (or the queued job `job_id`
    the extension opened this page for), that job's answers, cover letter and approved CV."""
    p = load_profile()
    rows = dict(quick_copy(p))
    first, last = _split_name(p.get("name", ""))
    c = p.get("contact", {})
    edu = (p.get("education") or [{}])[0]
    fields = {
        "full_name": p.get("name", ""), "first_name": first, "last_name": last, "email": c.get("email", ""),
        "phone": c.get("phone", ""), "location": rows.get("Current location", ""),
        "city": (rows.get("Current location", "").split(",") or [""])[0].strip(),
        "linkedin": c.get("linkedin", ""), "github": c.get("github", ""), "portfolio": c.get("portfolio", ""),
        "current_company": rows.get("Current company", ""), "current_title": rows.get("Current job title", ""),
        "experience_years": f"{experience_years(p):g}", "notice_period": rows.get("Notice period", ""),
        "current_ctc": rows.get("Current CTC", ""), "expected_ctc": rows.get("Expected CTC (India)", ""),
        "degree": edu.get("degree", ""), "college": edu.get("institution", ""),
        "work_authorization": rows.get("Work authorization", ""),
    }
    out = {"fields": {k: v for k, v in fields.items() if v}, "answers": {}, "yes_no": {}, "job": None, "cv": None,
           "platform": platform_for(url)["name"], "lists": lists_for(p), "dates": dates_for(p)}
    job = (db.get(Job, job_id) if job_id else None) or _job_for(db, url)
    if job:
        out["job"] = {"id": job.id, "title": job.title, "company": job.company, "path": f"/jobs/{job.id}",
                      "applied": job.status in AFTER_APPLY}
        out["yes_no"] = yes_no(p, job)
        # "Short introduction" boxes: the first two sentences of your own summary (the functional one for functional roles)
        from .resume import functional_role
        summary = (p.get("summary_functional") if functional_role(job.title or "", job.description or "") else "") or p.get("summary") or ""
        intro = " ".join(re.split(r"(?<=[.!?])\s+", summary.strip())[:2])[:400]
        if intro:
            out["fields"]["intro"] = intro
        qa = application_answers(p, job)
        # Answers that still need you ([ADD: …], [CHECK: …]) never go to the employer's form.
        out["answers"] = {q: a for q, a in ((q, _no_placeholders(a)) for q, a in qa["answers"].items()) if a}
        if qa["authorization"]["scope"] != "home":
            out["fields"].pop("expected_ctc", None)  # your pay at home is never the answer for a job abroad
        v = next((v for v in job.cv_versions if v.status == "Approved"), None)
        if v:
            files = json.loads(v.files_json or "{}")
            pkg = json.loads(v.package_json or "{}")
            letter = re.sub(r"\n{3,}", "\n\n", _no_placeholders(pkg.get("cover_letter") or ""))  # minus [ADD: …] lines
            if letter:
                out["fields"]["cover_letter"] = letter
            if files.get("cv_1page_pdf"):
                out["cv"] = {"version": v.id, "name": files["cv_1page_pdf"].rsplit("/", 1)[-1], "pages": 1}
        else:
            out["cv_note"] = "Approve a CV for this job in Elakku to attach it here."
    return out


@router.post("/proof", dependencies=[Depends(from_extension)])
async def proof(request: Request, db: Session = Depends(get_db)):
    """What the employer's page showed after you pressed Submit: {"job_id", "text", "image" (JPEG, base64)}. Kept with
    the job (app/proof.py) when the application is recorded."""
    from .proof import save
    d = await request.json()
    job = db.get(Job, int(d.get("job_id") or 0)) if str(d.get("job_id") or "").isdigit() else None
    if not job or job.status not in AFTER_APPLY:
        return {"saved": False}
    ok = save(db, job, str(d.get("text") or "")[:20000], str(d.get("image") or "")[:4_500_000])
    return {"saved": True, "confirmed": ok}


def _company(db: Session, job_id, url: str) -> str:
    job = db.get(Job, int(job_id)) if str(job_id or "").isdigit() else None
    job = job or _job_for(db, url or "")
    return job.company if job else ""


@router.post("/answers/match", dependencies=[Depends(from_extension)])
async def answers_match(request: Request, db: Session = Depends(get_db)):
    """Your saved answers for the questions still empty on this form: {"questions": [{"q", "options"}], "job_id",
    "url"} -> {"answers": {question: answer}}. Questions never filled (diversity, ID, consent…) get nothing."""
    from .answers import match
    d = await request.json()
    company = _company(db, d.get("job_id"), d.get("url"))
    out = {}
    for item in (d.get("questions") or [])[:200]:
        q = str(item.get("q") or "")[:500]
        a = match(db, q, company, [str(o)[:300] for o in (item.get("options") or [])][:100])
        if a:
            out[q] = a
    return {"answers": out}


@router.post("/answers/learn", dependencies=[Depends(from_extension)])
async def answers_learn(request: Request, db: Session = Depends(get_db)):
    """The answers you gave on a form, sent when you press Next or Submit: {"answers": [{"q", "a"}], "job_id",
    "url"}. Only questions that may be kept are saved (app/answers.py)."""
    from .answers import learn
    d = await request.json()
    company = _company(db, d.get("job_id"), d.get("url"))
    saved = sum(learn(db, str(x.get("q") or "")[:500], str(x.get("a") or ""), company) for x in (d.get("answers") or [])[:200])
    db.commit()
    return {"saved": saved}


@router.get("/cv/{version_id}", dependencies=[Depends(from_extension)])
def cv_file(version_id: int, pages: int = 1, db: Session = Depends(get_db)):
    """An approved CV's PDF, for the extension to attach to the form's file box."""
    from .packages import output_path
    v = db.get(CVVersion, version_id)
    if not v or v.status != "Approved":
        raise HTTPException(404, "No approved CV with that number.")
    rel = json.loads(v.files_json or "{}").get(f"cv_{1 if pages == 1 else 2}page_pdf")
    if not rel:
        raise HTTPException(404, "This CV has no PDF.")
    path = output_path(rel)
    return FileResponse(path, filename=path.name, media_type="application/pdf")


@router.post("/applied", dependencies=[Depends(from_extension)])
async def applied(request: Request, db: Session = Depends(get_db)):
    """You pressed Submit on the form for a saved job: record the application, with the site it went through and the
    approved CV, and plan the follow-up. It is only ever called after your own click; nothing is sent from here."""
    d = await request.json()
    url = (d.get("url") or "")[:1000]
    job = db.get(Job, int(d.get("job_id") or 0)) if str(d.get("job_id") or "").isdigit() else None
    # A page the apply queue opened for this job counts even when the employer's site moved to another address.
    queued = bool(d.get("queued")) and job is not None and job in queue_jobs(db)
    if not job or (not queued and _job_for(db, url) is not job):
        return {"recorded": False, "reason": "This page isn't a job saved in Elakku, so nothing was recorded."}
    if job.status in AFTER_APPLY:
        return {"recorded": False, "already": True, "reason": "Elakku already has this application.", "path": f"/jobs/{job.id}"}
    site = platform_for(url)
    v = next((v for v in job.cv_versions if v.status == "Approved"), None)
    where = site["name"] or urlsplit(url).netloc
    note = (f"{AUTO_NOTE} on {where}, after its checks and your 10 seconds to stop it" if queued and d.get("auto")
            else f"recorded by the browser extension when you pressed Submit on {where}")
    attached = "cv_1page_pdf" if v and json.loads(v.files_json or "{}").get("cv_1page_pdf") else ""  # what fill() offers
    mark_applied(db, job, site["channel"], cv_version=cv_sent(job, attached), note=note)
    return {"recorded": True, "path": f"/jobs/{job.id}", "title": job.title, "company": job.company}


# --- the laptop filling forms for the online Elakku (app/worker.py) ------------------------------------------------

@router.get("/worker/next", dependencies=[Depends(from_extension)])
def worker_next(db: Session = Depends(get_db)):
    """The laptop asks for a form to fill or submit: the task, your details for the form, and the CV to attach."""
    from . import approve
    while True:
        task = approve.take()
        if not task:
            return {"task": None}
        payload = approve.task_payload(db, task)
        if payload:
            return payload


@router.post("/worker/done", dependencies=[Depends(from_extension)])
async def worker_done(request: Request, db: Session = Depends(get_db)):
    """The laptop's result: the filled form's picture and questions (preview), or what happened on Submit."""
    from . import approve
    d = await request.json()
    return approve.task_result(db, int(d.get("task_id") or 0), d)


# --- copying the laptop's jobs here (app/transfer.py) ----------------------------------------------------------

@router.post("/transfer/jobs", dependencies=[Depends(from_extension)])
async def transfer_jobs(request: Request, db: Session = Depends(get_db)):
    """Jobs, CVs and saved answers from your laptop: the new ones are added, the ones already here are left."""
    from . import transfer
    d = await request.json()
    try:
        return transfer.take(db, d.get("jobs") or [], d.get("answers") or [])
    except ValueError as e:  # a CV file or folder outside this account's files
        db.rollback()
        raise HTTPException(400, str(e))


@router.post("/transfer/profile", dependencies=[Depends(from_extension)])
async def transfer_profile(request: Request):
    """Your laptop's profile replaces this one; this one is kept as master_profile.json.bak."""
    from .config import PROFILE_PATH
    from .profile import clean_text, validate_profile
    try:
        profile = clean_text(json.loads((await request.body()).decode("utf-8")))
        validate_profile(profile)
    except (ValueError, UnicodeDecodeError) as e:
        raise HTTPException(400, f"That isn't a profile: {e}")
    if PROFILE_PATH.exists():
        PROFILE_PATH.replace(PROFILE_PATH.with_suffix(".json.bak"))
    PROFILE_PATH.write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")
    return {"ok": True}
