"""Experience calculation and location helpers."""
from datetime import date

import pytest

from app.profile import current_city, experience_claim, experience_months, experience_phrase, experience_years

REAL = {"employment": [
    {"company": "Now Co", "title": "Odoo Developer", "start": "2026-04", "end": None},
    {"company": "Old Co", "title": "Odoo Developer Intern", "start": "2025-07", "end": "2026-04"},
]}
NOV_2026 = date(2026, 11, 18)


def test_experience_as_of_november_2026_is_1_year_4_months():
    assert experience_months(REAL, NOV_2026) == 16
    assert experience_phrase(REAL, NOV_2026) == "1 year and 4 months"
    assert experience_years(REAL, NOV_2026) == 1.3


def test_claim_never_rounds_up():
    assert experience_claim(REAL, NOV_2026) == "more than 1 year"
    assert experience_claim(REAL, date(2027, 6, 1)) == "more than 1 year"  # 23 months is not 2 years
    assert experience_claim(REAL, date(2027, 7, 1)) == "2 years"


def test_overlapping_jobs_are_not_double_counted():
    overlap = {"employment": [
        {"company": "A", "title": "x", "start": "2025-07", "end": "2026-05"},
        {"company": "B", "title": "y", "start": "2026-04", "end": None},
    ]}
    assert experience_months(overlap, NOV_2026) == 16


def test_current_city_comes_from_current_working_location():
    p = {"locations": {"current_working": "Coimbatore, Tamil Nadu, India"}, "contact": {"location": "Chennai, India"}}
    assert current_city(p) == "Coimbatore"
    assert current_city({"contact": {"location": "Chennai, India"}}) == "Chennai"


def test_failed_save_keeps_the_old_profile(tmp_path, monkeypatch):
    import json as _json
    from app import profile as prof
    path = tmp_path / "master_profile.json"
    monkeypatch.setattr(prof, "PROFILE_PATH", path)
    monkeypatch.setattr(prof, "BACKUP_PATH", path.with_suffix(".json.bak"))
    good = _json.loads(prof.TEMPLATE_PATH.read_text())
    prof.save_profile(good)

    def disk_full(fd):  # the write fails half-way, after the file was opened and partly written
        raise OSError("No space left on device")
    monkeypatch.setattr(prof.os, "fsync", disk_full)
    with pytest.raises(OSError):
        prof.save_profile({**good, "name": "New Name"})
    monkeypatch.undo()
    monkeypatch.setattr(prof, "PROFILE_PATH", path)
    monkeypatch.setattr(prof, "BACKUP_PATH", path.with_suffix(".json.bak"))
    assert prof.load_profile()["name"] == good["name"]


def test_control_characters_are_removed_on_save(tmp_path, monkeypatch):
    import json as _json
    from app import profile as prof
    monkeypatch.setattr(prof, "PROFILE_PATH", tmp_path / "p.json")
    monkeypatch.setattr(prof, "BACKUP_PATH", tmp_path / "p.json.bak")
    p = _json.loads(prof.TEMPLATE_PATH.read_text())
    p["name"] = "Asha\x0bRao"
    prof.save_profile(p)
    assert prof.load_profile()["name"] == "Asha Rao"
