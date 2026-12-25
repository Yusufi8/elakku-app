"""AI tailoring with nobody waiting: only changes the checks pass are applied, the CV before them is kept, approved
CVs are never touched, and the morning run tailors only what still needs it. The AI is always faked here."""
import json

import pytest

from app import autotailor, evidence, morning, packages, settings, tailor
from app import cvdoc
from app.db import CVVersion, Job
from app.resume import build_cv
from tests.test_display import client  # noqa: F401  (shared app + in-memory database)
from tests.test_resume import PROFILE


@pytest.fixture
def doc():
    return cvdoc.from_content(build_cv(PROFILE, "developer", 2)[0], build_cv(PROFILE, "developer", 1)[0])


@pytest.fixture
def no_files(monkeypatch):
    """save_edits without rendering PDFs: the tests look at the stored CV, not the files."""
    def save(db, v, d):
        v.doc_json = json.dumps(d, ensure_ascii=False)
        db.commit()
        return v
    monkeypatch.setattr(packages, "save_edits", save)


def ai_reply(doc, *changes, headline=None, ok=True):
    fields = {k: v for k, v in autotailor_fields(doc).items()}
    out = []
    for fid, new, warnings in changes:
        out.append({"id": fid, "label": fid, "old": fields[fid], "new": new, "why": "the job asks for it", "warnings": warnings})
    return {"ok": ok, "headline": headline, "changes": out, "message": "test", "match": {}}


def autotailor_fields(doc):
    from app.ai import editable_fields
    return editable_fields(doc)


def add(Session, doc, status="Awaiting Review", vid=501, jid=51):
    s = Session()
    s.add(Job(id=jid, title="Odoo Developer", company="Acme", description="Odoo, Python"))
    s.add(CVVersion(id=vid, job_id=jid, version=1, base_key="developer", status=status, folder="x",
                    doc_json=json.dumps(doc), package_json="{}"))
    s.commit()
    return s


def test_only_checked_changes_are_applied_and_the_old_cv_is_kept(client, doc, no_files, monkeypatch):  # noqa: F811
    _, Session = client
    fields = autotailor_fields(doc)
    bullet = next(k for k in fields if ".b." in k)
    other = [k for k in fields if ".b." in k][1]
    monkeypatch.setattr(tailor, "suggest", lambda d, j, p: ai_reply(
        d, (bullet, "Built Odoo modules in Python for the job's workflows.", []),
        (other, fields[other] + " Led a team of 12.", ["adds a number the text didn't have: 12"]),
        headline={"id": "header.headline", "old": d["header"]["headline"], "new": "Odoo Developer"}))
    s = add(Session, doc)
    v = s.get(CVVersion, 501)
    r = autotailor.tailor_version(s, v, PROFILE)
    assert r["ok"] and r["changed"] == 2  # the headline and the clean bullet; the "Led a team of 12" line is left out
    new = json.loads(v.doc_json)
    assert new["header"]["headline"] == "Odoo Developer" and "Led a team" not in json.dumps(new)
    t = json.loads(v.package_json)[autotailor.DONE]
    assert t["status"] == "done" and len(t["left_out"]) == 1 and t["before_doc"] == doc
    assert autotailor.summary(v)["changes"][1]["new"].startswith("Built Odoo modules")
    assert autotailor.tailor_version(s, v, PROFILE)["message"] == "Already tailored."  # never twice

    assert autotailor.undo(s, v) and json.loads(v.doc_json) == doc  # "Use it without the AI changes"
    assert not autotailor.undo(s, v)


def test_a_cv_that_would_fail_the_profile_check_is_left_alone(client, doc, no_files, monkeypatch):  # noqa: F811
    _, Session = client
    bullet = next(k for k in autotailor_fields(doc) if ".b." in k)
    monkeypatch.setattr(tailor, "suggest", lambda d, j, p: ai_reply(d, (bullet, "Built Kubernetes clusters for Odoo.", [])))
    monkeypatch.setattr(evidence, "check_cv", lambda d, p: {"problems": int("Kubernetes" in json.dumps(d)), "rows": []})
    s = add(Session, doc)
    v = s.get(CVVersion, 501)
    r = autotailor.tailor_version(s, v, PROFILE)
    assert r["changed"] == 0 and json.loads(v.doc_json) == doc
    assert json.loads(v.package_json)[autotailor.DONE]["status"] == "nothing"


def test_ai_trouble_changes_nothing_and_approved_cvs_are_never_touched(client, doc, no_files, monkeypatch):  # noqa: F811
    _, Session = client
    monkeypatch.setattr(tailor, "suggest", lambda d, j, p: ai_reply(d, ok=False))
    s = add(Session, doc)
    v = s.get(CVVersion, 501)
    r = autotailor.tailor_version(s, v, PROFILE)
    assert not r["ok"] and json.loads(v.doc_json) == doc
    assert json.loads(v.package_json)[autotailor.DONE]["status"] == "failed"

    s = add(Session, doc, status="Approved", vid=502, jid=52)
    called = []
    monkeypatch.setattr(tailor, "suggest", lambda *a: called.append(1))
    assert not autotailor.tailor_version(s, s.get(CVVersion, 502), PROFILE)["ok"] and not called


def test_the_morning_run_tailors_only_what_still_needs_it(monkeypatch):
    v1 = CVVersion(id=1, job_id=1, version=1, base_key="developer", status="Awaiting Review", folder="x", package_json="{}")
    v2 = CVVersion(id=2, job_id=2, version=1, base_key="developer", status="Awaiting Review", folder="x",
                   package_json=json.dumps({autotailor.DONE: {"status": "done"}}))
    jobs = [Job(id=1, title="A", company="A"), Job(id=2, title="B", company="B")]
    jobs[0].cv_versions, jobs[1].cv_versions = [v1], [v2]
    seen = []
    monkeypatch.setattr(morning, "waiting", lambda db: jobs)
    monkeypatch.setattr(autotailor, "tailor_waiting", lambda db, versions, minutes=45: seen.extend(versions) or [])
    monkeypatch.setattr("app.ai.ai_status", lambda: {"available": True, "model": "qwen", "message": ""})
    morning.tailor(None)
    assert seen == [v1]  # the one already tailored is left as it is
    seen.clear()
    monkeypatch.setattr(settings, "load", lambda: {**settings.DEFAULTS, "auto_tailor": 0})
    assert morning.tailor(None) == [] and seen == []  # switched off
    monkeypatch.setattr(settings, "load", lambda: settings.DEFAULTS)
    monkeypatch.setattr("app.ai.ai_status", lambda: {"available": False, "model": "", "message": "no AI"})
    assert morning.tailor(None) == [] and seen == []  # no AI set up: the CVs stay as made from the profile


def test_the_deck_shows_what_the_ai_changed(client, doc, no_files, monkeypatch):  # noqa: F811
    c, Session = client
    bullet = next(k for k in autotailor_fields(doc) if ".b." in k)
    monkeypatch.setattr(tailor, "suggest", lambda d, j, p: ai_reply(d, (bullet, "Built Odoo modules in Python for the job's workflows.", [])))
    s = add(Session, doc)
    v = s.get(CVVersion, 501)
    autotailor.tailor_version(s, v, PROFILE)
    from app import swipe
    ai = swipe._ai(v, PROFILE)
    assert ai["status"] == "done" and ai["changes"][0]["new"].startswith("Built Odoo modules") and "source" in ai["changes"][0]
    monkeypatch.setattr(autotailor, "undo", lambda db, version: True)
    assert c.post("/cv/501/untailor").json() == {"ok": True}
