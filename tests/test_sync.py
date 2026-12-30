"""Keeping the online data in a storage space (app/hosted/sync.py), with a folder standing in for Hugging Face."""
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from tests.test_hosted import app  # noqa: F401  (sets up the throwaway online data folder first)
from app.hosted import gateway, jobs, store, sync

KEY = "a long random test key for the snapshots"


@pytest.fixture
def server(tmp_path, monkeypatch):
    """An empty server data folder and an empty storage folder."""
    root, storage = tmp_path / "server", tmp_path / "storage"
    root.mkdir()
    for mod in (jobs, sync):
        monkeypatch.setattr(mod, "HOSTED_ROOT", root)
        monkeypatch.setattr(mod, "STORE_PATH", root / "gateway.db")
    monkeypatch.setattr(jobs, "USERS_DIR", root / "users")
    monkeypatch.setattr(sync, "RESTORED", root / ".sync-restored")
    monkeypatch.setattr(sync, "MISSING", root / ".sync-missing.json")
    monkeypatch.setattr(sync, "RETRY_WAITS", (0, 0))
    monkeypatch.setattr(sync, "SYNC_REMOTE", f"folder:{storage}")
    monkeypatch.setattr(sync, "SYNC_KEY", KEY)
    monkeypatch.setattr(sync, "_state", {"signature": None, "squashed": ""})
    monkeypatch.setattr(sync, "SYNC_REMOTE", f"folder:{storage}")
    return root, storage


def fill(root):
    with sqlite3.connect(root / "gateway.db") as c:
        c.execute("CREATE TABLE users (email TEXT)")
        c.execute("INSERT INTO users VALUES ('asha@example.test')")
    (root / "session_secret.key").write_text("s3cret")
    data = root / "users" / "1" / "data"
    (data / "backups").mkdir(parents=True)
    (data / "lo-profile").mkdir()
    with sqlite3.connect(data / "elakku.db") as c:
        c.execute("CREATE TABLE jobs (title TEXT)")
        c.execute("INSERT INTO jobs VALUES ('Odoo Developer')")
    (data / "master_profile.json").write_text('{"name": "Asha"}')
    (data / "backups" / "old.db").write_text("older copy")
    (data / "lo-profile" / "scratch").write_text("LibreOffice")
    (root / "users" / "1" / "output").mkdir()
    (root / "users" / "1" / "output" / "cv.pdf").write_bytes(b"%PDF-1.7 Asha's CV")


def wipe(root):
    for p in sorted(root.rglob("*"), reverse=True):
        p.rmdir() if p.is_dir() else p.unlink()


def test_a_snapshot_is_locked_and_comes_back_on_an_empty_server(server):
    root, storage = server
    assert sync.restore() == "No snapshot in the storage yet: starting empty."
    fill(root)
    name = sync.save()
    stored = sorted(p.name for p in storage.iterdir() if p.name != sync.LEASE)
    assert name and sync.snapshots(sync.remote()) == [name] and len(stored) == 3  # the snapshot, the CV once, the list
    for f in stored:
        locked = (storage / f).read_bytes()
        assert b"Asha" not in locked and not locked.startswith((b"\x1f\x8b", b"%PDF"))  # neither can be read

    wipe(root)  # what Render does on every restart
    assert sync.restore().startswith("Restored 5 file(s)")
    with sqlite3.connect(root / "users" / "1" / "data" / "elakku.db") as c:
        assert c.execute("SELECT title FROM jobs").fetchall() == [("Odoo Developer",)]
    with sqlite3.connect(root / "gateway.db") as c:
        assert c.execute("SELECT email FROM users").fetchall() == [("asha@example.test",)]
    assert (root / "session_secret.key").read_text() == "s3cret"  # people stay signed in
    assert (root / "users" / "1" / "output" / "cv.pdf").read_bytes() == b"%PDF-1.7 Asha's CV"
    assert not (root / "users" / "1" / "data" / "backups").exists()
    assert not (root / "users" / "1" / "data" / "lo-profile").exists()


def test_nothing_is_saved_before_the_restore_or_when_nothing_changed(server):
    root, storage = server
    fill(root)
    assert sync.save() is None  # the start-up restore hasn't run: never replace good snapshots with this
    sync.restore()  # data already here: kept as it is
    assert (root / "users" / "1" / "data" / "master_profile.json").exists()
    sync.mark_unchanged()
    assert sync.save() is None
    (root / "users" / "1" / "data" / "master_profile.json").write_text('{"name": "Asha K"}')
    assert sync.save()
    assert sync.save() is None
    assert len(sync.snapshots(sync.remote())) == 1


def test_a_wrong_key_or_unreachable_storage_stops_the_start(server, monkeypatch):
    root, _ = server
    sync.restore()
    fill(root)
    sync.save()
    wipe(root)
    monkeypatch.setattr(sync, "SYNC_KEY", "another long random key, not the one")
    with pytest.raises(ValueError, match="locked with another key"):
        sync.restore()
    assert not (root / ".sync-restored").exists() and not (root / "gateway.db").exists()

    def down(self):
        raise OSError("storage can't be reached")
    monkeypatch.setattr(sync.FolderRemote, "names", down)
    with pytest.raises(OSError):
        sync.restore()
    assert sync.save() is None


def test_a_short_key_is_refused(server, monkeypatch):
    root, _ = server
    monkeypatch.setattr(sync, "SYNC_KEY", "short")
    with pytest.raises(ValueError, match="20 characters"):
        sync.restore()
    sync.RESTORED.touch()
    fill(root)
    with pytest.raises(ValueError, match="20 characters"):
        sync.save()


def test_only_the_newest_snapshots_are_kept_and_none_older_than_a_week(server, monkeypatch):
    root, storage = server
    monkeypatch.setattr(sync, "SYNC_KEEP", 3)
    storage.mkdir()
    now = datetime.now(timezone.utc)
    for days in (30, 10, 2, 1):
        (storage / f"{sync.PREFIX}{now - timedelta(days=days):{sync.STAMP}}{sync.SUFFIX}").write_bytes(b"old")
    (storage / "README.md").write_text("not a snapshot")
    sync.RESTORED.touch()
    fill(root)
    new = sync.save()
    left = sorted(p.name for p in storage.iterdir() if not p.name.startswith(sync.FILE_PREFIX) and p.name not in (sync.LEASE, sync.LATEST_LIST))
    assert left == sorted(["README.md", new, f"{sync.PREFIX}{now - timedelta(days=2):{sync.STAMP}}{sync.SUFFIX}",
                           f"{sync.PREFIX}{now - timedelta(days=1):{sync.STAMP}}{sync.SUFFIX}"])

    monkeypatch.setattr(sync, "SYNC_KEEP", 5)
    monkeypatch.setattr(sync, "BACKUP_KEEP", 1)  # a deleted account must leave the storage within BACKUP_KEEP days
    (root / "session_secret.key").write_text("changed")
    newer = sync.save()
    assert sorted(p.name for p in storage.iterdir() if not p.name.startswith(sync.FILE_PREFIX) and p.name not in (sync.LEASE, sync.LATEST_LIST)) \
        == sorted(["README.md", new, newer])


def test_the_server_saves_when_it_stops(app, tmp_path, monkeypatch):  # noqa: F811
    storage = tmp_path / "storage"
    monkeypatch.setattr(sync, "SYNC_REMOTE", f"folder:{storage}")
    monkeypatch.setattr(sync, "SYNC_KEY", KEY)
    monkeypatch.setattr(sync, "_state", {"signature": None, "squashed": ""})
    sync.RESTORED.touch()
    try:
        with TestClient(gateway.app):
            assert not storage.exists() or not list(storage.iterdir())
            store.create_invite("made while running")
        assert len(sync.snapshots(sync.remote())) == 1
    finally:
        sync.RESTORED.unlink(missing_ok=True)


def test_hugging_face_gets_one_commit_per_save(tmp_path, monkeypatch):
    import huggingface_hub
    calls = []

    class FakeApi:
        def __init__(self, token):
            calls.append(("token", token))

        def list_repo_files(self, repo, repo_type):
            return [".gitattributes", f"{sync.PREFIX}x{sync.SUFFIX}"]

        def hf_hub_download(self, repo, name, repo_type, local_dir):
            path = tmp_path / name
            path.write_bytes(b"locked bytes")
            return str(path)

        def create_commit(self, repo, ops, commit_message, repo_type):
            calls.append(("commit", repo, repo_type, [(type(o).__name__, o.path_in_repo) for o in ops]))

        def super_squash_history(self, repo, repo_type, commit_message):
            calls.append(("squash", repo))

    monkeypatch.setattr(huggingface_hub, "HfApi", FakeApi)
    monkeypatch.setattr(sync, "SYNC_REMOTE", "hf:asha/elakku-data")
    monkeypatch.setattr(sync, "SYNC_TOKEN", "hf_test")
    r = sync.remote()
    assert sync.snapshots(r) == [f"{sync.PREFIX}x{sync.SUFFIX}"]
    assert r.get("anything") == b"locked bytes"
    r.replace("new", b"data", ["old"])
    r.squash()
    assert calls == [("token", "hf_test"),
                     ("commit", "asha/elakku-data", "dataset", [("CommitOperationAdd", "new"), ("CommitOperationDelete", "old")]),
                     ("squash", "asha/elakku-data")]


def test_the_daily_search_starts_only_with_the_secret_and_only_once(app, monkeypatch):  # noqa: F811
    import threading
    import time
    release, runs = threading.Event(), []

    def fake_search():
        runs.append(1)
        release.wait(5)
    monkeypatch.setattr(jobs, "search_all", fake_search)
    monkeypatch.setattr(gateway, "SEARCH", {"running": False, "started": "", "finished": ""})
    c = TestClient(gateway.app)
    assert c.post("/cron/daily").status_code == 403  # no secret set on the server: always refused
    monkeypatch.setattr(gateway, "CRON_SECRET", "cron-test-secret")
    assert c.post("/cron/daily").status_code == 403
    assert c.post("/cron/daily", headers={"Authorization": "Bearer wrong"}).status_code == 403
    assert c.get("/cron/daily", headers={"Authorization": "Bearer wrong"}).status_code == 403

    ok = {"Authorization": "Bearer cron-test-secret"}
    assert c.post("/cron/daily", headers=ok).json()["running"] is True
    assert c.post("/cron/daily", headers=ok).json()["running"] is True  # already running: not started twice
    release.set()
    for _ in range(50):
        if not c.get("/cron/daily", headers=ok).json()["running"]:
            break
        time.sleep(0.1)
    status = c.get("/cron/daily", headers=ok).json()
    assert status["running"] is False and status["finished"] and runs == [1]


def test_the_very_first_account_needs_the_setup_code_from_the_log_and_becomes_admin(app, monkeypatch, caplog):  # noqa: F811
    from tests.test_hosted import PASSWORD

    def join(code, email):
        return TestClient(gateway.app).post("/signup", follow_redirects=False, data={
            "invite": code, "name": "First", "email": email, "password": PASSWORD, "confirm": PASSWORD,
            "adult": "1", "agree": "1"})
    monkeypatch.setattr(store, "users", lambda: [])  # as on a brand-new server
    with caplog.at_level("WARNING"), TestClient(gateway.app):
        pass  # starting up writes the code in the log, the one place only the person running the server can read
    code = store.setup_code()
    assert code in caplog.text and "No accounts yet" in caplog.text
    assert store.setup_code() == code  # a restart doesn't change it
    page = TestClient(gateway.app).get("/signup").text
    assert "Setup code" in page and 'name="invite"' in page and "data-show-password" in page
    r = join("", "stranger@example.test")  # someone who just found the address
    assert r.status_code == 400 and "setup code" in r.text and store.by_email("stranger@example.test") is None
    assert join(code, "first@example.test").status_code == 303
    assert store.by_email("first@example.test")["admin"] == 1
    monkeypatch.undo()  # now there are accounts: everyone else needs an invite
    assert 'name="invite"' in TestClient(gateway.app).get("/signup").text
    assert join("", "second@example.test").status_code == 400
    assert store.by_email("second@example.test") is None
    assert "data-show-password" in TestClient(gateway.app).get("/login").text


def test_a_laptop_backup_can_be_uploaded_on_the_account_page(app):  # noqa: F811
    import io
    import tarfile
    from tests.test_hosted import PASSWORD, signup
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), "mover@example.test")
    assert "Bring in your laptop data" in c.get("/account").text
    assert c.get("/jobs").status_code == 200  # starts the workspace, which makes its database
    uid = store.by_email("mover@example.test")["id"]
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:  # shaped like ./backup.sh's file
        tar.add(jobs.USERS_DIR / str(uid) / "data" / "elakku.db", arcname="data/elakku.db")
        info = tarfile.TarInfo("output/acme/cv.md")
        info.size = 2
        tar.addfile(info, io.BytesIO(b"CV"))

    def upload(data, password=PASSWORD, origin="http://testserver"):
        return c.post("/account/import", files={"file": ("elakku-backup.tar.gz", data)}, data={"password": password},
                      headers={"Origin": origin}, follow_redirects=False)
    assert upload(buf.getvalue(), origin="https://evil.example").status_code == 403
    r = upload(buf.getvalue(), password="wrong password")
    assert "error=" in r.headers["location"]
    r = upload(b"not a backup")
    assert "error=" in r.headers["location"] and "backup.sh" in r.headers["location"].replace("%2F", "/")
    r = upload(buf.getvalue())
    assert "msg=Brought%20in%202%20file" in r.headers["location"]
    assert (jobs.USERS_DIR / str(uid) / "output" / "acme" / "cv.md").read_text() == "CV"
    assert c.get("/jobs").status_code == 200  # the workspace reopens with the new database


def test_only_the_profile_can_be_brought_in_from_the_laptop(app):  # noqa: F811
    import json
    from tests.test_hosted import PASSWORD, signup
    from tests.test_resume import PROFILE
    c = TestClient(gateway.app)
    signup(c, store.create_invite(), "profile@example.test")
    uid = store.by_email("profile@example.test")["id"]
    assert "Bring in my profile" in c.get("/account").text
    assert c.get("/jobs").status_code == 200

    def upload(data, password=PASSWORD, origin="http://testserver"):
        return c.post("/account/import-profile", files={"file": ("master_profile.json", data)},
                      data={"password": password}, headers={"Origin": origin}, follow_redirects=False)
    good = json.dumps({**PROFILE, "current_designation": "Odoo Techno-Functional Consultant"}).encode()
    assert upload(good, origin="https://evil.example").status_code == 403
    assert "error=" in upload(good, password="wrong password").headers["location"]
    assert "isn%27t%20a%20profile" in upload(b"not json").headers["location"]
    assert "missing" in upload(b'{"name": "X"}').headers["location"]
    r = upload(good)
    assert "msg=Your%20profile%20is%20updated" in r.headers["location"]
    saved = jobs.USERS_DIR / str(uid) / "data" / "master_profile.json"
    assert json.loads(saved.read_text())["current_designation"] == "Odoo Techno-Functional Consultant"
    assert saved.with_suffix(".json.bak").exists()  # the profile it had is kept aside
    assert c.get("/jobs").status_code == 200  # jobs are still there; the workspace reopens


def test_the_online_copy_can_be_downloaded_and_unlocked_on_the_laptop(monkeypatch, tmp_path):
    import io
    import tarfile
    from pathlib import Path
    from app import online_copy
    key = "a-long-lock-key-for-the-test-123"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:  # shaped like the server's snapshot
        for name, body in (("jobpilot/users/1/data/master_profile.json", b"{}"), ("../escape.txt", b"no")):
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    monkeypatch.setattr(sync, "SYNC_KEY", key)
    locked = sync._fernet().encrypt(buf.getvalue())  # locked exactly as the server locks it
    names = ["README.md", "snapshot-20261127-080000-000001.tar.gz.locked", "snapshot-20261128-080000-000001.tar.gz.locked"]

    class FakeApi:
        def __init__(self, token=None):
            assert token == "hf_token"

        def list_repo_files(self, repo, repo_type):
            assert (repo, repo_type) == ("me/elakku-data", "dataset")
            return names

        def hf_hub_download(self, repo, name, repo_type, local_dir):
            assert name == names[-1]  # the newest
            (Path(local_dir) / name).write_bytes(locked)
            return str(Path(local_dir) / name)
    import huggingface_hub
    monkeypatch.setattr(huggingface_hub, "HfApi", FakeApi)
    folder, n = online_copy.download("me/elakku-data", "hf_token", key, tmp_path)
    assert n == 1 and folder.name == "20261128-080000-000001"
    assert (folder / "users" / "1" / "data" / "master_profile.json").read_bytes() == b"{}"
    assert not (tmp_path / "escape.txt").exists()
    with pytest.raises(ValueError, match="doesn't open"):
        online_copy.download("me/elakku-data", "hf_token", "another-long-key-that-is-wrong", tmp_path)
    with pytest.raises(ValueError, match="no saved copy"):
        online_copy.newest(["README.md"])


def test_cvs_are_sent_once_and_each_save_sends_only_what_changed(server, monkeypatch):
    """Render's free plan allows 5 GB of outbound traffic a month: a CV must not travel again with every save."""
    root, storage = server
    sync.restore()
    fill(root)
    sync.save()
    sent = []
    real_put = sync.FolderRemote.put
    monkeypatch.setattr(sync.FolderRemote, "put", lambda self, files, delete: (
        sent.append(sorted(n for n in files if n not in (sync.LEASE, sync.LATEST_LIST))), real_put(self, files, delete)))
    (root / "users" / "1" / "data" / "master_profile.json").write_text('{"name": "Asha K"}')
    sync.save()
    assert len(sent) == 1 and len(sent[0]) == 1 and sent[0][0].startswith(sync.PREFIX)  # the snapshot alone
    (root / "users" / "1" / "output" / "cv2.pdf").write_bytes(b"%PDF-1.7 a second CV")
    sync.save()
    assert len(sent[-1]) == 2  # the snapshot and the one new CV
    wipe(root)
    assert sync.restore().startswith("Restored 6 file(s)")
    assert (root / "users" / "1" / "output" / "cv2.pdf").read_bytes() == b"%PDF-1.7 a second CV"


def test_an_imports_old_copies_travel_once_and_come_back(server, monkeypatch):
    """Decision 124: on 30 Dec six before-import-<date>/ folders, never changed again, were half of every 2.6 MB save."""
    root, storage = server
    sync.restore()
    fill(root)
    old = root / "users" / "1" / "before-import-20261126-173522"
    (old / "data").mkdir(parents=True)
    (old / "output").mkdir()
    with sqlite3.connect(old / "data" / "elakku.db") as c:  # a database: its staged copy is rewritten by SQLite
        c.execute("CREATE TABLE jobs (title TEXT)")
        c.execute("INSERT INTO jobs VALUES ('Old job')")
    (old / "data" / "master_profile.json").write_text('{"name": "Asha, before"}')
    (old / "output" / "cv.md").write_text("# Asha's old CV")
    sync.save()
    sent = []
    real_put = sync.FolderRemote.put
    monkeypatch.setattr(sync.FolderRemote, "put", lambda self, files, delete: (
        sent.append(sorted(n for n in files if n not in (sync.LEASE, sync.LATEST_LIST))), real_put(self, files, delete)))
    (root / "users" / "1" / "data" / "master_profile.json").write_text('{"name": "Asha K"}')
    sync.save()
    assert len(sent) == 1 and len(sent[0]) == 1 and sent[0][0].startswith(sync.PREFIX)  # the snapshot alone
    _, files, listed = sync.snapshot_parts()
    assert {r for r in listed if "before-import" in r} == {
        "users/1/before-import-20261126-173522/data/elakku.db", "users/1/before-import-20261126-173522/data/master_profile.json",
        "users/1/before-import-20261126-173522/output/cv.md"}
    assert "users/1/data/master_profile.json" not in listed  # the account's own data stays in every snapshot
    wipe(root)
    sync.restore()
    assert (old / "output" / "cv.md").read_text() == "# Asha's old CV"
    with sqlite3.connect(old / "data" / "elakku.db") as c:
        assert c.execute("SELECT title FROM jobs").fetchall() == [("Old job",)]


def test_a_file_stored_once_is_fetched_once_however_often_it_is_listed(server, monkeypatch):
    """Decision 126: on 30 Dec 1218 listed files were 637 stored ones; each cold start on Render fetched 581 twice."""
    root, storage = server
    sync.restore()
    fill(root)
    for folder in ("before-import-20261126-173522", "before-import-20261126-173524"):
        (root / "users" / "1" / folder / "output").mkdir(parents=True)
        (root / "users" / "1" / folder / "output" / "cv.pdf").write_bytes(b"%PDF-1.7 Asha's CV")  # the same CV again
    sync.save()
    wipe(root)
    asked = []
    real_get = sync.FolderRemote.get
    monkeypatch.setattr(sync.FolderRemote, "get", lambda self, name: (asked.append(name), real_get(self, name))[1])
    assert sync.restore().startswith("Restored 7 file(s)")
    assert len([n for n in asked if n.startswith(sync.FILE_PREFIX)]) == 1  # three places, one fetch
    for folder in ("output", "before-import-20261126-173522/output", "before-import-20261126-173524/output"):
        assert (root / "users" / "1" / folder / "cv.pdf").read_bytes() == b"%PDF-1.7 Asha's CV"


def test_a_save_counts_in_the_free_plans_traffic_on_render(server, monkeypatch):
    from app.hosted import budget
    root, storage = server
    monkeypatch.setattr(budget, "_mem", {})
    monkeypatch.setattr(budget, "PATH", root / "budget.json")
    sync.restore()
    fill(root)
    monkeypatch.delenv("RENDER", raising=False)
    monkeypatch.delenv("ELAKKU_BUDGET", raising=False)
    sync.save()
    assert budget._state()["bytes"] == 0  # counted only on Render
    monkeypatch.setenv("RENDER", "true")
    (root / "users" / "1" / "data" / "master_profile.json").write_text('{"name": "Asha K"}')
    sync.save()
    newest = max((p for p in storage.iterdir() if p.name.startswith(sync.PREFIX)), key=lambda p: p.name)
    assert budget._state()["bytes"] >= newest.stat().st_size


def test_the_weekly_exports_date_survives_a_restart(server):
    """Decision 127: training.json wasn't saved, so every start ran the "weekly" training export again."""
    root, storage = server
    sync.restore()
    fill(root)
    (root / "training.json").write_text('{"at": 1798600000}')
    sync.save()
    wipe(root)
    sync.restore()
    assert (root / "training.json").read_text() == '{"at": 1798600000}'
    sync.mark_unchanged()
    (root / "training.json").write_text('{"at": 1799200000}')  # a week later
    assert sync.save()  # its change is saved


@pytest.fixture
def render_budget(server, monkeypatch):
    from app.hosted import budget
    root, storage = server
    monkeypatch.setattr(budget, "_mem", {})
    monkeypatch.setattr(budget, "PATH", root / "budget.json")
    monkeypatch.setenv("RENDER", "true")
    return budget


def test_the_free_plans_counts_survive_renders_empty_disk(server, render_budget, monkeypatch):
    """Decision 127: Render starts each wake-up on an empty disk, so each cold start began the month's count at zero
    and the slow-down at 70% could never fire."""
    budget, (root, storage) = render_budget, server
    sync.restore()
    fill(root)
    budget.tick(90)
    budget.sent(3_000_000_000)
    sync.save()
    assert (storage / budget.REMOTE).exists()
    assert not sync.keep_budget()  # the save carried them: nothing more to write on shutdown
    wipe(root)
    monkeypatch.setattr(budget, "_mem", {})  # a fresh container
    sync.restore()
    u = budget.usage()
    assert u["hours"] == 1.5 and u["gb"] >= 3.0 and u["level"] >= 0.6
    sync.mark_unchanged()
    budget.tick(20)
    budget.save()  # written every 5 minutes: on its own it makes no new snapshot
    assert sync.save() is None
    assert sync.keep_budget() and not sync.keep_budget()  # on shutdown, once, only when it changed
    monkeypatch.setattr(budget, "_mem", {})
    budget.PATH.unlink()
    budget.adopt((storage / budget.REMOTE).read_bytes())
    assert budget.usage()["hours"] == round(110 / 60, 1)


def test_last_months_counts_are_not_brought_back_and_a_laptop_never_writes_them(server, render_budget, monkeypatch):
    import json
    budget, (root, storage) = render_budget, server
    budget.adopt(json.dumps({"month": "2026-11", "minutes": 40000, "bytes": 4_900_000_000, "warned": True}).encode())
    assert budget.usage()["hours"] == 0 and not budget.usage()["warned"]
    budget.adopt(b"not json")
    monkeypatch.delenv("RENDER")
    sync.restore()
    fill(root)
    sync.save()
    assert not (storage / budget.REMOTE).exists() and not sync.keep_budget()


def test_stored_files_no_snapshot_needs_are_removed_once_a_day(server, monkeypatch):
    root, storage = server
    sync.restore()
    fill(root)
    sync.save()
    (root / "users" / "1" / "output" / "cv.pdf").unlink()  # the account deleted that CV
    (root / "session_secret.key").write_text("changed")
    monkeypatch.setattr(sync, "SYNC_KEEP", 1)
    sync._state["squashed"] = "2026-12-01"  # a new day
    sync.save()
    assert not [p for p in storage.iterdir() if p.name.startswith(sync.FILE_PREFIX)]


def test_a_fresh_process_tidies_the_storage_only_once_a_day(server, monkeypatch):
    """Decision 128: the clean-up's day was only in memory, so each of Render's cold starts would tidy again (up to 4
    kept snapshots fetched and a history squash, some 20 times a day)."""
    root, storage = server
    sync.restore()
    fill(root)
    squashed, read = [], []
    monkeypatch.setattr(sync.FolderRemote, "squash", lambda self: squashed.append(1))
    real = sync._listed_in
    monkeypatch.setattr(sync, "_listed_in", lambda r, n, lock: (read.append(n), real(r, n, lock))[1])
    sync.save()
    assert len(squashed) == 1  # the day's first save tidies
    monkeypatch.setattr(sync, "_state", {"signature": None, "squashed": ""})  # a cold start, the same day
    (root / "users" / "1" / "data" / "master_profile.json").write_text('{"name": "Asha K"}')
    sync.save()
    assert len(squashed) == 1 and read == []  # the lease said it was done today
    sync._state["squashed"] = "2026-12-01"  # the next day
    (root / "users" / "1" / "data" / "master_profile.json").write_text('{"name": "Asha Rao"}')
    sync.save()
    assert len(squashed) == 2


def test_a_mail_check_with_nothing_new_makes_no_save(server):
    """Decision 129: Gmail's last_sync, rewritten on every replies check, made a 1.35 MB save each time."""
    import json
    root, storage = server
    sync.restore()
    fill(root)
    conn = root / "users" / "1" / "data" / "connections.json"
    conn.write_text(json.dumps({"gmail": {"email": "asha@example.test", "last_sync": "2026-12-30T11:04:49"},
                                "telegram": {"offset": 7}}))
    sync.save()
    conn.write_text(json.dumps({"gmail": {"email": "asha@example.test", "last_sync": "2026-12-30T12:04:49"},
                                "telegram": {"offset": 7}}))
    assert sync.save() is None  # only the check's time changed
    conn.write_text(json.dumps({"gmail": {"email": "asha@example.test", "last_sync": "2026-12-30T13:04:49",
                                          "last_result": {"emails": 1}}, "telegram": {"offset": 7}}))
    assert sync.save()  # something found: saved, with the newest last_sync
    wipe(root)
    sync.restore()
    assert json.loads(conn.read_text())["gmail"]["last_sync"] == "2026-12-30T13:04:49"
    sync.mark_unchanged()
    conn.write_text("not json any more")
    assert sync.save()  # unreadable: counted by size and time, as before


def test_a_save_lists_the_storage_once(server, monkeypatch):
    """Decision 131: a save asked for the storage's file list about five times (25-33 s on the laptop copy), and
    Render kills a stopping server 30 s after asking it to stop."""
    root, storage = server
    monkeypatch.setattr(sync, "HOLDER", "laptop")  # the copy with the most checks before saving
    sync.restore()
    fill(root)
    assert sync.save()
    listed = []
    real = sync.FolderRemote.names
    monkeypatch.setattr(sync.FolderRemote, "names", lambda self: (listed.append(1), real(self))[1])
    (root / "users" / "1" / "data" / "master_profile.json").write_text('{"name": "Asha K"}')
    assert sync.save()
    assert len(listed) == 1


def test_a_cv_that_fails_to_come_back_stays_stored_and_returns_later(server, monkeypatch):
    """Decision 134 (independent review): a stored file whose download failed at restore dropped out of the next
    snapshots, and the daily tidy then deleted its stored copy: the CV was gone for good."""
    root, storage = server
    sync.restore()
    fill(root)
    sync.save()
    (blob,) = [p.name for p in storage.iterdir() if p.name.startswith(sync.FILE_PREFIX)]
    wipe(root)
    real_get = sync.FolderRemote.get

    def refused(self, name):
        if name == blob:
            raise OSError("429 Too Many Requests")
        return real_get(self, name)
    monkeypatch.setattr(sync.FolderRemote, "get", refused)
    assert "1 file(s) couldn't be found" in sync.restore()
    assert not (root / "users" / "1" / "output" / "cv.pdf").exists() and sync.MISSING.exists()
    monkeypatch.setattr(sync.FolderRemote, "get", real_get)
    monkeypatch.setattr(sync, "SYNC_KEEP", 2)
    for day in range(1, 7):  # six days of saves, each with the daily tidy
        sync._state["squashed"] = f"2026-12-0{day}"
        (root / "users" / "1" / "data" / "master_profile.json").write_text(f'{{"name": "Asha {day}"}}')
        assert sync.save()
    assert (storage / blob).exists()  # still stored
    wipe(root)
    sync.restore()  # a later start: it comes back
    assert (root / "users" / "1" / "output" / "cv.pdf").read_bytes() == b"%PDF-1.7 Asha's CV"
    assert not sync.MISSING.exists()


def test_a_download_that_fails_once_is_tried_again(server, monkeypatch):
    root, storage = server
    sync.restore()
    fill(root)
    sync.save()
    wipe(root)
    real_get, tries = sync.FolderRemote.get, []

    def once(self, name):
        if name.startswith(sync.FILE_PREFIX) and not tries:
            tries.append(name)
            raise OSError("timed out")
        return real_get(self, name)
    monkeypatch.setattr(sync.FolderRemote, "get", once)
    assert "couldn't" not in sync.restore() and tries
    assert (root / "users" / "1" / "output" / "cv.pdf").exists() and not sync.MISSING.exists()


def test_a_failed_budget_read_never_lowers_the_stored_counts(server, render_budget, monkeypatch):
    """Decision 134: a failed read of budget.json at restore let the process count from zero and lower the stored
    counts with its first write, so the slow-down near the limit might never start."""
    import json
    budget, (root, storage) = render_budget, server
    sync.restore()
    fill(root)
    budget.tick(600)
    sync.save()
    wipe(root)
    monkeypatch.setattr(budget, "_mem", {})
    monkeypatch.setattr(sync, "_state", {"signature": None, "squashed": ""})  # a fresh container
    real_get = sync.FolderRemote.get

    def no_counts(self, name):
        if name == budget.REMOTE:
            raise OSError("timed out")
        return real_get(self, name)
    monkeypatch.setattr(sync.FolderRemote, "get", no_counts)
    sync.restore()
    budget.tick(1)
    assert not sync.keep_budget()  # still unreadable: nothing written
    assert json.loads((storage / budget.REMOTE).read_text())["minutes"] == 600
    monkeypatch.setattr(sync.FolderRemote, "get", real_get)
    assert sync.keep_budget()  # readable again: merged, the larger kept
    assert json.loads((storage / budget.REMOTE).read_text())["minutes"] >= 600


def test_a_tidy_that_fails_is_tried_again(server, monkeypatch):
    """Decision 134: the lease said "tidied today" before the tidy ran, so one cut off wasn't tried again that day."""
    root, storage = server
    sync.restore()
    fill(root)
    calls = []

    def cut_off(self):
        calls.append("cut off")
        raise OSError("killed")
    monkeypatch.setattr(sync.FolderRemote, "squash", cut_off)
    with pytest.raises(OSError):
        sync.save()
    assert (storage / sync.LEASE).exists() and sync.lease()["tidied"] == ""  # the snapshot is saved, the tidy isn't done
    monkeypatch.setattr(sync, "_state", {"signature": None, "squashed": ""})  # a cold start, the same day
    monkeypatch.setattr(sync.FolderRemote, "squash", lambda self: calls.append("done"))
    (root / "users" / "1" / "data" / "master_profile.json").write_text('{"name": "Asha K"}')
    assert sync.save()
    assert calls == ["cut off", "done"] and sync.lease()["tidied"] == sync._state["squashed"] != ""


def _as_the_old_code_on_render(root, storage, saves=6):
    """What the code Render still runs when it's resumed on 1 Jan 2027 does (git 1295e8d^, before decision 30): it
    unpacks the newest snapshot but never fetches the stored files, then saves every 5 minutes a snapshot of the folder
    with no list of stored files, keeping the newest 5 (so ours are pruned)."""
    import io
    import tarfile
    import tempfile
    from datetime import timedelta
    from pathlib import Path
    lock = sync._fernet()
    newest = sorted(p.name for p in storage.iterdir() if p.name.startswith(sync.PREFIX))[-1]
    wipe(root)
    with tarfile.open(fileobj=io.BytesIO(lock.decrypt((storage / newest).read_bytes())), mode="r:gz") as tar:
        for m in tar.getmembers():
            if m.isfile() and Path(m.name).parts[1:] != (sync.MANIFEST,):
                out = root.joinpath(*Path(m.name).parts[1:])
                out.parent.mkdir(parents=True, exist_ok=True)
                out.write_bytes(tar.extractfile(m).read())
    when = sync._when(newest)
    for i in range(1, saves + 1):
        with sqlite3.connect(root / "users" / "1" / "data" / "elakku.db") as c:  # it re-scores, people tap Approve
            c.execute("INSERT INTO jobs VALUES (?)", (f"Job seen by the old code {i}",))
        buf = io.BytesIO()
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp) / "elakku"
            jobs.stage_all(stage)
            with tarfile.open(fileobj=buf, mode="w:gz") as tar:
                tar.add(stage, arcname="elakku")
        name = f"{sync.PREFIX}{when + timedelta(minutes=5 * i):{sync.STAMP}}{sync.SUFFIX}"
        (storage / name).write_bytes(lock.encrypt(buf.getvalue()))
        for old in sorted(p.name for p in storage.iterdir() if p.name.startswith(sync.PREFIX))[:-5]:
            (storage / old).unlink()


def test_the_old_render_code_on_1_january_cant_lose_the_stored_cvs(server, monkeypatch):
    """Decision 139: Resume on 1 Jan starts the code Render had before 22 Dec. Its snapshots have no list of stored
    files and push ours out within about 25 minutes; the new code then restored no CVs, and its daily tidy read "no
    list" as "needs nothing" and would have deleted every stored CV."""
    root, storage = server
    sync.restore()
    fill(root)
    sync.save()
    (blob,) = [p.name for p in storage.iterdir() if p.name.startswith(sync.FILE_PREFIX)]
    assert (storage / sync.LATEST_LIST).exists()
    _as_the_old_code_on_render(root, storage)
    assert all(sync._listed_in(sync.remote(), n, sync._fernet()) is None for n in sync.snapshots(sync.remote()))
    wipe(root)  # Manual Deploy: the new code starts on an empty disk
    monkeypatch.setattr(sync, "_state", {"signature": None, "squashed": ""})
    sync.restore()
    assert (root / "users" / "1" / "output" / "cv.pdf").read_bytes() == b"%PDF-1.7 Asha's CV"  # the CV is back
    with sqlite3.connect(root / "users" / "1" / "data" / "elakku.db") as c:  # and the old code's last changes too
        assert ("Job seen by the old code 6",) in c.execute("SELECT title FROM jobs").fetchall()
    sync._state["squashed"] = "2026-12-01"  # the day's first save tidies
    (root / "users" / "1" / "data" / "master_profile.json").write_text('{"name": "Asha K"}')
    assert sync.save()
    assert (storage / blob).exists()  # nothing removed while snapshots without a list are kept
    _, _, listed = sync.snapshot_parts()
    assert "users/1/output/cv.pdf" in listed  # our next snapshots list it again


def test_logs_and_the_laptops_last_visit_dont_make_new_snapshots(server):
    root, storage = server
    sync.restore()
    fill(root)
    sync.save()
    (root / "users" / "1" / "logs").mkdir()
    (root / "users" / "1" / "logs" / "elakku.log").write_text("a request")
    (root / "users" / "1" / "data" / "worker_seen.txt").write_text("2026-12-22T10:00")
    assert sync.save() is None


def test_the_github_fallback_searches_only_the_owner_by_default(app, monkeypatch):  # noqa: F811
    from types import SimpleNamespace
    from app.hosted import jobs
    from app.hosted.workspaces import home
    ran = []
    for u in store.users():
        (home(u["id"]) / "data").mkdir(parents=True, exist_ok=True)
        (home(u["id"]) / "data" / "master_profile.json").write_text("{}")
    monkeypatch.setattr(jobs.subprocess, "run", lambda cmd, **k: ran.append(int(k["env"]["ELAKKU_UID"]))
                        or SimpleNamespace(stdout="", stderr="", returncode=0))
    jobs.search_all(only_admins=True)
    admins = [u["id"] for u in store.users() if u["admin"]]
    assert admins and ran == admins
    ran.clear()
    jobs.search_all()
    assert ran == [u["id"] for u in store.users()]


def test_the_storage_address_can_be_pasted_in_several_forms():
    for pasted in ("hf:asha/elakku-data", " hf:asha/elakku-data\n", '"hf:asha/elakku-data"', "asha/elakku-data",
                   "https://huggingface.co/datasets/asha/elakku-data", "huggingface.co/datasets/asha/elakku-data/tree/main"):
        assert sync.where_to(pasted) == ("hf", "asha/elakku-data"), pasted
    assert sync.where_to("folder:/srv/copies") == ("folder", "/srv/copies")
    assert sync.where_to("nonsense") == ("", "")


def test_the_laptops_download_brings_the_cvs_stored_apart(monkeypatch, tmp_path):
    import hashlib
    import io
    import json as _json
    import tarfile
    from pathlib import Path
    from app import online_copy
    key = "a-long-lock-key-for-the-test-123"
    monkeypatch.setattr(sync, "SYNC_KEY", key)
    cv = b"%PDF-1.4 the CV"
    digest = hashlib.sha256(cv).hexdigest()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        for name, body in (("elakku/users/1/data/master_profile.json", b"{}"),
                           ("elakku/files.json", _json.dumps({"users/1/output/cv.pdf": digest, "../x": digest}).encode())):
            info = tarfile.TarInfo(name)
            info.size = len(body)
            tar.addfile(info, io.BytesIO(body))
    stored = {"snapshot-20261222-080000-000001.tar.gz.locked": sync._fernet().encrypt(buf.getvalue()),
              f"file-{digest}.locked": sync._fernet().encrypt(cv)}

    class FakeApi:
        def __init__(self, token=None):
            pass

        def list_repo_files(self, repo, repo_type):
            return list(stored)

        def hf_hub_download(self, repo, name, repo_type, local_dir):
            (Path(local_dir) / name).write_bytes(stored[name])
            return str(Path(local_dir) / name)
    import huggingface_hub
    monkeypatch.setattr(huggingface_hub, "HfApi", FakeApi)
    folder, n = online_copy.download("me/elakku-data", "", key, tmp_path)
    assert n == 2 and (folder / "users" / "1" / "output" / "cv.pdf").read_bytes() == cv
    assert not (folder / "files.json").exists() and not (tmp_path / "x").exists()


def test_only_one_copy_writes_the_data_at_a_time(server, monkeypatch):
    """Render, GitHub's daily run and the laptop copy (./online-here.sh) take turns, with lease.json."""
    root, storage = server
    sync.restore()
    fill(root)
    monkeypatch.setattr(sync, "HOLDER", "laptop")
    assert sync.held_by_other() == "" and sync.save()  # nobody else: the laptop copy saves, and holds the lease
    assert sync.lease()["holder"] == "laptop"
    monkeypatch.setattr(sync, "HOLDER", "github")
    assert sync.held_by_other() == "laptop"  # GitHub's daily run leaves the search to the open laptop copy
    (root / "users" / "1" / "data" / "master_profile.json").write_text('{"name": "changed"}')
    assert sync.save() is None
    monkeypatch.setattr(sync, "HOLDER", sync.MAIN)  # the server is back: it always takes over
    assert sync.held_by_other() == "" and sync.save() and sync.lease()["holder"] == sync.MAIN
    monkeypatch.setattr(sync, "HOLDER", "laptop")
    sync._state.pop("blocked", None)  # each copy is its own process
    (root / "users" / "1" / "data" / "master_profile.json").write_text('{"name": "changed again"}')
    assert sync.save() is None and sync._state.get("blocked") == sync.MAIN  # the laptop copy stops saving
    sync.give_up_lease()
    assert sync.lease()["holder"] == sync.MAIN  # not the laptop's to give up
    monkeypatch.setattr(sync, "HOLDER", sync.MAIN)
    sync.give_up_lease()
    monkeypatch.setattr(sync, "HOLDER", "github")
    assert sync.held_by_other() == ""  # given up: free for the next copy
    wipe(root)


def test_a_copy_that_slept_past_its_lease_never_saves_over_newer_work(server, monkeypatch):
    """The laptop copy sleeps; its lease runs out; GitHub's daily run restores, searches and saves. When the laptop
    wakes, it must not write its older data over that: it stops saving until it's started again."""
    root, storage = server
    sync.restore()
    fill(root)
    monkeypatch.setattr(sync, "HOLDER", "laptop")
    assert sync.save()
    ours = sync.RESTORED.read_text()
    assert ours.startswith(sync.PREFIX)  # what this copy last saved
    sync.give_up_lease()  # (as if it ran out while the laptop slept)
    newer = sync.PREFIX + "29991231-000000-000000" + sync.SUFFIX  # GitHub's save, made elsewhere
    sync.remote().put({newer: sync.remote().get(ours)}, [])
    (root / "users" / "1" / "data" / "master_profile.json").write_text('{"name": "after waking"}')
    assert sync.newer_than_ours(sync.remote()) == newer
    assert sync.check_taken_over()  # noticed even without a change to save
    sync._state.pop("blocked", None)
    assert sync.save() is None and sync.blocked()
    assert sync.snapshots(sync.remote())[-1] == newer  # GitHub's work is still the newest
    sync._state.pop("blocked", None)
    monkeypatch.setattr(sync, "HOLDER", sync.MAIN)
    assert sync.newer_than_ours(sync.remote()) == ""  # the main server never waits
    wipe(root)


def test_the_takeover_check_never_mistakes_this_copys_own_save_in_progress(server, monkeypatch):
    """28 Dec: the laptop copy's check ran while its own new snapshot was uploading (already listed in the storage,
    not yet noted as its own), took it for another copy's newer data, stopped saving and restarted itself. The check
    now waits its turn: while a save runs it doesn't look, and after the save the snapshot is this copy's own."""
    root, _ = server
    sync.restore()
    fill(root)
    monkeypatch.setattr(sync, "HOLDER", "laptop")
    assert sync.save()
    (root / "users" / "1" / "data" / "master_profile.json").write_text('{"name": "after the search"}')
    seen = {}
    real_remote = sync.remote

    class Uploading:  # the storage, with the check from the other thread arriving mid-upload
        def __init__(self):
            self.r = real_remote()

        def __getattr__(self, name):
            return getattr(self.r, name)

        def put(self, send, delete):
            self.r.put(send, delete)  # the new snapshot is listed from here on...
            seen["check"] = sync.check_taken_over()  # ...before RESTORED says it's ours
    monkeypatch.setattr(sync, "remote", Uploading)
    name = sync.save()
    assert name and seen["check"] == "" and not sync.blocked()
    assert sync.RESTORED.read_text() == name and sync.check_taken_over() == ""
    wipe(root)
