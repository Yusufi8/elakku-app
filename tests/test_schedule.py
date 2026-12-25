"""Daily schedule: run once a day from 08:00, catch up after the laptop was off, stop after repeated failures."""
from datetime import datetime
from types import SimpleNamespace

from app.discover import MAX_ATTEMPTS_PER_DAY, is_due


def run(when, status="done", trigger="schedule"):
    return SimpleNamespace(started_at=when, status=status, trigger=trigger)


DAY = datetime(2026, 11, 19)


def test_not_before_start_hour():
    assert is_due(DAY.replace(hour=7, minute=59), [])[0] is False


def test_due_in_the_morning_with_no_run_today():
    yesterday = run(datetime(2026, 11, 18, 8, 0))
    assert is_due(DAY.replace(hour=8), [yesterday])[0] is True


def test_catches_up_later_in_the_day_when_laptop_was_off():
    assert is_due(DAY.replace(hour=15), [run(datetime(2026, 11, 18, 9, 0))])[0] is True


def test_only_once_a_day():
    assert is_due(DAY.replace(hour=10), [run(DAY.replace(hour=8))])[0] is False


def test_a_manual_search_today_counts():
    assert is_due(DAY.replace(hour=10), [run(DAY.replace(hour=9), trigger="manual")])[0] is False


def test_alert_imports_do_not_count_as_todays_search():
    assert is_due(DAY.replace(hour=10), [run(DAY.replace(hour=9), trigger="alert")])[0] is True


def test_retries_after_a_failure_but_not_forever():
    failed = [run(DAY.replace(hour=8 + i), status="failed") for i in range(MAX_ATTEMPTS_PER_DAY - 1)]
    assert is_due(DAY.replace(hour=12), failed)[0] is True
    failed.append(run(DAY.replace(hour=11), status="failed"))
    due, why = is_due(DAY.replace(hour=12), failed)
    assert due is False and "tomorrow" in why


def test_custom_start_hour():
    assert is_due(DAY.replace(hour=7), [], from_hour=6)[0] is True
