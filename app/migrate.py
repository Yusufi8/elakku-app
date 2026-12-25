"""One-off data fixes that keep history intact:  python -m app.migrate"""
from .config import log
from .db import Job, SessionLocal, init_db
from .packages import supersede_older


def supersede_stale_drafts() -> list[str]:
    """Older drafts still 'Awaiting Review' become 'Superseded' by the newest version of their job."""
    db = SessionLocal()
    changed = []
    for job in db.query(Job).all():
        if job.cv_versions:
            latest = max(job.cv_versions, key=lambda v: v.version)
            changed += [f"job #{job.id} v{v.version}" for v in supersede_older(job.cv_versions, latest)]
    db.commit()
    db.close()
    for c in changed:
        log.info("Marked superseded: %s", c)
    return changed


if __name__ == "__main__":
    init_db()
    print("Superseded:", supersede_stale_drafts() or "nothing to change")
