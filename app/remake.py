"""Waiting CVs your profile no longer backs, and making them again from it (Sprint 15).

Approving a CV first checks that every line on it is backed by your profile (app/evidence.py). When the profile
changes a lot (job lines rewritten, projects added, a new summary), CVs made earlier stop passing that check, and
nearly every waiting CV can be refused at Approve. Those are found here, and remade: a new version from the current profile (the old one is kept, marked
replaced), then tailored to its job by the AI as the morning queue does. Nothing is approved or sent.

    python -m app.remake            remake the waiting CVs your profile no longer backs
    python -m app.remake --check    only say how many there are
    python -m app.remake --tailor   only let the AI tailor the waiting CVs that aren't tailored yet

Today shows a notice with a button and Telegram has /remake. The check takes a few seconds for a few dozen CVs, so
pages use the answer worked out in the background once per profile and set of waiting CVs (`known`)."""
import hashlib
import json
import sys
import threading

from .config import log
from .db import SessionLocal
from .profile import load_profile

CV_FIELDS = ("name", "current_designation", "contact", "locations", "employment", "education", "certifications",
             "projects", "skills", "languages", "summary", "summary_functional", "cv_style")
_MEMO: dict = {"key": None, "ids": [], "working": False}
_RUN = {"running": False, "result": None}
_LOCK = threading.Lock()


def fingerprint(profile: dict) -> str:
    """What the CVs are made from, in 16 characters: changes when any of it changes."""
    part = {k: profile.get(k) for k in CV_FIELDS}
    return hashlib.sha256(json.dumps(part, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:16]


def _waiting_cvs(db) -> list:
    from .morning import waiting
    return [j.cv_versions[0] for j in waiting(db)]


def unbacked(db, profile: dict | None = None) -> list:
    """The waiting CVs (newest version of each job) that approving would refuse: lines the profile doesn't back."""
    from .evidence import check_cv
    profile = profile or load_profile()
    out = []
    for v in _waiting_cvs(db):
        try:
            if v.doc_json and check_cv(json.loads(v.doc_json), profile)["problems"]:
                out.append(v)
        except (ValueError, TypeError, KeyError) as e:  # an unreadable CV: leave it to its own page
            log.warning("CV %s couldn't be checked: %s", v.id, e)
    return out


def _key(db, profile: dict) -> tuple:
    return fingerprint(profile), tuple(sorted(v.id for v in _waiting_cvs(db)))


def known(db) -> int | None:
    """How many waiting CVs the profile no longer backs, for pages: None while it's being worked out (the first
    time after the profile or the waiting CVs change; a background check starts then)."""
    profile = load_profile()
    key = _key(db, profile)
    if _MEMO["key"] == key:
        return len(_MEMO["ids"])
    with _LOCK:
        if not _MEMO["working"]:
            _MEMO["working"] = True
            threading.Thread(target=_work_out, args=(key, profile), daemon=True, name="elakku-unbacked").start()
    return None


def _work_out(key: tuple, profile: dict) -> None:
    db = SessionLocal()
    try:
        ids = [v.id for v in unbacked(db, profile)]
        _MEMO.update(key=key, ids=ids)
    except Exception as e:
        log.warning("Checking the waiting CVs against the profile: %s", e)
    finally:
        _MEMO["working"] = False
        db.close()


def remake(db, versions: list | None = None, tailor: bool = True) -> dict:
    """Make each CV again from the current profile, then let the AI tailor them (as many rounds as the morning
    queue needs). Returns counts: made, failed, tailored, and how many waiting CVs are still unbacked."""
    from .packages import generate_package
    versions = unbacked(db) if versions is None else versions
    made = failed = 0
    for v in versions:
        try:
            generate_package(db, v.job)
            made += 1
        except Exception as e:  # one that fails stays as it was, on its own page
            log.warning("Remaking the CV for job %s failed: %s", v.job_id, e)
            failed += 1
    # The session keeps what it loaded (expire_on_commit=False), so each job still listed its replaced version first:
    # the tailoring then found nothing waiting (28 Dec, the first real run). Read the jobs again.
    db.expire_all()
    tailored = tailor_all(db) if tailor and made else 0
    still = len(unbacked(db))
    _MEMO["key"] = None  # pages work it out again
    return {"made": made, "failed": failed, "tailored": tailored, "still": still}


def tailor_all(db) -> int:
    """The AI tailors the waiting CVs not tailored yet, a deck's worth per round as the morning queue does, until none
    is left. Returns how many it changed."""
    from . import morning
    tailored = 0
    for _ in range(10):
        done = morning.tailor(db)
        if not done:
            break
        tailored += sum(1 for t in done if t.get("changed"))
        db.expire_all()
    return tailored


def say(r: dict) -> str:
    text = f"Made {r['made']} CV(s) again from your profile"
    text += f"; the AI tailored {r['tailored']} to their jobs" if r["tailored"] else ""
    text += f". {r['failed']} couldn't be made (still on their job pages)" if r["failed"] else ""
    text += (f". {r['still']} still have lines your profile doesn't back: open them to fix those lines"
             if r["still"] else ". All waiting CVs can be approved now")
    return text + "."


def start() -> bool:
    """Remake in the background (the pages and Telegram answer at once). False when one is already running."""
    with _LOCK:
        if _RUN["running"]:
            return False
        _RUN.update(running=True, result=None)

    def work():
        db = SessionLocal()
        try:
            _RUN["result"] = say(remake(db))
            log.info("Remake: %s", _RUN["result"])
        except Exception as e:
            _RUN["result"] = f"Remaking stopped: {e}"
            log.exception("Remaking the waiting CVs failed")
        finally:
            _RUN["running"] = False
            db.close()
    threading.Thread(target=work, daemon=True, name="elakku-remake").start()
    return True


def main(argv: list[str]) -> int:
    from .db import init_db
    init_db()
    db = SessionLocal()
    try:
        if "--tailor" in argv:  # only the tailoring, e.g. after a remake made without it
            print(f"The AI tailored {tailor_all(db)} waiting CV(s) to their jobs.")
            return 0
        found = unbacked(db)
        if "--check" in argv:
            print(f"{len(found)} waiting CV(s) have lines your profile doesn't back.")
            return 0
        if not found:
            print("Every waiting CV is backed by your profile: nothing to remake.")
            return 0
        print(f"Making {len(found)} CV(s) again from your profile...", flush=True)
        print(say(remake(db, found)))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
