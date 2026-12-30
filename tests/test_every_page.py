"""Every page opens without an error: on a brand-new install, and with a job and its CV in it. A regression guard
after a QA sweep on 25 Dec (992 pages of the owner's real data, all fine): a page that breaks now fails here first."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.routing import Route

from app import ai, main, settings
from app.db import Base, CVVersion, Job
from tests.test_morning import DESCRIPTION

SKIP = {"/connections/online/claim"}  # collects a laptop pairing: a change, not a page


def pages() -> list[str]:
    return [r.path for r in main.app.routes
            if isinstance(r, Route) and "GET" in (r.methods or []) and "{" not in r.path and r.path not in SKIP]


@pytest.fixture
def site(tmp_path, monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)

    def db():
        s = session()
        try:
            yield s
        finally:
            s.close()
    monkeypatch.setitem(main.app.dependency_overrides, main.get_db, db)
    monkeypatch.setattr(settings, "PATH", tmp_path / "settings.json")
    monkeypatch.setattr(ai, "_ollama_status", lambda: {"available": False, "model": ai.OLLAMA_MODEL, "message": "No AI."})
    return TestClient(main.app, client=("127.0.0.1", 50000)), session


def broken(client, paths) -> list[str]:
    out = []
    for p in paths:
        r = client.get(p, follow_redirects=False)
        if r.status_code >= 500:
            out.append(f"{p}: {r.status_code}")
    return out


def test_every_page_opens_on_a_new_install(site):
    client, _ = site
    paths = pages() + [f"/welcome?step={i}" for i in range(1, 7)]
    assert len(paths) > 30
    assert not broken(client, paths)


def test_every_page_opens_with_a_job_and_its_cv(site):
    client, session = site
    s = session()
    job = Job(title="Odoo Developer", company="Acme", location="Chennai", description=DESCRIPTION, score=82,
              recommendation="Strong apply", status="Awaiting Review", job_url="https://acme.example/jobs/1",
              score_json=json.dumps({"matching_skills": ["Python"], "missing_required": ["POS"], "criteria": []}))
    s.add(job)
    s.commit()
    from app import cvdoc
    from app.resume import build_cv
    from tests.test_resume import PROFILE
    doc = cvdoc.from_content(build_cv(PROFILE, "developer", 2)[0], build_cv(PROFILE, "developer", 1)[0])
    from dataclasses import asdict
    from app.fields import vocabulary
    from app.resume import keywords_added
    formats = {}
    for n in (2, 1):  # as app/packages.py builds them, without rendering any file
        cv, meta = build_cv(PROFILE, "developer", n, job.title, job.description, job.location)
        base_cv, _ = build_cv(PROFILE, "developer", n)
        meta.keywords_added = keywords_added(cv, base_cv, meta.jd_keywords, vocabulary(PROFILE))
        formats[str(n)] = {"meta": asdict(meta), "tailored": asdict(cv), "base": asdict(base_cv), "actual_pages": n}
    pkg = {"base_key": "developer", "base_reason": "test", "formats": formats, "cover_letter": "Dear team",
           "answers": {}, "if_asked": {}, "authorization": {}, "outreach": {}, "readback": []}
    s.add(CVVersion(job=job, version=1, base_key="developer", folder="x", files_json="{}", doc_json=json.dumps(doc),
                    package_json=json.dumps(pkg), status="Awaiting Review"))
    s.commit()
    jid, vid = job.id, job.cv_versions[0].id
    s.close()
    paths = pages() + [f"/jobs/{jid}", f"/jobs/{jid}/prep", f"/jobs/{jid}/approve", f"/cv/{vid}", f"/cv/{vid}/edit",
                       f"/cv/{vid}/preview", f"/cv/{vid}/tailor"]
    assert not broken(client, paths)


def test_no_page_puts_markup_in_its_title(site):
    """Decision 138: the Applications page had its board script inside <title>, where a browser reads it as text: the
    tab showed "<script …" and dragging a job to another column did nothing (found 30 Dec in a phone-size QA pass)."""
    import re
    client, _ = site
    bad = []
    for p in pages() + [f"/welcome?step={i}" for i in range(1, 7)]:
        r = client.get(p, follow_redirects=False)
        m = re.search(r"<title[^>]*>(.*?)</title>", r.text, re.S) if r.status_code == 200 else None
        if m and "<" in m.group(1):
            bad.append(f"{p}: {m.group(1).strip()[:80]}")
    assert not bad, bad
    page = client.get("/tracker").text
    assert '<script src="/static/board.js' in page.split("</title>", 1)[1]  # the board script really loads
