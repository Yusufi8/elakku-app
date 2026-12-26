"""Your own targets, kept apart from the profile (which holds only facts for CVs): the score a job needs
before Elakku suggests applying, how many applications you aim for each week, how many CVs the morning queue
makes by itself after the daily search (0 turns it off), whether the AI then tailors those CVs to their jobs
(auto_tailor, 1 or 0), how many cards the swipe deck shows a day, and whether approving a job that's applied to by
email also sends that email (auto_email, 1 or 0; off until you turn it on), and whether the extension's apply queue
may press Submit for you on simple job-system forms (auto_submit, 1 or 0; off until you turn it on), and whether the
daily search emails you the applications waiting for your OK (approval_email, 1 or 0; on: it goes only to you), and
test mode (test_mode, 1 or 0): every application email goes to your own address instead of the employer's, and forms
are filled but never submitted, so you can try the whole flow with nothing reaching an employer."""
import os
import json

from .config import DATA_DIR

PATH = DATA_DIR / "settings.json"
DEFAULTS = {"apply_bar": 60, "weekly_applications": 10, "auto_prepare": 5, "auto_tailor": 1, "deck_size": 10, "auto_email": 0,
            "auto_submit": 0, "approval_email": 1, "scoring_version": 0, "test_mode": 0,
            "onboarding_step": 0, "daily_in_app": 0}  # daily_in_app: the daily search started by Elakku itself while it's open, where there is no crontab or for the double-click Elakku (app/main.py)  # onboarding_step: the welcome wizard (app/main.py /welcome): 0 not started, 1-6, 7 done  # scoring_version: see app/scoring.py


def load() -> dict:
    try:
        saved = json.loads(PATH.read_text()) if PATH.exists() else {}
    except ValueError:
        saved = {}
    return {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}


def save(**changes) -> dict:
    data = load()
    for k, v in changes.items():
        if k in DEFAULTS:
            data[k] = max(0, min(int(v), {"apply_bar": 100, "auto_prepare": 20, "auto_tailor": 1, "deck_size": 30, "auto_email": 1, "auto_submit": 1, "approval_email": 1, "test_mode": 1, "onboarding_step": 7, "daily_in_app": 1}.get(k, 200)))
    PATH.write_text(json.dumps(data, indent=2))
    return data


def test_mode() -> bool:
    """Nothing reaches an employer: emails go to you, forms stop before Submit (ELAKKU_TEST_MODE=1 forces it on, for
    the tester's live trial)."""
    return os.environ.get("ELAKKU_TEST_MODE") == "1" or bool(load().get("test_mode"))
