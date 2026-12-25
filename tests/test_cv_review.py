"""One-screen CV review: every line with the profile fact behind it; unsupported lines block approval."""
import copy
import json
from types import SimpleNamespace

import pytest

from app import cvdoc, packages
from app.evidence import check_cv, placeholders
from app.resume import build_cv
from tests.test_resume import PROFILE


def doc():
    return cvdoc.from_content(build_cv(PROFILE, "developer", 2)[0], build_cv(PROFILE, "developer", 1)[0])


def bullets(d):
    return next(s for s in d["sections"] if s["key"] == "experience")["items"][0]["bullets"]


def test_a_generated_cv_is_all_copied_from_the_profile():
    r = check_cv(doc(), PROFILE)
    assert r["problems"] == 0 and r["edited"] == 0 and r["same"] > 5


def test_edits_are_compared_with_the_line_they_came_from():
    d = doc()
    first = bullets(d)[0]["text"]
    bullets(d)[0]["text"] = first.rstrip(".") + ", for 12 clients."              # an invented number
    bullets(d)[1]["text"] = "Led a team at Infosys to win an award."            # nothing like it in the profile
    rows = {r["text"]: r for r in check_cv(d, PROFILE)["rows"]}
    edited = rows[first.rstrip(".") + ", for 12 clients."]
    assert edited["status"] == "problem" and "12" in " ".join(edited["warnings"]) and first in edited["source"]
    assert rows["Led a team at Infosys to win an award."]["status"] == "problem"


def test_a_harmless_rewording_is_edited_not_a_problem():
    d = doc()
    first = bullets(d)[0]["text"]
    bullets(d)[0]["text"] = "Built " + first[0].lower() + first[1:] if not first.startswith("Built") else first.replace("Built", "Created")
    r = check_cv(d, PROFILE)
    assert r["edited"] == 1 and r["problems"] == 0


def test_approval_is_blocked_while_a_line_is_unsupported(monkeypatch):
    d = doc()
    bullets(d)[0]["text"] = "Led a team at Infosys to win an award."
    monkeypatch.setattr(packages, "load_profile", lambda: copy.deepcopy(PROFILE))
    v = SimpleNamespace(status="Awaiting Review", version=2, doc_json=json.dumps(d), base_key="developer", job=None)
    with pytest.raises(ValueError, match="aren't backed by your profile"):
        packages.review(None, v, approve=True)


def test_placeholders_to_fill_are_listed():
    pkg = {"cover_letter": "Dear team,\n[ADD: why Acme]\nRegards", "answers": {"Visa?": "[CHECK: remote from India?]"}}
    assert placeholders(pkg) == ["[ADD: why Acme]", "[CHECK: remote from India?]"]


def fake_version(d, letter="old letter\n[ADD: why Acme]", status="Awaiting Review", edited=False):
    job = SimpleNamespace(title="Odoo Developer", company="Acme", location="Chennai", description="Python, Odoo ORM",
                          work_arrangement="onsite", salary_currency="")
    pkg = {"cover_letter": letter, **({"letter_edited": True} if edited else {})}
    return SimpleNamespace(status=status, version=2, doc_json=json.dumps(d), package_json=json.dumps(pkg),
                           files_json="{}", folder="x", base_key="developer", job=job)


def test_the_letter_follows_the_edited_cv(monkeypatch):
    from app.evidence import check_letter
    monkeypatch.setattr(packages, "_write_letter", lambda v, pkg, profile, contact: setattr(v, "package_json", json.dumps(pkg)))
    d = doc()
    first = bullets(d)[0]["text"]
    bullets(d)[0]["text"] = first.replace(".", " for the stores team.", 1) if "." in first else first + " for the stores team"
    v = fake_version(d)
    assert packages.refresh_letter(v, copy.deepcopy(PROFILE))
    letter = json.loads(v.package_json)["cover_letter"]
    assert "for the stores team" in letter and check_letter(letter, PROFILE, v.job) == []
    kept = fake_version(d, letter="My own words.", edited=True)
    assert not packages.refresh_letter(kept, copy.deepcopy(PROFILE))  # your wording is never overwritten


def test_your_own_letter_is_checked_and_can_block_approval(monkeypatch):
    from app.evidence import check_letter
    monkeypatch.setattr(packages, "_write_letter", lambda v, pkg, profile, contact: setattr(v, "package_json", json.dumps(pkg)))
    monkeypatch.setattr(packages, "load_profile", lambda: copy.deepcopy(PROFILE))
    v = fake_version(doc())
    packages.save_letter(v, "Dear Hiring Team,\nAt Infosys I led a team of 12 and I am AWS certified.\n[ADD: why Acme]")
    letter = json.loads(v.package_json)["cover_letter"]
    warnings = " ".join(check_letter(letter, PROFILE, v.job)).lower()
    assert "infosys" in warnings and "12" in warnings and "certified" in warnings and "why acme" not in warnings
    with pytest.raises(ValueError, match="cover letter"):
        packages.review(None, v, approve=True)
    with pytest.raises(ValueError, match="approved"):
        packages.save_letter(fake_version(doc(), status="Approved"), "x")


def test_a_letter_you_filled_in_is_never_rebuilt(monkeypatch):
    monkeypatch.setattr(packages, "_write_letter", lambda v, pkg, profile, contact: setattr(v, "package_json", json.dumps(pkg)))
    v = fake_version(doc(), letter="Dear Hiring Team,\nAcme builds ERP for clients, which is why I want this role.\n")
    assert not packages.refresh_letter(v, copy.deepcopy(PROFILE))
    assert "which is why I want this role" in json.loads(v.package_json)["cover_letter"]
