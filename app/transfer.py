"""Copy this laptop's jobs, CVs and saved answers to the online Elakku, so the online one is your only list: open it
from the phone or any laptop with your sign-in. It merges: a job the online Elakku already has (the same
dedup_key) is left as it is, except that it gets the laptop's CVs when it has none of its own yet (and moves on to the
laptop's step, e.g. "To approve", when it was still at New or Saved). Nothing online is deleted or replaced, and
running it again copies only what's new. Optionally the laptop's profile replaces the online one (the online one is
kept as master_profile.json.bak).

Laptop: Connections → Online Elakku → Copy my jobs online (uses the extension key you connected there).
Online: POST /api/transfer/jobs and /api/transfer/profile (app/extension_api.py) take what it sends.
"""
import base64
import json
from datetime import date, datetime

from sqlalchemy import Date, DateTime

from .db import STATUSES, Answer, CVVersion, Feedback, Job, StatusChange

SKIP = {"id", "job_id"}
FOLDER = "from-laptop"  # CV files go under output/jobs/from-laptop/…, so they never land in an online job's folder
BEFORE_CV = ("Discovered", "Verified", "Shortlisted", "CV Generated")  # an online job here may move on to the laptop's step


def _row(obj) -> dict:
    out = {}
    for c in obj.__table__.columns:
        if c.name in SKIP:
            continue
        v = getattr(obj, c.name)
        out[c.name] = v.isoformat() if isinstance(v, (date, datetime)) else v
    return out


def _fields(model, data: dict) -> dict:
    out = {}
    for c in model.__table__.columns:
        if c.name in SKIP or c.name not in data:
            continue
        v = data[c.name]
        if v is not None and isinstance(c.type, DateTime):
            v = datetime.fromisoformat(v)
        elif v is not None and isinstance(c.type, Date):
            v = date.fromisoformat(v[:10])
        out[c.name] = v
    return out


# --- the laptop: what it sends ------------------------------------------------------------------------------------

def pack(db, job: Job) -> dict:
    """One job with its history, notes and CVs (their files inside, as base64)."""
    from .packages import output_path
    cvs = []
    for v in job.cv_versions:
        files = {}
        for key, rel in json.loads(v.files_json or "{}").items():
            try:
                p = output_path(rel)
            except ValueError:
                continue
            if p.is_file() and p.stat().st_size < 3_000_000:
                files[key] = {"path": rel, "data": base64.b64encode(p.read_bytes()).decode()}
        cvs.append({**_row(v), "files": files})
    return {**_row(job), "cvs": cvs,
            "history": [_row(s) for s in db.query(StatusChange).filter(StatusChange.job_id == job.id)],
            "feedback": [_row(f) for f in db.query(Feedback).filter(Feedback.job_id == job.id)]}


def push(db, url: str, key: str, profile: bool = False, batch: int = 8) -> dict:
    """Send every job (in small batches), the saved answers and, if asked, the profile. Returns the counts."""
    import httpx
    from .config import PROFILE_PATH
    h = {"Authorization": f"Bearer {key}", "X-Elakku-Extension": "1"}
    jobs = db.query(Job).order_by(Job.id).all()
    total = {"added": 0, "already": 0, "cvs": 0, "filled": 0, "answers": 0, "profile": False}
    for i in range(0, len(jobs), batch):
        r = httpx.post(url + "/api/transfer/jobs", headers=h, timeout=180,
                       json={"jobs": [pack(db, j) for j in jobs[i:i + batch]]})
        r.raise_for_status()
        for k in ("added", "already", "cvs", "filled"):
            total[k] += r.json().get(k, 0)
    r = httpx.post(url + "/api/transfer/jobs", headers=h, timeout=120,
                   json={"jobs": [], "answers": [_row(a) for a in db.query(Answer)]})
    r.raise_for_status()
    total["answers"] = r.json().get("answers", 0)
    if profile and PROFILE_PATH.exists():
        r = httpx.post(url + "/api/transfer/profile", headers=h, timeout=120, content=PROFILE_PATH.read_bytes())
        r.raise_for_status()
        total["profile"] = True
    return total


# --- the online Elakku: what it takes -----------------------------------------------------------------------------

def _add_cvs(db, job: Job, cvs: list[dict]) -> int:
    """The laptop's CVs for this job, their files under output/jobs/from-laptop/…"""
    from .packages import output_path
    for cv in cvs:
        moved = {}
        for k, f in (cv.get("files") or {}).items():
            rel = f"jobs/{FOLDER}/" + f["path"].removeprefix("jobs/")
            target = output_path(rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(base64.b64decode(f["data"]))
            moved[k] = rel
        fields = _fields(CVVersion, cv)
        fields["files_json"] = json.dumps(moved)
        if fields.get("folder"):
            fields["folder"] = f"jobs/{FOLDER}/" + fields["folder"].removeprefix("jobs/")
            output_path(fields["folder"])  # refuses a folder outside this account's files
        db.add(CVVersion(job_id=job.id, **fields))
    return len(cvs)


def _fill(db, job: Job, data: dict) -> int:
    """A job the online Elakku already has: the laptop's CVs only if it has none, never replacing its own."""
    cvs = data.get("cvs") or []
    if not cvs or db.query(CVVersion).filter(CVVersion.job_id == job.id).first():
        return 0
    n = _add_cvs(db, job, cvs)
    step = data.get("status")
    if job.status in BEFORE_CV and step in STATUSES and STATUSES.index(step) > STATUSES.index(job.status):
        db.add(StatusChange(job_id=job.id, from_status=job.status, to_status=step, note="CV copied from your laptop"))
        job.status = step
    return n


def take(db, jobs: list[dict], answers: list[dict] | None = None) -> dict:
    """Add the jobs it doesn't have yet (with their CVs and history), CVs for the ones it has without any, and the
    saved answers it doesn't have."""
    counts = {"added": 0, "already": 0, "cvs": 0, "filled": 0, "answers": 0}
    for data in jobs:
        key = data.get("dedup_key") or ""
        have = db.query(Job).filter(Job.dedup_key == key).first() if key else None
        if have:
            counts["already"] += 1
            counts["filled"] += _fill(db, have, data)
            continue
        job = Job(**_fields(Job, data))
        db.add(job)
        db.flush()
        for s in data.get("history") or []:
            db.add(StatusChange(job_id=job.id, **_fields(StatusChange, s)))
        for f in data.get("feedback") or []:
            db.add(Feedback(job_id=job.id, **_fields(Feedback, f)))
        counts["cvs"] += _add_cvs(db, job, data.get("cvs") or [])
        counts["added"] += 1
    for a in answers or []:
        if a.get("key") and not db.query(Answer).filter(Answer.key == a["key"], Answer.company == (a.get("company") or "")).first():
            db.add(Answer(**_fields(Answer, a)))
            counts["answers"] += 1
    db.commit()
    return counts
