"""Server chores: everyone's daily job search, the hourly replies check, and backups.

The scheduler wakes every hour. For each account it runs the same `python -m app.discover --if-due` the
laptop uses, as that person (their own folders), one after another so job sites see polite, spaced-out
requests. While the gateway is awake it also reads, once an hour, the new mail of each account with Gmail connected
(`--replies`: no search), so an employer's answer reaches Telegram within the hour. Once a day it backs up all accounts; backups older than BACKUP_KEEP days are deleted, here and
in the optional off-site copy, so a deleted account is gone from backups within that time.
"""
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime
from pathlib import Path

from ..config import ROOT, log
from . import store
from .config import BACKUP_KEEP, BACKUPS_DIR, HOSTED_ROOT, RCLONE_REMOTE, STORE_PATH, USERS_DIR
from .workspaces import env_for, home

SEARCH_TIMEOUT = 45 * 60
REPLIES_TIMEOUT = 5 * 60


def search_all(only_admins: bool = False) -> None:
    for user in store.users():
        if only_admins and not user["admin"]:
            continue
        if not (home(user["id"]) / "data" / "master_profile.json").exists():
            continue  # hasn't set up a profile yet: nothing to search for
        try:
            r = subprocess.run([sys.executable, "-m", "app.discover", "--if-due"], cwd=ROOT, env=env_for(user["id"]),
                               capture_output=True, text=True, timeout=SEARCH_TIMEOUT)
            report(user["id"], r.stdout, r.returncode, r.stderr)
        except subprocess.TimeoutExpired:
            say(f"Daily search for #{user['id']} took too long and was stopped", warn=True)


def any_due(only_admins: bool = True) -> bool:
    """Whether any account's search (or afternoon quick look) is due now, asked of a copy of the data before GitHub's
    daily run does anything heavy: two of its three runs a day find the search done, and used to ask the laptop copy
    to pause and install everything first, for nothing."""
    due = False
    for user in store.users():
        if (only_admins and not user["admin"]) or not (home(user["id"]) / "data" / "master_profile.json").exists():
            continue
        r = subprocess.run([sys.executable, "-m", "app.discover", "--due"], cwd=ROOT, env=env_for(user["id"]),
                           capture_output=True, text=True, timeout=5 * 60)
        answer = (r.stdout.strip().splitlines() or [f"couldn't tell ({r.stderr.strip()[-200:]})"])[-1]
        say(f"Daily search for #{user['id']}: {answer}")
        due = due or answer in ("due", "quick") or r.returncode != 0  # unsure: search, as before
    return due


def remake_all(email: str = "") -> int:
    """Make the waiting CVs a profile no longer backs again from it (app/remake.py), for one account or everyone,
    each with its own settings, as its daily search runs. Returns how many accounts it ran for."""
    ran = 0
    for user in store.users():
        if (email and user["email"] != email) or not (home(user["id"]) / "data" / "master_profile.json").exists():
            continue
        r = subprocess.run([sys.executable, "-m", "app.remake"], cwd=ROOT, env=env_for(user["id"]),
                           capture_output=True, text=True, timeout=90 * 60)
        lines = [line for line in r.stdout.splitlines() if line.strip()] or [r.stderr.strip()[-300:]]
        say(f"Remake for #{user['id']}: " + " ".join(lines[-2:]))
        ran += 1
    return ran


KEY_LINE = re.compile(r"Search #\d+ |Quick look|Morning queue|Translated \d+|Closed since")
FAILED_SOURCE = re.compile(r"^\s*(\w+): FAILED \((.*)\)$")


def say(text: str, warn: bool = False) -> None:
    """Printed, so GitHub's daily run shows it (its log doesn't show log.info); a warning is also marked on the run's
    page there. 22-26 Dec a source failed on every run and the log only said "Nothing new to save."."""
    print(text, flush=True)
    if warn:
        log.warning(text)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print("::warning::" + text.replace("\n", " "), flush=True)


def report(uid: int, out: str, code: int = 0, err: str = "") -> None:
    """One account's search, from `python -m app.discover --if-due`'s output: what it began with, its summary, and
    each source that failed; or that it had nothing to do (today's search already ran)."""
    lines = out.strip().splitlines()
    if not lines and not code:
        say(f"Daily search for #{uid}: nothing to do now (today's search already ran, or it isn't time yet).")
    key = [line for line in lines if KEY_LINE.search(line)]  # "Search #40 done: 20 new job(s)." and the CVs made
    for line in dict.fromkeys(lines[:1] + key + lines[-1:]):
        say(f"Daily search for #{uid}: {line.strip()}")
    for line in lines:
        m = FAILED_SOURCE.match(line)
        if m:
            say(f"Daily search for #{uid}: {m[1]} failed: {m[2][:300]}", warn=True)
    if code:
        say(f"Daily search for #{uid} failed: {err.strip()[-500:]}", warn=True)


def gmail_on(uid: int) -> bool:
    """Whether this account has Gmail connected, read from its files without starting anything."""
    import json
    data = home(uid) / "data"
    try:
        address = json.loads((data / "connections.json").read_text()).get("gmail", {}).get("email")
        return bool(address) and "gmail-app-password" in json.loads((data / "secrets.json").read_text())
    except (FileNotFoundError, ValueError, AttributeError):
        return False


def replies_all() -> None:
    """Each account with Gmail connected: new mail read and employers' replies sent to its Telegram."""
    for user in store.users():
        if not (home(user["id"]) / "data" / "master_profile.json").exists() or not gmail_on(user["id"]):
            continue
        try:
            r = subprocess.run([sys.executable, "-m", "app.discover", "--replies"], cwd=ROOT, env=env_for(user["id"]),
                               capture_output=True, text=True, timeout=REPLIES_TIMEOUT)
            if r.returncode:
                log.warning("Replies check for #%s failed: %s", user["id"], r.stderr.strip()[-500:])
        except subprocess.TimeoutExpired:
            log.warning("Replies check for #%s took too long and was stopped", user["id"])


def _copy_db(src: Path, dst: Path) -> None:
    """A consistent copy of a SQLite file even while it is in use."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(src) as a, sqlite3.connect(dst) as b:
        a.backup(b)


# Not worth keeping: older copies, LibreOffice's profile, logs (they change on every request, so each would make a
# new snapshot and use up a free server's outbound traffic), and public data fetched again when needed.
SKIP_DIRS = {"backups", "lo-profile", "logs", "sponsors"}
SKIP_FILES = {"odoo_partners.json", "worker_seen.txt"}  # the last: when the laptop last asked for work


def user_files():
    """Every account file worth keeping: not older copies, sockets, SQLite's scratch files, logs or caches."""
    for f in USERS_DIR.rglob("*"):
        rel = f.relative_to(USERS_DIR)
        if (f.is_file() and not SKIP_DIRS & set(rel.parts) and f.name not in SKIP_FILES and f.suffix != ".sock"
                and not f.name.endswith("-journal")):
            yield f, rel


# The server's own small state files kept with the accounts (decision 127): when the weekly training export last ran.
# (This month's free-plan counts, budget.json, are kept in the storage on their own: they change every few minutes.)
SERVER_FILES = ("training.json",)


def stage_all(stage: Path) -> None:
    """Copy all accounts (sign-in file, server keys, every workspace) into `stage`, databases copied safely."""
    stage.mkdir(parents=True, exist_ok=True)
    if STORE_PATH.exists():
        _copy_db(STORE_PATH, stage / "gateway.db")
    for f in HOSTED_ROOT.glob("*.key"):
        shutil.copy2(f, stage / f.name)
    for name in SERVER_FILES:
        if (HOSTED_ROOT / name).exists():
            shutil.copy2(HOSTED_ROOT / name, stage / name)
    for f, rel in user_files():
        out = stage / "users" / rel
        if f.suffix == ".db":
            _copy_db(f, out)
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(f, out)


def backup() -> Path:
    stamp = datetime.now().strftime("%Y%m%d-%H%M")
    target = BACKUPS_DIR / f"elakku-{stamp}.tar.gz"
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "elakku"
        stage_all(stage)
        with tarfile.open(target, "w:gz") as tar:
            tar.add(stage, arcname="elakku")
    target.chmod(0o600)
    made = [*BACKUPS_DIR.glob("elakku-*.tar.gz"), *BACKUPS_DIR.glob("jobpilot-*.tar.gz")]  # jobpilot-: before the rename
    for old in sorted(made, key=lambda p: p.name.split("-", 1)[1])[:-BACKUP_KEEP]:
        old.unlink()
    if RCLONE_REMOTE and shutil.which("rclone"):
        subprocess.run(["rclone", "copy", str(target), RCLONE_REMOTE], check=False, timeout=1800)
        subprocess.run(["rclone", "delete", "--min-age", f"{BACKUP_KEEP + 1}d", RCLONE_REMOTE], check=False, timeout=600)
    log.info("Backup written: %s", target.name)
    return target


# Laptop files that don't belong online: its sign-in password and sessions, keys kept outside the keyring,
# older database copies and LibreOffice's scratch folder.
LAPTOP_ONLY_FILES = {"data/auth.json", "data/secrets.json"}
LAPTOP_ONLY_DIRS = ("data/backups/", "data/lo-profile/")


UNPACKED_LIMIT = 300 * 1024 * 1024


def import_laptop(uid: int, fileobj) -> int:
    """Put a laptop backup (./backup.sh: data/ and output/ in one .tar.gz) into this account's workspace.
    What the account had before is kept in before-import-<date>/. Returns the number of files brought in.
    Restart the gateway afterwards so a running workspace reopens the new database."""
    h = home(uid)
    h.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=h) as tmp, tarfile.open(fileobj=fileobj, mode="r:gz") as tar:
        stage, count, unpacked = Path(tmp), 0, 0
        for m in tar.getmembers():
            name = m.name.removeprefix("./")
            parts = Path(name).parts
            if (not m.isfile() or not parts or parts[0] not in ("data", "output") or ".." in parts or name.startswith("/")
                    or name in LAPTOP_ONLY_FILES or name.startswith(LAPTOP_ONLY_DIRS)):
                continue
            unpacked += m.size  # a small upload can unpack to many GB and fill the disk for everyone
            if unpacked > UNPACKED_LIMIT:
                raise ValueError("That backup unpacks to more than 300 MB, which is more than a laptop's Elakku holds.")
            out = stage / name
            out.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(m) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst)
            count += 1
        if not (stage / "data" / "elakku.db").exists():
            raise ValueError("That file has no data/elakku.db: make it on the laptop with ./backup.sh")
        kept = h / f"before-import-{datetime.now():%Y%m%d-%H%M%S}"
        kept.mkdir()
        for sub in ("data", "output"):
            if (h / sub).exists():
                (h / sub).rename(kept / sub)
            (stage / sub).mkdir(exist_ok=True)
            (stage / sub).rename(h / sub)
    log.info("Imported %s laptop file(s) into #%s; the old files are in %s", count, uid, kept.name)
    return count


def import_profile(uid: int, data: bytes) -> dict:
    """Replace only this account's profile with the laptop's data/master_profile.json; jobs, CVs and settings stay.
    The profile it had is kept as master_profile.json.bak. Raises ValueError with a message for the person."""
    import json
    from ..profile import clean_text, validate_profile
    try:
        profile = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ValueError("That file isn't a profile. Upload data/master_profile.json from the laptop.")
    if not isinstance(profile, dict):
        raise ValueError("That file isn't a profile. Upload data/master_profile.json from the laptop.")
    profile = clean_text(profile)
    validate_profile(profile)  # "Profile is missing: …" for a file that isn't one
    target = home(uid) / "data" / "master_profile.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target.replace(target.with_suffix(".json.bak"))
    target.write_text(json.dumps(profile, indent=2, ensure_ascii=False), encoding="utf-8")
    log.info("Profile brought in from the laptop for #%s", uid)
    return profile


def scheduler() -> None:
    """Run forever: searches every hour (each account at most once a day), one backup a day."""
    last_backup = ""
    while True:
        try:
            search_all()
            today = datetime.now().strftime("%Y-%m-%d")
            if today != last_backup and datetime.now().hour >= 2:
                backup()
                last_backup = today
        except Exception:
            log.exception("Scheduler round failed")
        time.sleep(3600)
