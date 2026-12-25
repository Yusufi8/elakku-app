"""Visa sponsorship / work-authorization decisions (the 8 cases from the audit brief, plus edge cases)."""
from app.eligibility import ABROAD_ANSWER, REVIEW_PLACEHOLDER, decide


def test_1_indian_employment():
    d = decide("Chennai, India", "onsite", "Odoo developer")
    assert (d.scope, d.sponsorship_required, d.ask_by_default) == ("home", "no", False)
    assert d.answer.startswith("No")
    assert d.work_auth_answer.startswith("Yes, I am authorized to work in India")


def test_2_uae_employment():
    d = decide("Dubai, UAE", "onsite", "Odoo developer")
    assert (d.scope, d.country, d.sponsorship_required) == ("abroad", "UAE", "yes")
    assert d.answer == ABROAD_ANSWER and d.ask_by_default


def test_3_singapore_employment():
    d = decide("Singapore", "hybrid", "Odoo developer")
    assert (d.country, d.sponsorship_required) == ("Singapore", "yes")


def test_4_european_employment():
    d = decide("Berlin, Germany", "onsite", "Odoo developer")
    assert (d.country, d.sponsorship_required) == ("Europe", "yes")


def test_5_us_employment():
    d = decide("Austin, United States", "onsite", "Odoo developer")
    assert (d.country, d.sponsorship_required) == ("United States", "yes")


def test_6_international_remote_allowing_india():
    d = decide("Remote, Netherlands", "remote", "Fully remote. Open to candidates based in India. We don't sponsor visas.")
    assert (d.scope, d.sponsorship_required, d.remote_from_home) == ("intl_remote", "no", True)
    assert d.answer.startswith("No") and "visa sponsorship" not in d.answer


def test_7_international_remote_requiring_local_authorization():
    d = decide("Remote, United States", "remote", "Remote role. You must be authorized to work in the U.S.")
    assert (d.scope, d.sponsorship_required, d.remote_from_home) == ("intl_remote", "yes", False)
    assert d.answer == ABROAD_ANSWER


def test_8_unknown_country_or_unclear_eligibility():
    unclear_remote = decide("Remote", "remote", "Odoo developer, remote.")
    assert unclear_remote.sponsorship_required == "review" and unclear_remote.answer == REVIEW_PLACEHOLDER
    no_country = decide("", "unknown", "Odoo developer")
    assert (no_country.scope, no_country.sponsorship_required) == ("unknown", "review")


def test_remote_inside_india_is_india():
    d = decide("Remote, India", "remote", "Work from home")
    assert (d.scope, d.sponsorship_required) == ("home", "no")


def test_worldwide_remote_is_allowed_from_india():
    d = decide("Remote", "remote", "We hire worldwide; work from anywhere.")
    assert (d.sponsorship_required, d.remote_from_home) == ("no", True)


def test_local_authorization_beats_worldwide_wording():
    d = decide("Remote", "remote", "Global team, but you must reside in Canada.")
    assert d.sponsorship_required == "yes"


def test_india_authorization_requirement_is_fine():
    d = decide("Remote, Singapore", "remote", "Candidates must be authorized to work in India.")
    assert (d.sponsorship_required, d.remote_from_home) == ("no", True)
