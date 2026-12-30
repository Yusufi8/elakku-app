"""Job discovery: run the sources, keep relevant fresh jobs, score them, store the best.

Run from the dashboard ("Search now"), daily on schedule (python -m app.discover --if-due), or
by pasting a job-alert email.
"""
import json
import re
import threading
from datetime import date, datetime, timedelta

from .config import DATA_DIR, log
from .db import DiscoveryRun, Job, SessionLocal
from .dedup import canonical_url, dedup_key, find_duplicate
from .extract import parse_experience
from .profile import experience_years, load_profile
from .services import add_job, apply_extraction, note_repost, rescore, verify_link
from .sources import RawJob, alerts, ats, cutshort, jooble, odoo_partners, remote_boards, shine
from .sources.fetch import Blocked, pages, pages_reset


class SourceDown(Exception):
    """Every page a source asked for failed (decision 123): reported as a failed source, not as "0 listings"."""

CONFIG_PATH = DATA_DIR / "sources.json"
DEFAULT_CONFIG = {
    "max_new_per_run": 20,
    "schedule_from_hour": 8,
    "prefer_days": 7,
    "max_age_days": 30,
    "max_years_asked": 2,
    "title_include": ["odoo", "openerp", r"\berp\b", "techno[- ]?functional"],
    "title_exclude": ["senior", r"\bsr\.?\b", r"\blead\b", "manager", r"\bhead\b", "architect", "director", "principal",
                      "sales", "business development", r"\bbde\b", "marketing", "pre-?sales", "account manager",
                      "recruit", r"\bhr\b", r"\bintern(ship)?\b", "trainee", "accountant", "customer support executive",
                      "telecaller", "graphic", "designer", "coordinator", "app store",
                      # the same in German, French and Dutch postings (they are translated only after this filter)
                      "leiter", r"\bleader\b", "chef de projet", "responsable", "directeur", "teamlead",
                      "vertrieb", "verkauf", r"\bcommercial\b", "vendeur", "buchhalter", "steuerfach", "comptable",
                      "praktik", r"\bstagiaire\b", r"\bstage\b", "werkstudent", "alternan", "ausbildung"],
    # Other ERP platforms: excluded only when the title doesn't also say Odoo.
    "title_exclude_unless_odoo": ["zoho", r"\bsap\b", "netsuite", "dynamics", "oracle", r"\bhcm\b", r"\botm\b",
                                  "peoplesoft", "workday", "salesforce", r"\bd365\b", r"\bebs\b", "fusion", "jd edwards",
                                  r"\binfor\b", "epicor", "acumatica", "erpnext", "frappe"],
    "sources": {
        "odoo_partners": {"enabled": True},
        "shine": {"enabled": True, "queries": ["odoo-jobs", "odoo-developer-jobs", "odoo-consultant-jobs",
                                                "odoo-functional-consultant-jobs", "odoo-techno-functional-consultant-jobs",
                                                "erp-developer-jobs"]},
        "cutshort": {"enabled": True, "queries": ["odoo-openerp-jobs"]},
        # Remotive's robots.txt disallows its API (/api/*), so it stays off.
        "remotive": {"enabled": False, "search": ["odoo", "erp"]},
        "wwr": {"enabled": True, "feeds": ["https://weworkremotely.com/remote-jobs.rss"]},
        "himalayas": {"enabled": True, "search": ["odoo", "erp"], "countries": ["IN"]},
        "jobicy": {"enabled": True, "geos": ["apac", "emea"], "tags": ["odoo", "erp"]},
        "arbeitnow": {"enabled": True, "pages": 3, "visa_sponsorship_only": True},
        "ats_watchlist": {"enabled": True, "companies": []},
        # Needs a free key (Find jobs → Jooble); without one it reads nothing.
        "jooble": {"enabled": True, "search": ["odoo"], "locations": ["India"], "pages": 2},
    },
}

SOURCES = {
    "odoo_partners": odoo_partners.fetch,
    "shine": shine.fetch,
    "cutshort": cutshort.fetch,
    "remotive": remote_boards.fetch_remotive,
    "wwr": remote_boards.fetch_wwr,
    "himalayas": remote_boards.fetch_himalayas,
    "jobicy": remote_boards.fetch_jobicy,
    "arbeitnow": remote_boards.fetch_arbeitnow,
    "ats_watchlist": ats.fetch,
    "jooble": jooble.fetch,
}
_running = threading.Lock()


# Settings worked out from the profile while "auto" is on: what to search for and which titles to keep.
DERIVED = {"title_include", "title_exclude", "title_exclude_unless_odoo", "max_years_asked"}
DERIVED_SOURCE_KEYS = {"queries", "search", "tags"}
GENERIC_HEADS = {"executive", "specialist", "manager", "associate", "officer", "assistant", "consultant", "analyst",
                 "engineer", "developer", "coordinator", "lead", "intern", "trainee"}


def config_for(profile: dict) -> dict:
    """Search settings for this person. Odoo / ERP profiles get the original Odoo search; everyone else searches
    for their own target roles."""
    from .fields import field_ids, is_odoo
    from .profile import experience_years
    if is_odoo(profile):
        return DEFAULT_CONFIG
    roles = [r.strip() for r in (profile.get("preferences") or {}).get("target_roles") or [] if r.strip()]
    if not roles and profile.get("current_designation"):
        roles = [profile["current_designation"]]
    words = lambda r: [w for w in re.findall(r"[a-z0-9+#.]+", r.lower()) if w not in {"senior", "sr", "junior", "jr", "lead"}]
    include = []
    for r in roles:
        w = words(r)
        if not w:
            continue
        include.append(r"\b" + r"[\s\-/]*".join(re.escape(x) for x in w) + r"\b")
        key = w[-2:] if w[-1] in GENERIC_HEADS and len(w) > 1 else w[-1:]  # "nurse"; "marketing executive"
        include.append(r"\b" + r"[\s\-/]*".join(re.escape(x) for x in key) + r"\b")
    years = experience_years(profile)
    exclude = [r"\bintern(ship)?\b", "trainee"] if profile.get("employment") else []
    if years < 4:
        exclude += ["senior", r"\bsr\.?\b", r"\blead\b", r"\bhead\b", "director", "principal", r"\bvp\b", "chief"]
    terms = list(dict.fromkeys(" ".join(words(r)) for r in roles))[:3]
    tech = bool({"software", "data"} & set(field_ids(profile)))
    src = DEFAULT_CONFIG["sources"]
    return {**DEFAULT_CONFIG, "title_include": list(dict.fromkeys(include)) or [r"."], "title_exclude": exclude,
            "title_exclude_unless_odoo": [], "max_years_asked": max(2, int(years) + 2),
            "sources": {**src,
                        "odoo_partners": {"enabled": False},
                        "shine": {**src["shine"], "queries": [re.sub(r"[^a-z0-9]+", "-", t).strip("-") + "-jobs" for t in terms]},
                        "cutshort": {**src["cutshort"], "enabled": False},
                        "remotive": {**src["remotive"], "search": terms},
                        "himalayas": {**src["himalayas"], "search": terms},
                        "jobicy": {**src["jobicy"], "enabled": tech, "tags": [t.split()[-1] for t in terms]},
                        "jooble": {**src["jooble"], "search": terms}}}


def load_config() -> dict:
    """Saved settings over the defaults. A new install starts with "auto": search terms and title filters then
    follow the profile's target roles. Files saved before that existed keep exactly what they say."""
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(json.dumps({"auto": True}, indent=2))
    cfg = json.loads(CONFIG_PATH.read_text())
    if not cfg.get("auto"):
        return {**DEFAULT_CONFIG, **cfg, "sources": {**DEFAULT_CONFIG["sources"], **cfg.get("sources", {})}}
    from .profile import load_profile
    base = config_for(load_profile())
    sources = {name: {**base["sources"].get(name, {}), **{k: v for k, v in s.items() if k not in DERIVED_SOURCE_KEYS}}
               for name, s in {**base["sources"], **cfg.get("sources", {})}.items()}
    for name, s in base["sources"].items():
        if s.get("enabled") is False and name in ("odoo_partners", "cutshort") and base is not DEFAULT_CONFIG:
            sources[name]["enabled"] = False  # don't search sources that can't have this person's jobs
    return {**base, **{k: v for k, v in cfg.items() if k not in DERIVED and k != "sources"}, "sources": sources, "auto": True}


def save_config(cfg: dict) -> None:
    if not isinstance(cfg.get("sources"), dict):
        raise ValueError("'sources' must be an object")
    for key in ("title_include", "title_exclude", "title_exclude_unless_odoo"):
        for pattern in cfg.get(key, []):
            re.compile(pattern)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2))


ODOO_ITSELF = re.compile(r"^odoo(\s+s\.?\s?a\.?|\s+india.*)?$", re.I)  # Odoo's own titles leave out "Odoo"
SALES_ROLE = re.compile(r"business develop|account (manager|executive)|\bsales\b|pre-?sales", re.I)  # "developer" there means sales
ODOO_ROLE = re.compile(r"\b(consultant|developer|engineer|analyst|implement\w*|technical|functional|support)\b", re.I)


def title_relevant(title: str, cfg: dict, company: str = "", odoo_shop: bool = False) -> tuple[bool, str]:
    """`odoo_shop`: the employer is an Odoo partner (found through Odoo's partner directory), so its "Functional
    Consultant" or "Python Developer" is Odoo work even when the title doesn't say Odoo."""
    t = title.lower()
    if (odoo_shop or ODOO_ITSELF.match((company or "").strip())) and ODOO_ROLE.search(t) and not SALES_ROLE.search(t):
        t = "odoo " + t  # an "Implementation Consultant" at Odoo is Odoo work (an "Event Organizer" isn't)
    if not any(re.search(p, t) for p in cfg["title_include"]):
        return False, "title not one of your roles"
    hit = next((p for p in cfg["title_exclude"] if re.search(p, t)), None)
    if not hit and not re.search(r"odoo|openerp", t):
        hit = next((p for p in cfg.get("title_exclude_unless_odoo", []) if re.search(p, t)), None)
    return (False, f"title excluded ({hit})") if hit else (True, "")


def to_job(raw: RawJob) -> Job:
    notes = []
    if raw.extra.get("aggregator"):
        notes.append(f"Found on {raw.source} (job board): confirm the opening on the employer's site before applying.")
    if raw.extra.get("posted_text"):
        notes.append(f"Posted: {raw.extra['posted_text']} (as shown on {raw.source}).")
    if raw.extra.get("needs_description"):
        notes.append("From a job-alert email: paste the full job description to get an accurate score.")
    if raw.extra.get("hiring_for_client"):
        notes.append("Posted by a recruiter for a client company.")
    job = Job(title=raw.title[:300], company=(raw.company or "Unknown company")[:300], location=raw.location,
              work_arrangement=raw.work_arrangement or "unknown", posted_date=raw.posted_date, job_url=raw.url,
              apply_url=raw.apply_url, description=raw.description, source=raw.source,
              salary_text=raw.salary_text, notes="\n".join(notes), status="Discovered")
    # The board's own experience label ("4 to 8 Yrs") is more reliable than reading the description.
    text, years = parse_experience(raw.extra.get("experience") or "")
    if years is not None:
        job.experience_text, job.experience_min_years = raw.extra["experience"], years
    return job


def _ingest(db, raws: list[RawJob], cfg: dict, stats: dict, details: dict, verify: bool) -> int:
    """Filter, dedupe, score and store. Returns the number of jobs added."""
    existing = db.query(Job).all()
    profile = load_profile()
    today = date.today()
    keep, seen = [], set()
    for raw in raws:
        s = stats.setdefault(raw.source, {"fetched": 0, "relevant": 0, "duplicates": 0, "too_old": 0, "too_senior": 0,
                                          "added": 0, "skipped": {}})
        s["fetched"] += 1
        try:
            item = _consider(db, raw, cfg, s, details, existing, today, seen, profile)
        except Exception as e:  # one malformed listing must not lose the whole run
            log.warning("Skipped a listing from %s: %s: %s", raw.source, type(e).__name__, e)
            s["errors"] = s.get("errors", 0) + 1
            continue
        if item:
            keep.append(item)

    keep.sort(key=lambda x: x[0], reverse=True)
    added = 0
    for _, job in keep[:cfg["max_new_per_run"]]:
        job, created = add_job(db, job)
        if not created:
            continue
        added += 1
        stats[job.source]["added"] += 1
        if verify:
            try:
                verify_link(db, job)
            except Exception as e:  # verification is best effort
                log.warning("Verify failed for job #%s: %s", job.id, e)
        existing.append(job)
    for st in stats.values():
        if "relevant" in st:  # a source that failed has only {"error": ...}
            st["below_cut"] = max(0, st["relevant"] - st["added"])
    return added


def _consider(db, raw: RawJob, cfg: dict, s: dict, details: dict, existing: list, today: date, seen: set, profile: dict):
    """One listing: filter, dedupe, score. Returns (rank, job) to keep, or None."""
    raw.title = raw.title or ""

    def skipped(why: str) -> None:
        s["skipped"][why.split(" (")[0]] = s["skipped"].get(why.split(" (")[0], 0) + 1

    odoo_shop = raw.source == "Odoo partner sites"
    ok, why = title_relevant(raw.title, cfg, raw.company, odoo_shop)
    if not ok:
        return skipped(why)
    listed_now = raw.extra.get("listed_now")  # on the employer's careers page today: open, however old its date
    if raw.posted_date and not listed_now and raw.posted_date < today - timedelta(days=cfg["max_age_days"]):
        s["too_old"] += 1
        return None
    key = canonical_url(raw.url) or dedup_key(raw.company, raw.title, raw.location)
    if key in seen:
        s["duplicates"] += 1
        return None
    seen.add(key)
    detail = details.get(raw.source)
    if detail and not raw.description:
        try:
            detail(raw)
        except (Blocked, Exception) as e:  # one bad page must not stop the run
            log.warning("Detail fetch failed for %s: %s", raw.url, e)
        ok, why = title_relevant(raw.title or "", cfg, raw.company, odoo_shop)  # real title may differ from the URL slug
        if not ok:
            return skipped(why)
        if raw.posted_date and not listed_now and raw.posted_date < today - timedelta(days=cfg["max_age_days"]):
            s["too_old"] += 1
            return None
    job = to_job(raw)
    dup = find_duplicate(job, existing)
    if dup:
        s["duplicates"] += 1
        if note_repost(dup, job):
            db.commit()
        return None
    apply_extraction(job)
    if job.experience_min_years is not None and job.experience_min_years > cfg["max_years_asked"]:
        s["too_senior"] += 1
        return None
    rescore(job, profile)
    s["relevant"] += 1
    fresh = job.posted_date and job.posted_date >= today - timedelta(days=cfg["prefer_days"])
    return (job.score or 0) + (5 if fresh else 0), job


DETAILS = {odoo_partners.NAME: odoo_partners.fetch_detail, shine.NAME: shine.fetch_detail}


QUICK_SKIP = ("odoo_partners",)  # minutes of page reads: once a day is enough for it


def run_discovery(trigger: str = "manual", only: list[str] | None = None) -> int | None:
    """Run every enabled source (or just those in `only`). Returns the run id, or None if a run is already in
    progress."""
    if is_running() or not _running.acquire(blocking=False):
        return None
    db = SessionLocal()
    run = DiscoveryRun(trigger=trigger)
    db.add(run)
    db.commit()
    stats, lines = {}, []
    try:
        cfg = load_config()
        raws = []
        for key, fetch in SOURCES.items():
            src_cfg = cfg["sources"].get(key, {})
            if not src_cfg.get("enabled") or (only is not None and key not in only):
                continue
            started = datetime.now()
            pages_reset()
            try:
                found = fetch(src_cfg)
                p = pages()
                if not found and p["failed"] and not p["ok"]:
                    raise SourceDown(f"all {p['failed']} page(s) failed, the last with {p['last']}")
                raws += found
                some = f" ({p['failed']} of {p['ok'] + p['failed']} pages failed)" if p["failed"] else ""
                lines.append(f"{key}: {len(found)} listings in {(datetime.now() - started).seconds}s{some}")
            except Exception as e:  # a broken source is reported, the others still run
                if isinstance(e, SourceDown):
                    log.warning("Source %s failed: %s", key, e)
                else:
                    log.exception("Source %s failed", key)
                lines.append(f"{key}: FAILED ({type(e).__name__}: {e})")
                stats[key] = {"error": f"{type(e).__name__}: {e}"}
        run.added = _ingest(db, raws, cfg, stats, DETAILS, verify=True)
        run.status = "done"
    except Exception as e:
        log.exception("Discovery run failed")
        run.status = "failed"
        lines.append(f"Run failed: {type(e).__name__}: {e}")
    finally:
        run.finished_at = datetime.now()
        run.stats_json = json.dumps(stats, default=str)
        run.log = "\n".join(lines)
        db.commit()
        run_id, added = run.id, run.added
        db.close()
        _running.release()
    log.info("Discovery run #%s finished: %s new job(s)", run_id, added)
    return run_id


def recheck_found_jobs(refetch_locations: bool = True) -> dict:
    """Apply the current filters to jobs a search added that you haven't acted on yet
    (status Discovered/Verified, no CV package). Jobs that no longer pass are removed;
    the rest are re-scored. Jobs you added yourself are never touched."""
    cfg = load_config()
    db = SessionLocal()
    removed, updated = [], 0
    try:
        profile = load_profile()
        for job in db.query(Job).filter(Job.status.in_(["Discovered", "Verified"]), Job.source != "manual").all():
            if job.cv_versions or job.source.startswith(("Captured", "Link:")):
                continue
            ok, why = title_relevant(job.title, cfg, job.company)
            too_many_years = job.experience_min_years is not None and job.experience_min_years > cfg["max_years_asked"]
            if not ok or too_many_years:
                removed.append(f"{job.title} @ {job.company} ({why or 'asks %g+ years' % job.experience_min_years})")
                db.delete(job)
                continue
            if refetch_locations and not job.location and job.source == odoo_partners.NAME:
                try:
                    r = odoo_partners.get(job.job_url)
                    if r:
                        from .sources import html_to_text
                        job.location = odoo_partners.find_location(r.text, html_to_text(r.text), job.job_url)
                except Blocked:
                    pass
            rescore(job, profile)
            updated += 1
        db.commit()
    finally:
        db.close()
    for r in removed:
        log.info("Removed by current filters: %s", r)
    return {"removed": removed, "rescored": updated}


def ingest_raws(raws: list[RawJob]) -> int:
    """Add jobs found outside a search run (e.g. Gmail job alerts) with the same filters,
    duplicate check and scoring. Returns how many were added."""
    db = SessionLocal()
    try:
        cfg = {**load_config(), "max_new_per_run": max(len(raws), 1)}
        return _ingest(db, raws, cfg, {}, {}, verify=False)
    finally:
        db.close()


def import_alert(text: str) -> tuple[int, int]:
    """Add jobs from a pasted alert email. Returns (found, added)."""
    raws = alerts.parse_alert(text)
    db = SessionLocal()
    run = DiscoveryRun(trigger="alert")
    db.add(run)
    db.commit()
    stats = {}
    cfg = load_config()
    cfg = {**cfg, "max_new_per_run": max(len(raws), 1)}
    try:
        run.added = _ingest(db, raws, cfg, stats, {}, verify=False)
        run.status = "done"
        run.log = f"Alert email: {len(raws)} job link(s) found"
    finally:
        run.finished_at = datetime.now()
        run.stats_json = json.dumps(stats, default=str)
        db.commit()
        added = run.added
        db.close()
    return len(raws), added


SOURCE_NAMES = {"odoo_partners": "Odoo partner sites", "shine": "Shine", "cutshort": "Cutshort", "remotive": "Remotive",
                "wwr": "We Work Remotely", "himalayas": "Himalayas", "jobicy": "Jobicy", "arbeitnow": "Arbeitnow",
                "ats_watchlist": "the company job boards you watch", "jooble": "Jooble"}
_RAN = re.compile(r"^(?P<key>\w+): (?:(?P<n>\d+) listings\b.*|FAILED \((?P<err>.*)\))$")


def plain_failure(err: str) -> str:
    """A source's error in a few words, for the Today page and the morning message."""
    kind = err.split(":", 1)[0].strip()
    if kind in ("FileNotFoundError", "PermissionError", "IsADirectoryError"):
        return "a folder or file was missing"
    if "Timeout" in kind:
        return "the site didn't answer in time"
    if kind == "Blocked":
        return "the site refused automatic visits"
    if kind == "SourceDown":  # every page failed: "all 6 page(s) failed, the last with HTTP 403 for https://..."
        code = re.search(r"\bHTTP (\d{3})\b", err)
        if code and code[1] in ("401", "403", "429"):
            return "the site refused automatic visits"
        if code:
            return f"the site answered {code[1]}"
        return "the site didn't answer in time" if "Timeout" in err or "timed out" in err else "couldn't reach the site"
    if kind in ("ConnectError", "ConnectionError", "RemoteProtocolError"):
        return "couldn't reach the site"
    m = re.search(r"\b(4\d\d|5\d\d)\b", err) if kind == "HTTPStatusError" else None
    return f"the site answered {m.group(1)}" if m else kind or "an error"


def source_trouble(db, runs: int = 2, look_back: int = 12) -> list[dict]:
    """Sources that failed in each of their last `runs` searches: [{"key", "name", "why", "error"}]. Each source counts
    its own searches (a quick look skips the partner sites), read from each run's log, where every source has a line."""
    seen: dict[str, list] = {}
    for run in (db.query(DiscoveryRun).filter(DiscoveryRun.status == "done")
                .order_by(DiscoveryRun.started_at.desc()).limit(look_back)):
        for line in (run.log or "").splitlines():
            m = _RAN.match(line.strip())
            if m:
                seen.setdefault(m["key"], []).append(m["err"])  # None when it worked
    return [{"key": k, "name": SOURCE_NAMES.get(k, k.replace("_", " ")), "why": plain_failure(errs[0]), "error": errs[0]}
            for k, errs in seen.items() if len(errs) >= runs and all(errs[:runs])]


def trouble_note(db) -> str:
    """The morning message's first line when a source keeps failing ("" when none does)."""
    return "".join(f"⚠️ {t['name']} failed in its last 2 searches ({t['why']}); the other sources searched as usual.\n"
                   for t in source_trouble(db))


def is_running() -> bool:
    """True while a search runs in this process or in another one (e.g. the cron job).
    A 'running' row older than an hour is treated as a crashed run."""
    if _running.locked():
        return True
    db = SessionLocal()
    try:
        recent = datetime.now() - timedelta(hours=1)
        return db.query(DiscoveryRun).filter(DiscoveryRun.status == "running",
                                             DiscoveryRun.started_at >= recent).first() is not None
    finally:
        db.close()


def start_background(trigger: str = "manual") -> bool:
    if is_running():
        return False
    threading.Thread(target=run_discovery, args=(trigger,), daemon=True).start()
    return True
