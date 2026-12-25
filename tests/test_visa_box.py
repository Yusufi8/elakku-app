"""The job page's Visa panel: what the posting says, the sponsor register, the Gulf rule and the EU Blue Card in one
place, with the date the register was downloaded."""
import copy
import json
from types import SimpleNamespace

from app import sponsors
from tests.test_resume import PROFILE


def _job(location, **kw):
    base = dict(title="Odoo Developer", company="Acme", location=location, work_arrangement="onsite", description="Odoo",
                sponsorship="unknown", relocation="unknown", salary_min_annual=None, salary_max_annual=None,
                salary_currency=None)
    return SimpleNamespace(**{**base, **kw})


def _india():
    p = copy.deepcopy(PROFILE)
    p.setdefault("contact", {})["location"] = "Chennai, India"
    p["application_facts"] = {"authorized_to_work_in": ["India"]}
    return p


def test_no_panel_at_home():
    assert sponsors.visa_box(_job("Chennai, India"), _india()) is None


def test_germany_without_pay_asks_about_the_blue_card():
    box = sponsors.visa_box(_job("Berlin, Germany", relocation="offered"), _india())
    assert ("warn", "The posting doesn't say whether it sponsors a visa.") in box["lines"]
    assert ("good", "The posting offers help with relocation.") in box["lines"]
    assert any(t == "warn" and "needs EUR 50,700" in x and "doesn't state the pay" in x for t, x in box["lines"])


def test_germany_with_enough_pay_meets_it():
    box = sponsors.visa_box(_job("Munich, Germany", salary_min_annual=60000, salary_max_annual=70000,
                                 salary_currency="EUR"), _india())
    assert any(t == "good" and x.endswith("meets it.") for t, x in box["lines"])


def test_the_gulf_needs_no_sponsorship_line():
    box = sponsors.visa_box(_job("Dubai, UAE"), _india())
    assert box["lines"] == [("good", "In the Gulf the employer arranges the work visa.")]
    own = sponsors.visa_box(_job("Dubai, UAE", description="Odoo developer. Own visa required."), _india())
    assert own["lines"][-1][0] == "bad"


def test_the_register_date_is_shown(monkeypatch, tmp_path):
    monkeypatch.setattr(sponsors, "FOLDER", tmp_path)
    box = sponsors.visa_box(_job("Amsterdam, Netherlands"), _india())
    assert "isn't downloaded yet" in box["source"]
    (tmp_path / "state.json").write_text(json.dumps({"NL": {"ok": "2026-12-12T03:00:00"}}))
    box = sponsors.visa_box(_job("Amsterdam, Netherlands"), _india())
    assert box["source"].startswith("The Dutch IND register") and "12 Dec 2026" in box["source"]
