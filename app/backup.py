"""Backups.

    python -m app.backup                 copy the database and master profile into data/backups (the daily search
                                         does this too; the last 20 are kept)
    python -m app.backup --file FOLDER   one dated file with everything that isn't in Git (data/ and output/),
                                         to copy to a USB stick or your own Google Drive. ./backup.sh runs this.

Both are safe while Elakku runs: the database is copied with SQLite's own backup, never as a file that is
half written. Restore a file with: tar xzf elakku-backup-….tar.gz (see MOVING.md).
"""
import os
import shutil
import sqlite3
import sys
import tarfile
import tempfile
from datetime import datetime
from pathlib import Path

from .config import BACKUP_DIR, DATA_DIR, DB_PATH, OUTPUT_DIR, PROFILE_PATH, log

KEEP = 20
# Left out of the backup file: older copies of the database, and LibreOffice's scratch folder.
SKIP = (BACKUP_DIR, DATA_DIR / "lo-profile")


def _copy_db(target: Path) -> None:
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(target)
    with dst:
        src.backup(dst)  # safe even while the app is running
    src.close()
    dst.close()


def backup() -> str:
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = BACKUP_DIR / stamp
    target.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        _copy_db(target / "elakku.db")
    if PROFILE_PATH.exists():
        shutil.copy2(PROFILE_PATH, target / "master_profile.json")
    for old in sorted(p for p in BACKUP_DIR.iterdir() if p.is_dir())[:-KEEP]:
        shutil.rmtree(old)
    log.info("Backup written to %s", target)
    return str(target)


def _files(folder: Path):
    for f in sorted(folder.rglob("*")):
        if f.is_file() and not f.is_symlink() and not any(f.is_relative_to(s) for s in SKIP):
            yield f


def backup_file(folder: str | Path) -> Path:
    """data/ and output/ in one file, elakku-backup-<date>-<time>.tar.gz, readable only by you."""
    folder = Path(folder).expanduser().resolve()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"elakku-backup-{datetime.now():%Y%m%d-%H%M%S}.tar.gz"
    db_files = {DB_PATH, DB_PATH.with_name(DB_PATH.name + "-journal"), DB_PATH.with_name(DB_PATH.name + "-wal")}
    with tempfile.TemporaryDirectory() as tmp:
        partial = target.with_name(target.name + ".part")
        fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as out, tarfile.open(fileobj=out, mode="w:gz") as tar:
            if DB_PATH.exists():
                _copy_db(Path(tmp) / "elakku.db")
                tar.add(Path(tmp) / "elakku.db", arcname="data/elakku.db")
            for f in _files(DATA_DIR):
                if f not in db_files and not f.is_relative_to(folder):
                    tar.add(f, arcname=str(Path("data") / f.relative_to(DATA_DIR)))
            if OUTPUT_DIR.exists():
                for f in _files(OUTPUT_DIR):
                    tar.add(f, arcname=str(Path("output") / f.relative_to(OUTPUT_DIR)))
        partial.rename(target)  # only a finished file gets the real name
    log.info("Backup file written to %s", target)
    return target


if __name__ == "__main__":
    if sys.argv[1:2] == ["--file"]:
        path = backup_file(sys.argv[2] if len(sys.argv) > 2 else Path.home() / "elakku-backups")
        print(f"Backup saved: {path} ({path.stat().st_size / 1e6:.1f} MB)")
    else:
        print(backup())
