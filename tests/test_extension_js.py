"""The browser extension's own checks (extension/tests/*.js, in jsdom), run with the Python tests when Node.js and
jsdom are installed; skipped otherwise."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
NODE = shutil.which("node")
HAS_JSDOM = bool(NODE) and subprocess.run([NODE, "-e", "require('jsdom')"], capture_output=True).returncode == 0


@pytest.mark.skipif(not HAS_JSDOM, reason="needs Node.js with the jsdom package")
@pytest.mark.parametrize("script", ["fill_cases.js", "grab_cases.js"])
def test_extension_checks(script):
    r = subprocess.run([NODE, str(ROOT / "extension" / "tests" / script)], capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout[-2000:] + r.stderr[-2000:]


def test_fill_sends_the_lists_and_dates_the_profile_really_has():
    """What the extension ticks in "select all that apply" lists and writes in date boxes (app/extension_api.py)."""
    from app.extension_api import dates_for, lists_for
    from tests.fixtures.profiles import MARKETER, NURSE
    lists = lists_for(MARKETER)
    assert lists["skills"] == ["SEO", "Google Ads", "Meta Ads", "Google Analytics", "Content writing",
                               "Campaign management", "Market research", "Canva", "WordPress"]  # not HubSpot (basic only)
    assert lists["languages"] == ["English", "Hindi", "Marathi"] and lists["locations"] == ["Pune", "Mumbai"]
    assert lists["countries"] == ["India"]
    assert "countries" not in lists_for({**NURSE, "application_facts": {}})  # never assumed
    dates = dates_for(NURSE)
    assert dates["graduated"] == "2022"
    assert dates["jobs"][0] == {"company": "Meenakshi Hospital", "title": "Staff Nurse", "start": "2023-06", "end": ""}
    assert "graduated" not in dates_for({**NURSE, "education": [{"degree": "M.Sc", "years": "2024 - in progress"}]})
