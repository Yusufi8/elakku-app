"""This week's apply list and the job-quality signal (Phase 2)."""
from datetime import date, timedelta
from types import SimpleNamespace

from app.quality import job_quality
from app.tracking import apply_list

TODAY = date(2026, 11, 25)
LONG = "Odoo developer role. " * 20


def job(i, score=80, rec="Strong apply", status="Verified", verify="active", posted=TODAY - timedelta(days=3),
        description=LONG, source="Odoo partner sites", notes="", company="Acme", versions=()):
    return SimpleNamespace(id=i, title=f"Job {i}", company=company, score=score, recommendation=rec, status=status,
                           verify_state=verify, posted_date=posted, repost_count=0, source=source, notes=notes,
                           description=description, cv_versions=list(versions))


def test_quality_reads_the_facts_elakku_has():
    assert job_quality(job(1), TODAY).level == "High"
    closed = job_quality(job(2, verify="expired"), TODAY)
    assert closed.level == "Low" and "the posting looks closed" in closed.bad
    thin = job_quality(job(3, description="Odoo Developer", company="Unknown company", verify="unchecked", posted=None,
                           source="LinkedIn alert (Gmail)"), TODAY)
    assert thin.level == "Low" and "only a short description was read" in thin.bad


def test_apply_list_ranks_strong_matches_and_says_the_next_step():
    review = SimpleNamespace(id=31, status="Awaiting Review")
    approved = SimpleNamespace(id=32, status="Approved")
    jobs = [
        job(1, score=70, rec="Apply"),
        job(2, score=86),
        job(3, score=90, versions=[review], status="Awaiting Review"),
        job(4, score=88, versions=[approved], status="Approved"),
        job(5, score=95, status="Applied"),                  # already applied
        job(6, score=92, rec="Consider"),                    # not a match worth applying to
        job(7, score=91, verify="expired"),                  # closed
        job(8, score=93, description="Odoo Developer", company="Unknown company", verify="unchecked", posted=None),  # low quality
    ]
    rows = apply_list(jobs, size=5, today=TODAY)
    assert [r["job"].id for r in rows] == [3, 4, 2, 1]
    assert [r["step"][0] for r in rows] == ["review", "apply", "cv", "cv"]


def test_today_page_says_what_to_do_now(client):  # noqa: F811
    from app.db import Job
    c, Session = client
    s = Session()
    s.add(Job(title="Odoo Developer", company="Acme", location="Chennai, India", description=LONG, score=88,
              recommendation="Strong apply", status="Verified", verify_state="active", source="Odoo partner sites"))
    s.commit()
    page = c.get("/").text
    assert "What to do now" in page and "Decide on today's" in page and 'href="/swipe"' in page
    assert "This week's apply list" not in page  # the list itself is on Swipe, not repeated on Today


from tests.test_display import client  # noqa: E402,F401  (shared app + in-memory database)
