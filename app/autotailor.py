"""AI tailoring with nobody waiting for it: the morning queue (and the swipe deck's "Tailor it now") rewords a CV that
waits for your review toward its job, so the card already shows the tailored CV.

Only changes the checks find nothing wrong with are applied: the headline from the job title, and AI wordings with no
warning from ai.check_change (no new numbers, names, skills, job titles or tense changes). The whole CV must then
pass the same evidence check approval uses (app/evidence.py), or nothing is applied. The CV as it was before is kept,
so "Use it without the AI changes" puts it back in one step. Approved CVs are never touched.
"""
import json
from datetime import datetime

from sqlalchemy.orm import Session

from .config import log
from .db import CVVersion

DONE = "ai_tailored"  # the key in a version's package_json


def summary(v: CVVersion) -> dict | None:
    """What the AI did to this version, for the card and the CV sheet ({} when it was never tailored)."""
    t = json.loads(v.package_json or "{}").get(DONE)
    if not t:
        return None
    return {k: t.get(k) for k in ("status", "at", "model", "changes", "left_out", "message", "undone")}


def tailor_version(db: Session, v: CVVersion, profile: dict | None = None) -> dict:
    """Tailor one waiting CV. Returns {"ok", "changed", "message"}; never raises for an AI problem."""
    from . import tailor
    from .ai import ai_status
    from .evidence import check_cv
    from .packages import save_edits
    from .profile import load_profile
    if v.status != "Awaiting Review" or not v.doc_json:
        return {"ok": False, "changed": 0, "message": "Only a CV that waits for your review is tailored."}
    pkg = json.loads(v.package_json or "{}")
    if pkg.get(DONE, {}).get("status") == "done" and not pkg[DONE].get("undone"):
        return {"ok": True, "changed": len(pkg[DONE].get("changes") or []), "message": "Already tailored."}
    profile = profile or load_profile()
    doc = json.loads(v.doc_json)
    result = tailor.suggest(doc, v.job, profile)
    model = ai_status().get("model", "")
    take, applied, left_out = {}, [], []
    if result.get("headline"):
        h = result["headline"]
        take[h["id"]] = h["new"]
        applied.append({"id": h["id"], "label": "Headline", "old": h["old"], "new": h["new"], "why": "the job's own title"})
    for c in result.get("changes", []):
        if c["warnings"]:
            left_out.append({"label": c["label"], "why": "; ".join(c["warnings"])[:200]})
        else:
            take[c["id"]] = c["new"]
            applied.append({k: c[k] for k in ("id", "label", "old", "new", "why")})
    record = {"at": datetime.now().isoformat(timespec="minutes"), "model": model, "left_out": left_out,
              "message": result.get("message", "")}
    if not take:
        pkg[DONE] = {**record, "status": "nothing" if result.get("ok") else "failed", "changes": []}
        v.package_json = json.dumps(pkg, ensure_ascii=False)
        db.commit()
        return {"ok": bool(result.get("ok")), "changed": 0, "message": result.get("message") or "No change was safe to make."}
    new_doc = tailor.set_fields(doc, take)
    if check_cv(new_doc, profile)["problems"] > check_cv(doc, profile)["problems"]:
        pkg[DONE] = {**record, "status": "nothing", "changes": [],
                     "message": "The AI's wording didn't pass the profile check, so the CV was left as it was."}
        v.package_json = json.dumps(pkg, ensure_ascii=False)
        db.commit()
        return {"ok": True, "changed": 0, "message": pkg[DONE]["message"]}
    pkg[DONE] = {**record, "status": "done", "changes": applied, "before_doc": doc}
    v.package_json = json.dumps(pkg, ensure_ascii=False)
    save_edits(db, v, new_doc)  # same version: it still waits for your review
    log.info("AI tailored CV v%s for job #%s: %s change(s), %s left out", v.version, v.job_id, len(applied), len(left_out))
    return {"ok": True, "changed": len(applied), "message": f"{len(applied)} line(s) tailored to the job."}


def undo(db: Session, v: CVVersion) -> bool:
    """Put back the CV as it was before the AI tailored it (only while it still waits for your review)."""
    from .packages import save_edits
    pkg = json.loads(v.package_json or "{}")
    t = pkg.get(DONE) or {}
    if v.status != "Awaiting Review" or t.get("status") != "done" or t.get("undone") or not t.get("before_doc"):
        return False
    t["undone"] = True
    v.package_json = json.dumps(pkg, ensure_ascii=False)
    save_edits(db, v, t["before_doc"])
    return True


def tailor_waiting(db: Session, versions: list[CVVersion], minutes: int = 45) -> list[dict]:
    """The morning run: tailor each waiting CV in turn, best job first, within a time budget (a local AI is slow).
    One that fails is logged and skipped."""
    started, done = datetime.now(), []
    for v in versions:
        if (datetime.now() - started).total_seconds() > minutes * 60:
            log.info("Morning tailoring: time budget used, %s CV(s) left for tomorrow", len(versions) - len(done))
            break
        try:
            done.append({"job": v.job_id, **tailor_version(db, v)})
        except Exception:
            db.rollback()
            log.exception("Morning tailoring: couldn't tailor CV #%s", v.id)
    return done
