"""Keep the online version's data in a private storage space, for hosts whose own disk is wiped on every
restart (Render's free plan).

    ELAKKU_SYNC_REMOTE  hf:<user>/<dataset>: a private Hugging Face dataset (folder:/path works too, for tests)
    ELAKKU_SYNC_TOKEN   a Hugging Face token that can write to that dataset only
    ELAKKU_SYNC_KEY     any long random text: snapshots are locked with it before they leave the server, so the
                        storage company can't read them. Keep a copy: without it the snapshots can't be opened.

`python -m app.hosted start` brings back the newest snapshot, then runs the gateway. While running, the gateway
saves a new snapshot every SYNC_MINUTES when something changed, and once more when it is stopped. The newest
SYNC_KEEP are kept, none older than BACKUP_KEEP days, so a deleted account leaves the storage within that time.

CVs, letters and form pictures (BIG) never change once made, so each is stored once as its own locked file, named
by its contents; a snapshot lists which one goes where (files.json). A save then sends only the databases and small
files, about 1 MB, instead of every CV again: Render's free plan allows 5 GB of outbound traffic a month and stops
the server for the rest of the month when it's used up (it was, in December 2026, by full snapshots every 5 minutes).
"""
import base64
import hashlib
import io
import json
import os
import re
import shutil
import tarfile
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from ..config import log
from .config import BACKUP_KEEP, HOSTED_ROOT, STORE_PATH, SYNC_KEEP, SYNC_KEY, SYNC_REMOTE, SYNC_TOKEN
from . import budget
from .jobs import SERVER_FILES, stage_all, user_files

PREFIX, SUFFIX = "snapshot-", ".tar.gz.locked"
FILE_PREFIX, FILE_SUFFIX = "file-", ".locked"  # one CV, letter or picture, named by the SHA-256 of its contents
BIG = (".pdf", ".docx", ".png", ".jpg", ".jpeg")


def stored_apart(rel: Path) -> bool:
    """Sent once and stored by its content, not in every snapshot: the CVs, letters and pictures, and the old copies an
    import keeps (before-import-<date>/, never changed again; on 30 Dec they were half of every 2.6 MB save)."""
    parts = rel.parts
    if len(parts) < 3 or parts[0] != "users":
        return False
    return (rel.suffix.lower() in BIG and "output" in parts) or parts[2].startswith("before-import-")
MANIFEST = "files.json"
# The newest snapshot's list of stored files, also kept on its own in the storage (decision 139): the old code Render
# still runs when it's resumed on 1 Jan 2027 saves snapshots without a list and prunes ours; with this, a restore still
# finds every stored CV, and the old code (which only ever deletes snapshots) leaves it alone.
LATEST_LIST = "files-latest.json.locked"
STAMP = "%Y%m%d-%H%M%S-%f"
# Which copy writes the data now: the server (Render, or any host), GitHub's daily run while the server is suspended,
# or the online version run on the owner's laptop (`./online-here.sh`). Each writes lease.json with every save and
# holds it LEASE_MINUTES; another copy doesn't save while someone else's is live, so two copies never overwrite each
# other's work. The server always takes it: it's the main home, and a laptop copy stops saving once it's back.
LEASE = "lease.json"
MAIN = "server"
HOLDER = os.environ.get("ELAKKU_SYNC_HOLDER", MAIN)
LEASE_MINUTES = 75  # more than two saves apart (SYNC_MINUTES, 30): a copy that stopped without a word frees it soon

# Written once the start-up restore has finished. Until then nothing is saved, so an empty server that couldn't
# reach the storage never replaces good snapshots with nothing.
RESTORED = HOSTED_ROOT / ".sync-restored"
STARTED = HOSTED_ROOT / ".sync-started"  # the snapshot this copy was started from (RESTORED moves on with each save)
# Stored files a restore couldn't bring back, {path: digest}: kept listed in the next snapshots, so their stored copy
# isn't tidied away and the next start tries again (decision 134: before, a failed download was a CV lost for good).
MISSING = HOSTED_ROOT / ".sync-missing.json"
RETRY_WAITS = (1, 3)  # seconds before the second and third try of a stored file at restore


def enabled() -> bool:
    return bool(SYNC_REMOTE)


class FolderRemote:
    def __init__(self, path: str):
        self.path = Path(path)
        self.path.mkdir(parents=True, exist_ok=True)

    def names(self) -> list[str]:
        return [p.name for p in self.path.iterdir()]

    def get(self, name: str) -> bytes:
        return (self.path / name).read_bytes()

    def replace(self, name: str, data: bytes, delete: list[str]) -> None:
        self.put({name: data}, delete)

    def put(self, files: dict[str, bytes], delete: list[str]) -> None:
        for name, data in files.items():
            (self.path / name).write_bytes(data)
        for old in delete:
            (self.path / old).unlink(missing_ok=True)

    def squash(self) -> None:
        pass


class HuggingFaceRemote:
    """A private dataset. One commit per save; once a day its history is squashed, so deleted snapshots are gone."""

    def __init__(self, repo: str, token: str):
        from huggingface_hub import HfApi
        self.api, self.repo = HfApi(token=token), repo

    def names(self) -> list[str]:
        return self.api.list_repo_files(self.repo, repo_type="dataset")

    def get(self, name: str) -> bytes:
        with tempfile.TemporaryDirectory() as tmp:
            return Path(self.api.hf_hub_download(self.repo, name, repo_type="dataset", local_dir=tmp)).read_bytes()

    def replace(self, name: str, data: bytes, delete: list[str]) -> None:
        self.put({name: data}, delete)

    def put(self, files: dict[str, bytes], delete: list[str]) -> None:
        """All in one commit."""
        from huggingface_hub import CommitOperationAdd, CommitOperationDelete
        ops = ([CommitOperationAdd(path_in_repo=n, path_or_fileobj=d) for n, d in files.items()]
               + [CommitOperationDelete(n) for n in delete])
        snap = next((n for n in files if n.startswith(PREFIX)), "files")
        self.api.create_commit(self.repo, ops, commit_message=f"Elakku snapshot {snap}", repo_type="dataset")

    def squash(self) -> None:
        self.api.super_squash_history(self.repo, repo_type="dataset", commit_message="Elakku snapshots")


def where_to(text: str) -> tuple[str, str]:
    """("hf", "user/dataset") or ("folder", path) from the setting, also when it was pasted as the dataset's web
    address, as user/dataset alone, or with spaces or quotes around it (copied from one settings page to another)."""
    text = text.strip().strip("\"'").strip()
    web = re.match(r"(?:https?://)?(?:www\.)?huggingface\.co/(?:datasets/)?([\w.-]+/[\w.-]+)", text)
    if web:
        return "hf", web.group(1)
    kind, _, where = text.partition(":")
    kind, where = kind.strip().lower(), where.strip().strip("/")
    if kind == "hf" and where:
        return "hf", where.removeprefix("datasets/")
    if kind == "folder" and where:
        return "folder", text.partition(":")[2].strip()
    if re.fullmatch(r"[\w.-]+/[\w.-]+", text):
        return "hf", text
    return "", ""


def lease(r=None) -> dict | None:
    """{"holder", "until", "tidied"} as last written, or None."""
    r = r or remote()
    if LEASE not in r.names():
        return None
    try:
        d = json.loads(r.get(LEASE))
        return d if isinstance(d, dict) and d.get("holder") else None
    except (ValueError, OSError):
        return None


def _live(d: dict | None) -> bool:
    try:
        return bool(d) and datetime.fromisoformat(d["until"]) > datetime.now(timezone.utc)
    except (KeyError, TypeError, ValueError):
        return False


def held_by_other(r=None) -> str:
    """Who else is writing the data now ("" when nobody else is). The main server never waits."""
    if HOLDER == MAIN:
        return ""
    d = lease(r)
    return d["holder"] if _live(d) and d["holder"] != HOLDER else ""


def _lease_bytes(minutes: int = LEASE_MINUTES, tidied: str = "") -> bytes:
    """Who writes the data and until when; also the day the storage was last tidied (decision 128: a fresh process,
    as after each of Render's cold starts, would otherwise tidy again)."""
    until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    return json.dumps({"holder": HOLDER, "until": until.isoformat(timespec="seconds"),
                       "tidied": tidied or _state.get("squashed", "")}).encode()


def take_lease(r=None) -> None:
    r = r or remote()
    tidied = _state.get("squashed") or str((lease(r) or {}).get("tidied", ""))  # a fresh process keeps the stored date
    r.put({LEASE: _lease_bytes(tidied=tidied)}, [])


def _budget_for(r) -> bytes | None:
    """This month's counts to write. Before a process's first write they're merged with the stored ones, the larger
    kept (decision 134: a failed read at restore made that first write lower them); None when the stored ones can't be
    read, and then nothing is written."""
    if _state.get("budget") is None:
        try:
            if budget.REMOTE in r.names():
                budget.adopt(r.get(budget.REMOTE))
        except Exception as e:
            log.warning("Free-plan counts not written: the stored ones couldn't be read (%s)", type(e).__name__)
            return None
    return budget.dump()


def keep_budget(r=None) -> bool:
    """On shutdown: this month's free-plan counts into the storage when they changed since the last save (a quiet
    spell's hours and traffic would be lost with Render's disk). Only on Render. True when written."""
    if not (budget.on() and enabled()):
        return False
    r = r or remote()
    data = _budget_for(r)
    if data is None or data == _state.get("budget"):
        return False
    r.put({budget.REMOTE: data}, [])
    _state["budget"] = data
    return True


def give_up_lease(r=None) -> None:
    """When this copy stops: the lease ends now, if it's still ours."""
    r = r or remote()
    d = lease(r) or {}
    if d.get("holder") == HOLDER:
        r.put({LEASE: _lease_bytes(0, tidied=_state.get("squashed") or str(d.get("tidied", "")))}, [])


# GitHub's daily search asks a laptop copy that holds the data to step aside for it (25 Dec: two of three daily runs
# found the laptop holding the data and searched nothing, and the laptop never searches by itself).
HANDOVER = "handover.json"
HANDOVER_MINUTES = 15  # a request older than this is ignored
FOLLOW_AFTER_HANDOVER = 60  # minutes: if no newer data came, the laptop copy takes the data back anyway


def ask_handover(r=None) -> None:
    (r or remote()).put({HANDOVER: json.dumps({"by": HOLDER, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}).encode()}, [])


def handover_asked(r=None) -> str:
    """Who asked this copy to step aside in the last few minutes ("" when nobody, or when already answered)."""
    r = r or remote()
    if HOLDER == MAIN or HANDOVER not in r.names():
        return ""
    try:
        d = json.loads(r.get(HANDOVER))
        at = datetime.fromisoformat(d["at"])
    except (ValueError, KeyError, TypeError, OSError):
        return ""
    fresh = datetime.now(timezone.utc) - at < timedelta(minutes=HANDOVER_MINUTES)
    if not fresh or d.get("by") in ("", HOLDER) or _state.get("answered") == d["at"]:
        return ""
    if at.tzinfo is None:
        at = at.replace(tzinfo=timezone.utc)
    try:
        started = _when(STARTED.read_text().strip()) if STARTED.exists() else None
    except ValueError:
        started = None
    if started and started > at:
        # This copy started from data saved after the request, so it has been answered (25 Dec: the laptop copy,
        # started again with GitHub's result, read the same request a second time and waited an hour for nothing).
        return ""
    _state["answered"] = d["at"]
    return d["by"]


def handover_done(r=None) -> None:
    """GitHub's search withdraws its request once it has saved, or when it gives up waiting (a laptop that wakes up
    later would otherwise step aside for a search that never comes)."""
    r = r or remote()
    if HANDOVER in r.names():
        r.put({}, [HANDOVER])


def took_back() -> str:
    """Why a laptop copy that stepped aside starts again without newer data: "nothing new" (the search finished and
    had nothing to save), "timeout" (nothing came within FOLLOW_AFTER_HANDOVER minutes), or "" (it follows newer data)."""
    if not _state.get("handed_over"):
        return ""
    if _state.get("follow") in ("nothing new", "timeout"):
        return _state["follow"]
    return "timeout" if time.time() - _state["handed_over"] > FOLLOW_AFTER_HANDOVER * 60 else ""


def paused() -> bool:
    """While stepped aside for GitHub's search: this copy changes nothing (pages, the bot, background jobs wait), so
    it can start again with GitHub's result without losing anything."""
    return bool(_state.get("handed_over"))


def step_aside(asker: str, r=None) -> None:
    """Save what's here, free the data for `asker`, and wait (no saving) until its newer data comes back."""
    r = r or remote()
    save()
    give_up_lease(r)
    _state.update(blocked=asker, handed_over=time.time())
    log.warning("Handed the data to %s for its search; this copy starts again with the result when it's saved.", asker)


def remote():
    kind, where = where_to(SYNC_REMOTE)
    if kind == "hf":
        return HuggingFaceRemote(where, SYNC_TOKEN)
    if kind == "folder":
        return FolderRemote(where)
    # The value itself isn't shown: it may be a secret's (GitHub hides it in logs anyway).
    raise ValueError(f"ELAKKU_SYNC_REMOTE should be hf:<your Hugging Face name>/<dataset>, e.g. hf:asha/elakku-data "
                     f"(it is {len(SYNC_REMOTE)} characters{', with no colon' if ':' not in SYNC_REMOTE else ''})")


def _fernet() -> Fernet:
    if len(SYNC_KEY) < 20:
        raise ValueError("ELAKKU_SYNC_KEY must be set to a long random text (20 characters or more)")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(SYNC_KEY.encode()).digest()))


def snapshots(r) -> list[str]:
    """Snapshot names in the storage, oldest first."""
    return sorted(n for n in r.names() if n.startswith(PREFIX) and n.endswith(SUFFIX))


def _when(name: str) -> datetime:
    return datetime.strptime(name[len(PREFIX):-len(SUFFIX)], STAMP).replace(tzinfo=timezone.utc)


# --- start-up -----------------------------------------------------------------------------------------------

def restore() -> str:
    """Bring back the newest snapshot into an empty data folder. Raises if the storage can't be read, so the
    server doesn't start with nothing."""
    if not enabled():
        return "Saving elsewhere is off (no ELAKKU_SYNC_REMOTE): nothing to restore."
    if STORE_PATH.exists():
        RESTORED.touch()
        return "This server already has its data: nothing restored."
    r, lock = remote(), _fernet()
    names = snapshots(r)
    if not names:
        RESTORED.touch()
        return "No snapshot in the storage yet: starting empty."
    try:
        data = lock.decrypt(r.get(names[-1]))
    except InvalidToken:
        raise ValueError(f"{names[-1]} can't be opened with this ELAKKU_SYNC_KEY: it was locked with another key")
    count, listed, had_list = 0, {}, False
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
        for m in tar.getmembers():
            parts = Path(m.name).parts
            if not m.isfile() or len(parts) < 2 or parts[0] not in ("elakku", "jobpilot") or ".." in parts or m.name.startswith("/"):
                continue
            if parts[1:] == (MANIFEST,):
                listed, had_list = json.loads(tar.extractfile(m).read()), True
                continue
            out = HOSTED_ROOT.joinpath(*parts[1:])
            out.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(m) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst)
            out.chmod(0o600 if out.suffix == ".key" else 0o644)
            count += 1
    if not had_list and LATEST_LIST in r.names():  # a snapshot saved by an older Elakku (no list): use the last one
        try:
            listed = {rel: d for rel, d in json.loads(lock.decrypt(r.get(LATEST_LIST))).items()
                      if not HOSTED_ROOT.joinpath(*Path(rel).parts).exists()}  # only what the snapshot didn't carry
            log.warning("%s has no list of stored files (saved by an older Elakku); using the last list: %s file(s)",
                        names[-1], len(listed))
        except Exception as e:  # the snapshot itself is back either way
            log.warning("The last list of stored files couldn't be read: %s", type(e).__name__)
    wanted = [(rel, digest) for rel, digest in listed.items()  # the CVs and pictures, each stored once
              if ".." not in Path(rel).parts and not rel.startswith("/") and re.fullmatch(r"[0-9a-f]{64}", digest)]

    places: dict[str, list[str]] = {}  # each stored file fetched once, written wherever it's listed (30 Dec: 1218
    for rel, digest in wanted:  # listed files were 637 stored ones, so every cold start fetched 581 twice)
        places.setdefault(digest, []).append(rel)

    def fetch(digest):
        for wait in (0, *RETRY_WAITS):  # a rate limit or a timeout is usually gone a moment later
            time.sleep(wait)
            try:
                return digest, lock.decrypt(r.get(FILE_PREFIX + digest + FILE_SUFFIX))
            except Exception as e:  # one lost file must not keep everyone's data from coming back
                why = e
        log.warning("Couldn't bring back %s: %s", places[digest][0], why)
        return digest, None

    from concurrent.futures import ThreadPoolExecutor
    missing, lost = 0, {}
    with ThreadPoolExecutor(max_workers=16) as pool:  # several at a time: one by one took minutes for a thousand CVs
        for digest, content in pool.map(fetch, places):
            if content is None:
                missing += len(places[digest])
                lost.update({rel: digest for rel in places[digest]})
                continue
            for rel in places[digest]:
                out = HOSTED_ROOT.joinpath(*Path(rel).parts)
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(content)
                count += 1
    RESTORED.write_text(names[-1])  # what this copy started from: save() checks nobody saved after it
    STARTED.write_text(names[-1])
    if lost:
        MISSING.write_text(json.dumps(lost))
        log.warning("%s stored file(s) couldn't be brought back; they stay listed, so the next start tries again", len(lost))
    else:
        MISSING.unlink(missing_ok=True)
    if budget.on():  # this month's free-plan counts (decision 127); extra: the data is back either way
        try:
            if budget.REMOTE in r.names():
                budget.adopt(r.get(budget.REMOTE))
        except Exception as e:
            log.warning("Free-plan counts not brought back: %s", type(e).__name__)
    return f"Restored {count} file(s) from {names[-1]}." + (f" {missing} file(s) couldn't be found." if missing else "")


# --- while running ------------------------------------------------------------------------------------------

_state = {"signature": None, "squashed": "", "saved": ""}


# Values rewritten on every routine check, left out of the change check (decision 129): Gmail's last_sync changed on
# every replies check, so each one made a save with nothing new. They still go with the next real save.
QUIET_KEYS = {"connections.json": (("gmail", "last_sync"),)}


def _quiet_view(f: Path) -> str | None:
    """The file's content without its quiet values, as a hash; None when it can't be read that way."""
    try:
        d = json.loads(f.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    for *where, key in QUIET_KEYS[f.name]:
        node = d
        for k in where:
            node = node.get(k) if isinstance(node, dict) else None
        if isinstance(node, dict):
            node.pop(key, None)
    return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()


def signature() -> tuple:
    """Changes whenever any file that goes into a snapshot changes (beyond its quiet values)."""
    files = [f for f in [STORE_PATH, *HOSTED_ROOT.glob("*.key"), *(HOSTED_ROOT / n for n in SERVER_FILES)]
             if f.exists()] + [f for f, _ in user_files()]
    out = []
    for f in files:
        view = _quiet_view(f) if f.name in QUIET_KEYS else None
        if view is None:
            st = f.stat()
            out.append((str(f), st.st_size, st.st_mtime_ns))
        else:
            out.append((str(f), view, 0))
    return tuple(sorted(out))


def newer_than_ours(r) -> str:
    """The newest snapshot, when another copy saved it after the one this copy started from or last saved ("" when
    not, and always for the main server, which never waits). Only one copy writes at a time (the lease), but a copy
    that slept past its lease wakes up behind."""
    if HOLDER == MAIN:
        return ""
    ours = RESTORED.read_text().strip() if RESTORED.exists() else ""
    names = snapshots(r)
    return names[-1] if ours and names and names[-1] > ours else ""


# One save at a time, and no "did another copy take over?" check while this copy is saving: on 28 Dec the check ran
# while the copy's own snapshot was uploading (already listed in the storage, not yet noted as ours in RESTORED), took
# it for another copy's newer data, stopped saving and restarted the workspace with its own data.
_SAVING = threading.Lock()


def check_taken_over() -> str:
    """For a copy that isn't the main server: whether another copy took over since it started (then it stops
    saving, and its pages say so). Asked every few minutes, not only when something changed; skipped while this
    copy is saving (save() makes the same checks itself)."""
    if HOLDER == MAIN or not enabled() or not RESTORED.exists() or _state.get("blocked"):
        return _state.get("blocked", "")
    if not _SAVING.acquire(blocking=False):
        return ""
    try:
        r = remote()
        other = held_by_other(r)
        if other or newer_than_ours(r):
            _state["blocked"] = other or (lease(r) or {}).get("holder") or "another copy"
            log.warning("This copy no longer saves: %s took over. Close it and start it again to get the newest data.",
                        _state["blocked"])
    finally:
        _SAVING.release()
    return _state.get("blocked", "")


def can_follow() -> bool:
    """A laptop copy that stopped saving because another copy (GitHub's daily run) saved newer data: whether it can
    simply start again from that data, because nothing here changed since it last saved or started. Never when the
    server is back (then the website is the place) or while the other copy is still writing."""
    if HOLDER == MAIN or not blocked() or blocked() == MAIN or not enabled():
        return False
    if signature() != _state.get("signature"):
        return False  # changes made here would be lost: the pages say so, and the owner decides
    try:
        r = remote()
        if held_by_other(r):
            return False
        if _state.get("handed_over"):  # stepped aside for GitHub's search: wait for its result
            if newer_than_ours(r):
                _state["follow"] = "newer"
            elif HANDOVER not in r.names():
                # It finished (lease freed, request withdrawn) and saved nothing new: start again with this data now.
                # (26 Dec: GitHub's search had nothing new to save, and the laptop copy waited the full hour.)
                _state["follow"] = "nothing new"
            elif time.time() - _state["handed_over"] > FOLLOW_AFTER_HANDOVER * 60:
                _state["follow"] = "timeout"  # its request is still there but nothing came: take the data back
            else:
                return False
        return True
    except Exception:
        return False


def blocked() -> str:
    """Who took over from this copy, so it no longer saves ("" while it does)."""
    return _state.get("blocked", "")


# The website's own address, for a laptop copy to see when it's back (app/online_here.py sets it). Its lease alone
# isn't enough: the server writes it only when it saves, and a free server asleep lets it run out within 75 minutes,
# so a laptop copy started then would take Telegram back from the website (decision 120).
SERVER_URL = os.environ.get("ELAKKU_SERVER_URL", "").rstrip("/")
SERVER_CHECK_MINUTES = 10


def server_is_up(get=None, timeout: float = 90) -> bool:
    """Whether the website answers again as the main server. A suspended Render answers 503 at once; a sleeping one
    wakes within a minute or so (hence the long wait); an old version without "holder" counts as the server."""
    if HOLDER == MAIN or not SERVER_URL:
        return False
    try:
        import httpx
        r = (get or httpx.get)(SERVER_URL + "/healthz", timeout=timeout, follow_redirects=True)
        d = r.json() if r.status_code == 200 else {}
        return bool(isinstance(d, dict) and d.get("ok") and d.get("holder", MAIN) == MAIN)
    except Exception:
        return False


def server_back(every: float = SERVER_CHECK_MINUTES * 60, get=None) -> bool:
    """For a laptop copy, asked often but checked at most once per `every` seconds: once the website is back, this
    copy stops saving (its pages say so), and gives Telegram and the hourly checks back to it."""
    if HOLDER == MAIN or not SERVER_URL:
        return False
    if _state.get("blocked") == MAIN:
        return True
    if time.time() - _state.get("probed", 0) < every:
        return False
    _state["probed"] = time.time()
    if not server_is_up(get=get):
        return False
    _state["blocked"] = MAIN
    _state.pop("handed_over", None)  # nothing to wait for: the website is the place now
    log.warning("The website is back (%s): this copy no longer saves; Telegram and the hourly checks are its job again.",
                SERVER_URL)
    return True


def mark_unchanged() -> None:
    """Take what's here now as already saved (just restored)."""
    _state["signature"] = signature()


def _missing() -> dict[str, str]:
    try:
        d = json.loads(MISSING.read_text())
    except (FileNotFoundError, ValueError):
        return {}
    return {k: v for k, v in d.items() if isinstance(k, str) and isinstance(v, str) and re.fullmatch(r"[0-9a-f]{64}", v)
            and ".." not in Path(k).parts and not k.startswith("/")} if isinstance(d, dict) else {}


def snapshot_parts() -> tuple[bytes, dict[str, Path], dict[str, str]]:
    """The snapshot without the big files, those files by the hash of their contents (where each is on this
    server), and the list saying which file goes where."""
    buf, files, listed = io.BytesIO(), {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "elakku"
        stage_all(stage)
        for f in sorted(stage.rglob("*")):
            rel = f.relative_to(stage)
            if f.is_file() and stored_apart(rel):
                original = HOSTED_ROOT / rel  # what is sent: the staged copy goes with the temporary folder (and a
                try:  # database's staged copy is rewritten by SQLite, so its bytes differ)
                    digest = hashlib.sha256(original.read_bytes()).hexdigest()
                except FileNotFoundError:  # deleted since it was staged: the staged copy stays in the snapshot
                    continue
                listed[rel.as_posix()] = digest
                files[digest] = original
                f.unlink()
        for rel, digest in _missing().items():  # not brought back at restore: still listed, still stored
            if rel not in listed and not (HOSTED_ROOT / rel).exists():
                listed[rel] = digest
        (stage / MANIFEST).write_text(json.dumps(listed))
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            tar.add(stage, arcname="elakku")
    return buf.getvalue(), files, listed


def _listed_in(r, name: str, lock: Fernet) -> set[str] | None:
    """The stored files a snapshot needs; None when it can't be read (then nothing is removed)."""
    try:
        with tarfile.open(fileobj=io.BytesIO(lock.decrypt(r.get(name))), mode="r:gz") as tar:
            try:
                return set(json.loads(tar.extractfile("elakku/" + MANIFEST).read()).values())
            except KeyError:  # no list: an older Elakku saved it (decision 139). Unknown, so nothing is removed
                return None
    except (InvalidToken, tarfile.TarError, OSError, ValueError) as e:
        log.warning("Couldn't read %s to tidy the stored files: %s", name, e)
        return None


class _ListedOnce:
    """The storage for one save, listed once (decision 131): a save asked for the full file list about five times,
    most of its 25-30 seconds, and Render kills a stopping server 30 seconds after asking it to stop. Listed again only
    after a write."""

    def __init__(self, r):
        self.r, self._names = r, None

    def names(self) -> list[str]:
        if self._names is None:
            self._names = list(self.r.names())
        return self._names

    def put(self, files: dict[str, bytes], delete: list[str]) -> None:
        self.r.put(files, delete)
        self._names = None

    def __getattr__(self, name):
        return getattr(self.r, name)


def save(force: bool = False) -> str | None:
    """Save a new snapshot if anything changed. Returns its name, or None when there was nothing to do."""
    with _SAVING:
        return _save(force)


def _save(force: bool) -> str | None:
    if not enabled() or not RESTORED.exists() or (HOLDER != MAIN and _state.get("blocked")):
        return None  # blocked: another copy saved newer work; this one never writes over it (restart to get it)
    sig = signature()
    if sig == _state["signature"] and not force:
        return None
    r, now, lock = _ListedOnce(remote()), datetime.now(timezone.utc), _fernet()
    other = held_by_other(r)
    if other:  # e.g. the server is back while a laptop copy is still open: its work wins, this copy stops saving
        log.warning("Not saved: the data is now written by %s. Close this copy (its changes since the last save "
                    "aren't in the storage).", other)
        _state["blocked"] = other
        return None
    newer = newer_than_ours(r)
    if newer:  # e.g. GitHub's daily run saved while this laptop slept past its lease: keep that, don't save over it
        _state["blocked"] = (lease(r) or {}).get("holder") or "another copy"
        log.warning("Not saved: %s saved newer data (%s) after this copy started. Close this copy and start it again "
                    "to get it (its changes since the last save aren't in the storage).", _state["blocked"], newer)
        return None
    name = f"{PREFIX}{now:{STAMP}}{SUFFIX}"
    today = f"{now:%Y-%m-%d}"
    if not _state["squashed"]:  # a fresh process (each of Render's cold starts): when was the storage last tidied?
        _state["squashed"] = str((lease(r) or {}).get("tidied", ""))
    tidy = _state["squashed"] != today
    tar, files, listed = snapshot_parts()
    have = set(r.names())
    send = {name: lock.encrypt(tar), LEASE: _lease_bytes(),  # the last tidy's date: today's only once it's done
            LATEST_LIST: lock.encrypt(json.dumps(listed).encode())}  # the list on its own too (decision 139)
    for digest, path in files.items():
        if FILE_PREFIX + digest + FILE_SUFFIX not in have:
            send[FILE_PREFIX + digest + FILE_SUFFIX] = lock.encrypt(path.read_bytes())
    if budget.on():  # this month's free-plan counts go with the save, its own size included (decision 127)
        budget.sent(sum(len(d) for d in send.values()))
        counts = _budget_for(r)
        if counts is not None:
            send[budget.REMOTE] = _state["budget"] = counts
    old = [n for n in snapshots(r) if n != name]
    too_old = now - timedelta(days=BACKUP_KEEP)
    keep = [n for n in (old[-(SYNC_KEEP - 1):] if SYNC_KEEP > 1 else []) if _when(n) >= too_old]
    r.put(send, [n for n in old if n not in keep])
    RESTORED.write_text(name)
    _state["signature"], _state["saved"] = sig, now.isoformat(timespec="minutes")
    _state.setdefault("needs", {})[name] = set(listed.values())
    if tidy:  # once a day: files no kept snapshot needs go, then history goes
        needs, readable = set(), True
        for n in keep + [name]:
            if _state["needs"].get(n) is None:
                _state["needs"][n] = _listed_in(r, n, lock)
            readable = readable and _state["needs"][n] is not None
            needs |= _state["needs"][n] or set()
        unused = [n for n in have if n.startswith(FILE_PREFIX) and n[len(FILE_PREFIX):-len(FILE_SUFFIX)] not in needs]
        if unused and readable:
            r.put({}, unused)
        _state["needs"] = {n: _state["needs"][n] for n in keep + [name]}
        r.squash()
        _state["squashed"] = today
        r.put({LEASE: _lease_bytes()}, [])  # done: a cold start today won't tidy again (decision 134)
    size = sum(len(d) for d in send.values())
    new = sum(1 for n in send if n.startswith(FILE_PREFIX))
    log.info("Saved %s (%s KB sent, %s new file(s)) to %s", name, size // 1024, new, where_to(SYNC_REMOTE)[0])
    return name
