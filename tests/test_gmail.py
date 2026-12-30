"""Gmail connector: email understanding, read-only fetching, suggestions. Uses a fake mailbox, never real email."""
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.connectors import gmail, secrets
from app.connectors.mailparse import classify, company_hints, html_to_text_with_links, match_job, platform_of
from app.db import Base, EmailEvent, Job
from app.sources.alerts import parse_alert, parse_links_with_titles

LINKEDIN_ALERT_HTML = """<html><body><table>
<tr><td><a href="https://www.linkedin.com/comm/jobs/view/4011111111/?trackingId=x">Odoo Developer</a></td></tr>
<tr><td>Acme Tech</td></tr><tr><td>Coimbatore, Tamil Nadu, India</td></tr>
<tr><td><a href="https://www.linkedin.com/comm/jobs/view/4022222222/?trackingId=y">Odoo Techno-Functional Consultant</a></td></tr>
<tr><td>Beta Solutions</td></tr><tr><td>Chennai, Tamil Nadu, India</td></tr>
<tr><td><a href="https://www.linkedin.com/comm/jobs/search/">See all jobs</a></td></tr>
</table></body></html>"""

NAUKRI_TRACKING_HTML = """<div><a href="https://click.naukri.com/r/abc123">Odoo Developer</a><br>Gamma Infotech<br>Chennai<br>
<a href="https://click.naukri.com/r/def456">ERP Implementation Consultant</a><br>Delta Systems<br>Remote<br>
<a href="https://click.naukri.com/r/unsub">Unsubscribe</a></div>"""


# --- understanding emails -------------------------------------------------------

def test_platform_detection():
    assert platform_of("LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>") == "LinkedIn"
    assert platform_of("Naukri <info@naukri.com>") == "Naukri"
    assert platform_of("Indeed <alert@indeed.com>") == "Indeed"
    assert platform_of("HR <hr@acme.in>") is None


def test_classify():
    assert classify("jobalerts-noreply@linkedin.com", "Odoo Developer: 12 new jobs", "x") == "alert"
    assert classify("jobs-noreply@linkedin.com", "Asha, your application was sent to Acme Tech", "") == "applied"
    assert classify("Indeed <indeedapply@indeed.com>", "Indeed Application: Odoo Developer", "") == "applied"
    assert classify("hr@acme.in", "Update on your application",
                    "Thank you for interviewing. Unfortunately we have decided to move forward with other candidates.") == "rejected"
    assert classify("hr@acme.in", "Interview for Odoo Developer", "Please share your availability for a technical round.") == "interview"
    assert classify("newsletter@shop.com", "Big sale", "50% off") == "other"


def test_html_links_become_title_then_url():
    text = html_to_text_with_links(LINKEDIN_ALERT_HTML)
    lines = text.splitlines()
    i = lines.index("Odoo Developer")
    assert lines[i + 1].startswith("https://www.linkedin.com/comm/jobs/view/4011111111")


def test_linkedin_alert_jobs():
    jobs = parse_links_with_titles(html_to_text_with_links(LINKEDIN_ALERT_HTML), "LinkedIn alert (Gmail)")
    assert [(j.title, j.company, j.location) for j in jobs] == [
        ("Odoo Developer", "Acme Tech", "Coimbatore, Tamil Nadu, India"),
        ("Odoo Techno-Functional Consultant", "Beta Solutions", "Chennai, Tamil Nadu, India")]
    assert jobs[0].url == "https://www.linkedin.com/jobs/view/4011111111"


def test_tracking_link_alerts():
    text = html_to_text_with_links(NAUKRI_TRACKING_HTML)
    jobs = parse_links_with_titles(text, "Naukri alert (Gmail)")
    assert [(j.title, j.company) for j in jobs] == [("Odoo Developer", "Gamma Infotech"),
                                                     ("ERP Implementation Consultant", "Delta Systems")]


def test_company_hints_and_matching():
    jobs = [Job(id=1, title="Odoo Developer", company="Acme Tech Pvt Ltd"),
            Job(id=2, title="Odoo Functional Consultant", company="Beta Solutions"),
            Job(id=3, title="Odoo Developer", company="Beta Solutions")]
    assert "Acme Tech" in company_hints("jobs-noreply@linkedin.com", "Asha, your application was sent to Acme Tech", "")
    assert match_job(jobs, "jobs-noreply@linkedin.com", "Asha, your application was sent to Acme Tech", "").id == 1
    # same company, the title decides
    assert match_job(jobs, "careers@betasolutions.com", "Interview: Odoo Functional Consultant", "Beta Solutions team").id == 2
    # unknown company: no guess
    assert match_job(jobs, "hr@zeta.io", "Your application", "Thank you for applying to Zeta") is None


# --- fake mailbox ---------------------------------------------------------------------

def raw_email(sender, subject, html, msg_date="Wed, 18 Nov 2026 09:00:00 +0530"):
    m = EmailMessage()
    m["From"], m["Subject"], m["Date"] = sender, subject, msg_date
    m.set_content("plain version")
    m.add_alternative(html, subtype="html")
    return m.as_bytes()


class FakeIMAP:
    """Records every command, so the test can prove the mailbox is only read."""

    def __init__(self, messages):
        self.messages = messages  # uid -> (gm_msgid, raw bytes)
        self.calls = []

    def uid(self, command, *args):
        self.calls.append((command.upper(), args))
        if command.upper() == "SEARCH":
            return "OK", [b" ".join(self.messages)]
        if command.upper() == "FETCH":
            gm, raw = self.messages[args[0]]
            return "OK", [(f"1 (X-GM-MSGID {gm} UID 1 BODY[] {{{len(raw)}}}".encode(), raw), b")"]
        raise AssertionError(f"unexpected command {command}")


def test_fetch_is_read_only_and_skips_seen():
    imap = FakeIMAP({b"1": (111, raw_email("jobalerts-noreply@linkedin.com", "Odoo Developer: new jobs", LINKEDIN_ALERT_HTML)),
                     b"2": (222, raw_email("hr@acme.in", "Interview", "<p>hi</p>"))})
    msgs = gmail.fetch_messages(imap, gmail.build_queries(["LinkedIn"], 7), seen_ids={"gm:222"})
    assert [m["message_id"] for m in msgs] == ["gm:111"]
    # 09:00 India time, on this computer's clock (03:30 on a computer set to UTC, like GitHub's)
    sent = datetime(2026, 11, 18, 9, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
    assert "Odoo Developer" in msgs[0]["text"] and msgs[0]["received_at"] == sent.astimezone().replace(tzinfo=None)
    fetches = [args for cmd, args in imap.calls if cmd == "FETCH"]
    assert all("BODY.PEEK[]" in a[1] for a in fetches)  # PEEK never marks mail as read
    assert {cmd for cmd, _ in imap.calls} <= {"SEARCH", "FETCH"}  # no STORE, COPY, MOVE, EXPUNGE


def test_queries_cover_platforms_and_application_mail():
    q = gmail.build_queries(["LinkedIn", "Naukri"], 14)
    assert "linkedin.com" in q[0] and "naukri.com" in q[0] and "newer_than:14d" in q[0]
    assert "application" in q[1]


# --- processing and suggestions -------------------------------------------------------

@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def msg(mid, sender, subject, text):
    return {"message_id": mid, "sender": sender, "subject": subject, "received_at": datetime(2026, 11, 18, 9), "text": text}


def test_process_alerts_and_suggestions(db):
    acme = Job(title="Odoo Developer", company="Acme Tech", status="Approved")
    db.add(acme)
    db.commit()
    added = []
    counts = gmail.process_messages(db, [
        msg("gm:1", "jobalerts-noreply@linkedin.com", "Odoo Developer: 2 new jobs", html_to_text_with_links(LINKEDIN_ALERT_HTML)),
        msg("gm:2", "jobs-noreply@linkedin.com", "Asha, your application was sent to Acme Tech", "Your application was sent"),
        msg("gm:3", "hr@unknown.io", "Interview invitation", "Please share your availability"),
        msg("gm:4", "promo@shop.com", "Sale", "nothing"),
    ], ingest=lambda raws: added.extend(raws) or len(raws))
    assert counts == {"emails": 4, "alerts": 1, "jobs_found": 2, "jobs_added": 2, "suggestions": 2}
    assert {r.source for r in added} == {"LinkedIn alert (Gmail)"}
    ev = db.query(EmailEvent).filter_by(message_id="gm:2").one()
    assert (ev.kind, ev.job_id, ev.state, ev.suggested_status) == ("applied", acme.id, "pending", "Applied")
    unknown = db.query(EmailEvent).filter_by(message_id="gm:3").one()
    assert unknown.job_id is None and unknown.state == "pending"
    assert acme.status == "Approved"  # nothing changes until accepted


def test_accept_applied_marks_job_with_channel(db):
    job = Job(title="Odoo Developer", company="Acme Tech", status="Approved")
    db.add(job)
    db.commit()
    ev = EmailEvent(message_id="gm:9", kind="applied", platform="LinkedIn", job_id=job.id, suggested_status="Applied",
                    state="pending", subject="Your application was sent to Acme Tech", received_at=datetime(2026, 11, 18, 9))
    db.add(ev)
    db.commit()
    gmail.accept(db, ev)
    assert (job.status, job.apply_channel, job.applied_date, ev.state) == ("Applied", "linkedin", date(2026, 11, 18), "accepted")


def test_accept_rejection_and_unlinked(db):
    job = Job(title="Odoo Developer", company="Acme Tech", status="Applied")
    db.add(job)
    db.commit()
    ev = EmailEvent(message_id="gm:10", kind="rejected", job_id=job.id, suggested_status="Rejected", state="pending", subject="Update")
    loose = EmailEvent(message_id="gm:11", kind="interview", suggested_status="Interview Scheduled", state="pending", subject="Hi")
    db.add_all([ev, loose])
    db.commit()
    gmail.accept(db, ev)
    assert job.status == "Rejected"
    with pytest.raises(ValueError):
        gmail.accept(db, loose)
    gmail.link(db, loose, job.id)
    gmail.accept(db, loose)
    assert job.status == "Interview Scheduled"


def test_secret_fallback_file_is_private(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets, "_keyring", lambda: None)
    monkeypatch.setattr(secrets, "FALLBACK", tmp_path / "secrets.json")
    secrets.set_secret("x", "abcd efgh")
    assert secrets.get_secret("x") == "abcd efgh"
    assert oct((tmp_path / "secrets.json").stat().st_mode)[-3:] == "600"
    secrets.delete_secret("x")
    assert secrets.get_secret("x") is None


def test_wrong_password_message(monkeypatch):
    import imaplib

    class Refuses:
        def __init__(self, *a, **k): pass
        def login(self, *a): raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")

    monkeypatch.setattr(imaplib, "IMAP4_SSL", Refuses)
    with pytest.raises(gmail.GmailError, match="app password"):
        gmail.test_connection("me@gmail.com", "wrong")


# Line layouts copied from real alert emails (job details changed), after html_to_text_with_links.
REAL_LINKEDIN = """Your job alert for odoo developer
https://www.linkedin.com/comm/jobs/search-results/?keywords=odoo
https://www.linkedin.com/comm/jobs/view/4460024811/?trackingId=a
Odoo Developer
https://www.linkedin.com/comm/jobs/view/4460024811/?trackingId=a
Acme Tech · Coimbatore (Hybrid)
Actively recruiting
https://www.linkedin.com/comm/jobs/view/4484675489/?trackingId=b
Odoo Consultant - Finance & Business Process
https://www.linkedin.com/comm/jobs/view/4484675489/?trackingId=b
VGD · Ghent
12 school alumni
Easy Apply
https://www.linkedin.com/comm/jobs/view/4401365758/?trackingId=c
Odoo ERP-Consultant (M/W/D)
https://www.linkedin.com/comm/jobs/view/4401365758/?trackingId=c
Instaffo · Cologne (Hybrid)
€45K-€72K / year
See all jobs
https://www.linkedin.com/comm/jobs/search-results/?x=1
Odoo Developer jobs in Chennai
https://www.linkedin.com/comm/jobs/search-results/?y=2
"""
REAL_INDEED = """We are looking for an enthusiastic Odoo Techno-Func...
https://clk.indeed.com/hp?co=IN&utm_campaign=job_alerts
Find Jobs
https://cts.indeed.com/v3/H4sIAAAA
1 new odoo techno functional consultant vacancy in India
These jobs match your saved job alert
Odoo Techno-Functional Consultant
https://in.indeed.com/rc/clk/dl?jk=2dbbb2f13694aaaa&from=ja
Krishna Bhardwaj Editor enterprise
Faridabad, Haryana
From ₹1,200 a day
Easily apply
1 day ago
View all jobs
https://in.indeed.com/jobs?q=odoo
"""
REAL_NAUKRIGULF = """Top Employers
https://ccs-tracking.naukrigulf.com?data=1
https://ccs-tracking.naukrigulf.com?data=2
Odoo Technical Developer
https://ccs-tracking.naukrigulf.com?data=3
ISG Intelligent Systems Group
0 - 5 Year(s)
Dubai - United Arab Emirates
"""


def test_real_linkedin_layout():
    jobs = parse_links_with_titles(REAL_LINKEDIN, "LinkedIn alert (Gmail)")
    assert [(j.title, j.company, j.location, j.work_arrangement) for j in jobs] == [
        ("Odoo Developer", "Acme Tech", "Coimbatore", "hybrid"),
        ("Odoo Consultant - Finance & Business Process", "VGD", "Ghent", "unknown"),
        ("Odoo ERP-Consultant (M/W/D)", "Instaffo", "Cologne", "hybrid")]
    assert jobs[2].salary_text == "€45K-€72K / year"
    assert jobs[0].url == "https://www.linkedin.com/jobs/view/4460024811"


def test_real_indeed_layout_skips_preview_and_homepage_links():
    jobs = parse_links_with_titles(REAL_INDEED, "Indeed alert (Gmail)")
    assert len(jobs) == 1
    j = jobs[0]
    assert (j.title, j.company, j.location, j.salary_text) == ("Odoo Techno-Functional Consultant",
                                                               "Krishna Bhardwaj Editor enterprise", "Faridabad, Haryana", "From ₹1,200 a day")
    assert j.url == "https://in.indeed.com/viewjob?jk=2dbbb2f13694aaaa" and j.posted_date is not None


def test_real_naukrigulf_layout():
    jobs = parse_links_with_titles(REAL_NAUKRIGULF, "Naukri alert (Gmail)")
    assert [(j.title, j.company, j.location, j.extra["experience"]) for j in jobs] == [
        ("Odoo Technical Developer", "ISG Intelligent Systems Group", "Dubai - United Arab Emirates", "0 - 5 Year(s)")]


def test_alert_headers_are_not_jobs():
    from app.connectors.gmail import looks_like_job
    from app.sources import RawJob
    assert not looks_like_job(RawJob(title="2 new techno functional consultant vacancies in Chennai, Tamil Nadu",
                                     company="These jobs match your saved job alert", url="https://x", source="s"))
    assert looks_like_job(RawJob(title="Odoo Developer", company="Acme", url="https://x", source="s"))


def test_a_job_sites_own_application_confirmation_counts_as_applied():
    """Decision 137: Shine's "Your application for <job> | <company>" was filed as a job alert, so an application
    made on Shine wasn't tracked. Only from a job site, and never over a rejection or an interview."""
    from app.connectors.mailparse import classify
    site, links = "Shine <jobsalert@jobsalert.shine.com>", " https://www.shine.com/a https://www.shine.com/b https://www.shine.com/c"
    assert classify(site, "Your application for Odoo / Python Developer | ERPNext", "Hi" + links) == "applied"
    assert classify(site, "Your application for Odoo Developer", "Unfortunately we will not move forward" + links) == "rejected"
    assert classify(site, "Your application for Odoo Developer", "Share your availability for an interview" + links) != "applied"
    assert classify("HR <hr@acme.example>", "Your application for Odoo Developer", "We'd like to invite you to an interview") == "interview"
    assert classify(site, "New jobs for you: Odoo Developer", "job alert" + links) == "alert"
