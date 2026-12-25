"""One backup file of data/ and output/, and restoring it somewhere else."""
import sqlite3
import tarfile

import pytest

from app import backup


@pytest.fixture
def folders(tmp_path, monkeypatch):
    data, output = tmp_path / "data", tmp_path / "output"
    (data / "backups" / "20261119-100001").mkdir(parents=True)
    (data / "lo-profile").mkdir()
    (data / "source_cvs").mkdir()
    (output / "jobs" / "1-acme").mkdir(parents=True)
    con = sqlite3.connect(data / "elakku.db")
    con.execute("CREATE TABLE jobs (id INTEGER, title TEXT)")
    con.execute("INSERT INTO jobs VALUES (1, 'Odoo Developer')")
    con.commit()
    (data / "master_profile.json").write_text('{"name": "Test Person"}')
    (data / "auth.json").write_text("{}")
    (data / "source_cvs" / "cv.pdf").write_bytes(b"%PDF-1.4")
    (data / "backups" / "20261119-100001" / "elakku.db").write_bytes(b"old copy")
    (data / "lo-profile" / "scratch").write_text("x")
    (output / "jobs" / "1-acme" / "cv.pdf").write_bytes(b"%PDF-1.4 tailored")
    for name, value in (("DATA_DIR", data), ("OUTPUT_DIR", output), ("DB_PATH", data / "elakku.db"),
                        ("PROFILE_PATH", data / "master_profile.json"), ("BACKUP_DIR", data / "backups"),
                        ("SKIP", (data / "backups", data / "lo-profile"))):
        monkeypatch.setattr(backup, name, value)
    yield con, tmp_path
    con.close()


def test_backup_file_has_everything_not_in_git(folders):
    con, tmp = folders
    con.execute("INSERT INTO jobs VALUES (2, 'not committed yet')")  # Elakku is in the middle of a change
    f = backup.backup_file(tmp / "usb")
    assert f.name.startswith("elakku-backup-") and f.name.endswith(".tar.gz")
    assert oct(f.stat().st_mode)[-3:] == "600" and not list((tmp / "usb").glob("*.part"))
    names = set(tarfile.open(f).getnames())
    assert {"data/elakku.db", "data/master_profile.json", "data/auth.json", "data/source_cvs/cv.pdf",
            "output/jobs/1-acme/cv.pdf"} <= names
    assert not any(n.startswith(("data/backups", "data/lo-profile")) for n in names)


def test_restore_into_another_folder(folders):
    con, tmp = folders
    f = backup.backup_file(tmp / "usb")
    restored = tmp / "restored"
    restored.mkdir()
    with tarfile.open(f) as tar:
        tar.extractall(restored, filter="data")
    rows = sqlite3.connect(restored / "data" / "elakku.db").execute("SELECT title FROM jobs").fetchall()
    assert rows == [("Odoo Developer",)]
    assert (restored / "data" / "master_profile.json").read_text() == '{"name": "Test Person"}'
    assert (restored / "output" / "jobs" / "1-acme" / "cv.pdf").read_bytes() == b"%PDF-1.4 tailored"


def test_backup_inside_data_doesnt_include_itself(folders):
    _, tmp = folders
    first = backup.backup_file(tmp / "data" / "mine")
    second = backup.backup_file(tmp / "data" / "mine")
    assert not any("mine" in n for n in tarfile.open(second).getnames()) and first.exists()
