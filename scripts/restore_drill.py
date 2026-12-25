"""Restore drill: prove the online version's saved copy brings everything back on an empty server.

    .venv/bin/python scripts/restore_drill.py            the staging data: saved, locked, restored into an empty
                                                          folder, and compared table by table, file by file
    .venv/bin/python scripts/restore_drill.py --live     the newest snapshot in ELAKKU_SYNC_REMOTE (with
                                                          ELAKKU_SYNC_TOKEN and ELAKKU_SYNC_KEY set, as on Render),
                                                          restored into an empty folder and counted; read only

Nothing is written to the storage or to the data being checked. The settings in app/hosted/config.py are read once
on import, so each side runs in its own process with its own ELAKKU_HOSTED_ROOT.
"""
import hashlib
import json
import os
import secrets
import sqlite3
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable

# The server's own save (sync.save), into the temporary storage folder; its "restore done" mark goes there too, so
# nothing is written into the data being checked.
SAVE = """
from pathlib import Path
from app.hosted import sync
sync.RESTORED = Path({out!r}) / ".restored"
sync.RESTORED.touch()
print(sync.save(force=True))
"""
RESTORE = "from app.hosted import sync; print(sync.restore())"


def run(code: str, env: dict) -> str:
    done = subprocess.run([PY, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=600)
    if done.returncode:
        sys.exit(f"Failed:\n{done.stderr[-2000:]}")
    return done.stdout.strip()


def counts(db: Path) -> dict:
    """Rows in each table: the same numbers on both sides mean nothing was lost."""
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        if con.execute("pragma integrity_check").fetchone()[0] != "ok":
            return {"integrity": "FAILED"}
        tables = [r[0] for r in con.execute("select name from sqlite_master where type='table'")]
        return {t: con.execute(f'select count(*) from "{t}"').fetchone()[0] for t in tables}
    finally:
        con.close()


# What a snapshot leaves out on purpose (app/hosted/jobs.py SKIP_DIRS and SKIP_FILES): older copies, logs,
# LibreOffice's scratch profile, public data fetched again, the laptop's last visit.
LEFT_OUT = {"backups", "lo-profile", "logs", "sponsors", "odoo_partners.json", "worker_seen.txt"}


def inventory(root: Path) -> dict:
    """Every file that goes into a snapshot: databases by their rows (a copy's bytes differ), the rest by hash."""
    from_paths = {}
    for f in sorted(root.rglob("*")):
        rel = f.relative_to(root).as_posix()
        if not f.is_file() or rel.startswith(("run/", "backups/", "shared/", ".")) or LEFT_OUT & set(rel.split("/")):
            continue
        from_paths[rel] = counts(f) if f.suffix == ".db" else hashlib.sha256(f.read_bytes()).hexdigest()[:16]
    return from_paths


def main() -> None:
    live = "--live" in sys.argv
    base = {k: v for k, v in os.environ.items() if not k.startswith(("ELAKKU_HOSTED_ROOT", "ELAKKU_RUN_DIR"))}
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        empty = tmp / "empty"
        if live:
            if not base.get("ELAKKU_SYNC_REMOTE"):
                sys.exit("--live needs ELAKKU_SYNC_REMOTE, ELAKKU_SYNC_TOKEN and ELAKKU_SYNC_KEY set (as on Render).")
            env = {**base, "ELAKKU_HOSTED_ROOT": str(empty)}
        else:
            source = ROOT / "staging" / "hosted"
            if not (source / "gateway.db").exists():
                sys.exit("No staging data yet: run scripts/staging.sh and sign up a test account first.")
            store = tmp / "storage"
            store.mkdir()
            lock = {"ELAKKU_SYNC_REMOTE": f"folder:{store}", "ELAKKU_SYNC_KEY": secrets.token_urlsafe(32),
                    "ELAKKU_SYNC_TOKEN": ""}
            run(SAVE.format(out=str(store)), {**base, **lock, "ELAKKU_HOSTED_ROOT": str(source),
                                              "ELAKKU_RUN_DIR": str(tmp / "run-a")})
            env = {**base, **lock, "ELAKKU_HOSTED_ROOT": str(empty)}
        env["ELAKKU_RUN_DIR"] = str(tmp / "run-b")
        print(run(RESTORE, env))
        after = inventory(empty)
        users = sorted({p.split("/")[1] for p in after if p.startswith("users/")}, key=int)
        print(f"Accounts restored: {len(users)}")
        for u in users:
            db = after.get(f"users/{u}/data/elakku.db", {})
            print(f"  account {u}: {db.get('jobs', 0)} jobs, {db.get('cv_versions', 0)} CVs,"
                  f" {sum(1 for p in after if p.startswith(f'users/{u}/'))} files")
        if live:
            bad = [p for p, v in after.items() if isinstance(v, dict) and v.get("integrity")]
            print("Databases: all pass the integrity check" if not bad else f"Damaged: {bad}")
            sys.exit(1 if bad or not users else 0)
        before = inventory(source)
        missing = sorted(set(before) - set(after))
        differ = sorted(p for p in set(before) & set(after) if before[p] != after[p])
        print(json.dumps({"files_before": len(before), "files_after": len(after),
                          "missing": missing, "different": differ}, indent=1))
        sys.exit(1 if differ else 0)


if __name__ == "__main__":
    main()
