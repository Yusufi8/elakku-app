"""Source parsers, alert import, title filters and the discovery ingest step (no network)."""
import json
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Base, Job
from app.discovery import DEFAULT_CONFIG, _ingest, title_relevant
from app.sources import RawJob
from app.sources.alerts import parse_alert
from app.sources.cutshort import parse_page
from app.sources.shine import parse_listing, relative_date

FIX = Path(__file__).parent / "fixtures"
TODAY = date(2026, 11, 18)


def test_shine_cards():
    jobs = parse_listing((FIX / "shine_search.html").read_text(encoding="utf-8"), TODAY)
    by_company = {j.company: j for j in jobs}
    s = by_company["Beta Business Solutions"]
    assert s.title == "Odoo Functional Analyst" and s.location == "Kochi"
    assert s.posted_date == TODAY - timedelta(days=7) and s.extra["posted_text"] == "1 week ago"
    assert s.url.startswith("https://www.shine.com/jobs/") and "?" not in s.url
    assert s.extra["experience"] == "1 to 5 Yrs"


def test_relative_dates():
    assert relative_date("3 days ago", TODAY) == date(2026, 11, 15)
    assert relative_date("2 weeks ago", TODAY) == date(2026, 11, 4)
    assert relative_date("Today", TODAY) == TODAY
    assert relative_date("someday", TODAY) is None


def cutshort_page(jobs, posted):
    cards = "".join(f"<div>{j['headline']} at {j['companyDetails']['name']} · Posted {p}</div>" for j, p in zip(jobs, posted))
    data = {"props": {"pageProps": {"dehydratedState": {"queries": [{"state": {"data": {"data": {"pageData": {"jobs": jobs}}}}}]}}}}
    return f'<html><body>{cards}<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script></body></html>'


def test_cutshort_structured_data_and_dates():
    jobs = [
        {"headline": "Odoo Developer", "companyDetails": {"name": "Acme Odoo"}, "publicUrl": "https://cutshort.io/job/a",
         "locations": ["Chennai"], "locationsText": "Chennai", "remoteType": "remote_not_okay",
         "sanitizedComment": "<p>Python and <b>Odoo</b></p><ul><li>2-4 years</li></ul>", "expRange": {"min": 2, "max": 4}},
        {"headline": "Odoo ERP Consultant", "companyDetails": {"name": "Beta"}, "publicUrl": "https://cutshort.io/job/b",
         "locations": [], "locationsText": "Remote only", "remoteType": "remote_only", "sanitizedComment": "<p>Remote</p>"},
    ]
    parsed = parse_page(cutshort_page(jobs, ["30 Oct 2026", "12 Nov 2026"]))
    assert [p.posted_date for p in parsed] == [date(2026, 10, 30), date(2026, 11, 12)]
    assert parsed[0].location == "Chennai" and parsed[0].work_arrangement == "onsite"
    assert "- 2-4 years" in parsed[0].description
    assert parsed[1].location == "Remote" and parsed[1].work_arrangement == "remote"  # never assumed to be India


def test_cutshort_date_not_used_when_card_does_not_match():
    jobs = [{"headline": "Odoo Developer", "companyDetails": {"name": "Acme Odoo"}, "publicUrl": "https://cutshort.io/job/a"}]
    page = cutshort_page([{"headline": "Something else", "companyDetails": {"name": "Other"}}], ["30 Oct 2026"])
    page = page.replace('"Something else"', '"Odoo Developer"', 0)
    data_jobs_page = page.split('<script id="__NEXT_DATA__"')[0] + cutshort_page(jobs, [])[cutshort_page(jobs, []).find('<script id="__NEXT_DATA__"'):]
    assert parse_page(data_jobs_page)[0].posted_date is None


def test_alert_email_linkedin_naukri_indeed():
    email = """Your job alert for odoo developer
Odoo Developer
Acme Technologies
Chennai, Tamil Nadu, India
https://www.linkedin.com/comm/jobs/view/4012345678/?trackingId=abc
View job
Odoo Techno Functional Consultant
Beta Infotech
https://www.naukri.com/job-listings-odoo-techno-functional-consultant-beta-infotech-coimbatore-1-to-3-years-171126500123?src=alert
ERP Developer
Gamma Ltd
Remote
https://in.indeed.com/rc/clk?jk=a1b2c3d4e5f6a7b8&from=ja
https://www.linkedin.com/comm/jobs/view/4012345678/?trackingId=dup
"""
    jobs = parse_alert(email)
    assert len(jobs) == 3
    li = next(j for j in jobs if j.source == "LinkedIn alert")
    assert (li.title, li.company, li.location, li.url) == ("Odoo Developer", "Acme Technologies",
                                                           "Chennai, Tamil Nadu, India", "https://www.linkedin.com/jobs/view/4012345678")
    nk = next(j for j in jobs if j.source == "Naukri alert")
    assert nk.title == "Odoo Techno Functional Consultant" and "?" not in nk.url
    ind = next(j for j in jobs if j.source == "Indeed alert")
    assert ind.url == "https://in.indeed.com/viewjob?jk=a1b2c3d4e5f6a7b8" and ind.title == "ERP Developer"
    assert all(j.extra["needs_description"] for j in jobs)


def test_title_filter():
    cfg = DEFAULT_CONFIG
    assert title_relevant("Odoo Developer", cfg)[0]
    assert title_relevant("Odoo Techno-Functional Consultant", cfg)[0]
    assert title_relevant("ERP Implementation Consultant", cfg)[0]
    assert not title_relevant("Senior Odoo Developer", cfg)[0]
    assert not title_relevant("Odoo Sales Account Manager", cfg)[0]
    assert not title_relevant("Odoo Development Intern", cfg)[0]
    assert not title_relevant("Interpreter", cfg)[0]          # 'erp' only as a whole word
    assert title_relevant("Odoo Developer (Internal Tools)", cfg)[0]  # 'internal' is not 'intern'
    assert not title_relevant("SAP ERP Consultant", cfg)[0]


def memory_db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def raw(title, url, posted=None, desc="Requirements\nPython, Odoo ORM, XML\n1-3 years", company="Acme", location="Chennai, India"):
    return RawJob(title=title, company=company, url=url, source="Test", location=location, description=desc, posted_date=posted)


def test_ingest_filters_dedupes_and_caps():
    db = memory_db()
    today = date.today()
    raws = [
        raw("Odoo Developer", "https://a.example/jobs/1", today),
        raw("Odoo Developer", "https://a.example/jobs/1?utm_source=x", today),            # same URL
        raw("Odoo Developer", "https://b.example/jobs/2", today - timedelta(days=60)),     # too old
        raw("Senior Odoo Developer", "https://c.example/jobs/3", today),                   # excluded title
        raw("Odoo Consultant", "https://d.example/jobs/4", today, desc="Odoo. 6+ years required", company="Delta"),  # too many years
        raw("Odoo Techno-Functional Consultant", "https://e.example/jobs/5", None, company="Echo"),  # undated is allowed
    ]
    stats = {}
    added = _ingest(db, raws, {**DEFAULT_CONFIG, "max_new_per_run": 20}, stats, {}, verify=False)
    assert added == 2
    s = stats["Test"]
    assert (s["fetched"], s["duplicates"], s["too_old"], s["too_senior"]) == (6, 1, 1, 1)
    # a second run adds nothing new
    assert _ingest(db, raws, DEFAULT_CONFIG, {}, {}, verify=False) == 0
    assert db.query(Job).count() == 2


def test_ingest_keeps_only_the_best_n():
    db = memory_db()
    raws = [raw(f"Odoo Developer {i}", f"https://x.example/jobs/{i}", company=f"Co {i}") for i in range(5)]
    assert _ingest(db, raws, {**DEFAULT_CONFIG, "max_new_per_run": 3}, {}, {}, verify=False) == 3


def test_other_erp_platforms_excluded_unless_odoo_in_title():
    cfg = DEFAULT_CONFIG
    assert not title_relevant("Oracle Techno-Functional Consultant", cfg)[0]
    assert not title_relevant("HCM Techno-Functional Consultant", cfg)[0]
    assert title_relevant("Odoo / Python Developer ERP Development | ERPNext & Frappe", cfg)[0]


def test_board_experience_label_is_used():
    from app.discovery import to_job
    job = to_job(RawJob(title="Odoo Functional Consultant", company="Kudzu", url="https://x/1", source="Shine",
                        description="Implement Odoo", extra={"experience": "4 to 8 Yrs", "aggregator": True}))
    assert job.experience_min_years == 4 and job.experience_text == "4 to 8 Yrs"


def test_robots_wildcards_and_precedence():
    from app.sources.fetch import Robots
    r = Robots("""User-agent: *
        Disallow: /api/*
        Disallow: /*search=
        Disallow: /private$
        Allow: /api/public/*

        User-agent: OtherBot
        Disallow: /
        """)
    assert not r.can_fetch("https://x.com/api/remote-jobs?search=odoo")
    assert not r.can_fetch("https://x.com/jobs?search=odoo")
    assert r.can_fetch("https://x.com/api/public/feed")          # longer Allow wins
    assert not r.can_fetch("https://x.com/private") and r.can_fetch("https://x.com/private/page")
    assert r.can_fetch("https://x.com/remote-jobs")
    mine = Robots("User-agent: *\nDisallow: /\n\nUser-agent: Elakku\nAllow: /\n")
    assert mine.can_fetch("https://x.com/anything")              # a group naming Elakku replaces '*'
    assert Robots("User-agent: *\nDisallow:\n").can_fetch("https://x.com/a")


def test_partner_countries_come_from_the_places_you_would_work():
    from app.sources.odoo_partners import COUNTRIES, countries_for
    profile = {"locations": {"current_working": "Chennai, Tamil Nadu, India",
                             "preferred": ["Remote India", "Dubai / UAE", "Singapore", "Europe", "United Kingdom"]}}
    got = countries_for(profile)
    assert got[0] == COUNTRIES["india"]  # home first: its whole directory is read
    assert {COUNTRIES[c] for c in ("uae", "singapore", "uk", "belgium", "netherlands", "germany")} <= set(got)
    assert len(got) == len(set(got))
    assert countries_for({}) == [COUNTRIES["india"]]


def test_a_careers_page_is_read_to_its_last_page(monkeypatch):
    from types import SimpleNamespace
    from app.sources import odoo_partners as op
    pages = {"https://www.odoo.com/jobs": '<a href="/jobs/odoo-developer-688">x</a> <a href="/jobs/page/2">2</a>',
             "https://www.odoo.com/jobs/page/2": '<a href="/jobs/implementation-consultant-693">y</a>',
             "https://www.odoo.com/jobs/page/3": '<a href="/jobs/never-read-1">z</a>'}
    asked = []

    def fake_get(url, timeout=None):
        asked.append(url)
        return SimpleNamespace(text=pages[url], url=url) if url in pages else None
    monkeypatch.setattr(op, "_get", fake_get)
    jobs = op._listing(op.ODOO_SA)
    assert [j.url for j in jobs] == ["https://www.odoo.com/jobs/odoo-developer-688", "https://www.odoo.com/jobs/implementation-consultant-693"]
    assert "https://www.odoo.com/jobs/page/3" not in asked  # page 2 links to no page 3
    assert all(j.company == "Odoo S.A." for j in jobs)


def test_the_old_one_country_cache_still_counts_as_india(tmp_path, monkeypatch):
    import json
    import time
    from app.sources import odoo_partners as op
    monkeypatch.setattr(op, "CACHE", tmp_path / "partners.json")
    (tmp_path / "partners.json").write_text(json.dumps({"fetched": time.time(), "partners": [{"name": "A", "site": "https://a.in"}]}))
    monkeypatch.setattr(op, "_crawl", lambda country, pages: (_ for _ in ()).throw(AssertionError("no crawl needed")))
    assert op.partner_sites(countries=[op.COUNTRIES["india"]]) == [{"name": "A", "site": "https://a.in"}]


def test_odoos_own_jobs_count_as_odoo_work():
    from app.discovery import DEFAULT_CONFIG, title_relevant
    assert title_relevant("Implementation Consultant", DEFAULT_CONFIG, "Odoo S.A.") == (True, "")
    assert title_relevant("Customer Support Analyst (ERP Support)", DEFAULT_CONFIG, "Odoo S.A.")[0]
    assert not title_relevant("Implementation Consultant", DEFAULT_CONFIG, "Acme Software")[0]  # only Odoo itself
    assert not title_relevant("Sales Consultant", DEFAULT_CONFIG, "Odoo S.A.")[0]  # your exclusions still apply


def test_only_odoos_own_roles_of_your_kind_count():
    from app.discovery import DEFAULT_CONFIG, title_relevant
    assert not title_relevant("Event Organizer", DEFAULT_CONFIG, "Odoo S.A.")[0]


def test_a_job_listed_on_the_careers_page_today_is_never_too_old():
    from datetime import date
    from app import discovery
    from app.sources import RawJob
    cfg = discovery.DEFAULT_CONFIG
    desc = "We are hiring an Odoo developer to build custom modules in Python and PostgreSQL for our clients. " * 4

    def consider(raw):
        s = {"fetched": 0, "relevant": 0, "duplicates": 0, "too_old": 0, "too_senior": 0, "added": 0, "skipped": {}, "below_cut": 0}
        got = discovery._consider(None, raw, cfg, s, {}, [], date(2026, 12, 8), set(), {})
        return got, s["too_old"]
    listed = RawJob(title="Odoo Developer", company="Acme", url="https://acme.in/jobs/odoo-developer-1", source="Odoo partner sites",
                    posted_date=date(2023, 1, 4), description=desc, extra={"listed_now": True})
    board = RawJob(title="Odoo Developer", company="Beta", url="https://board.example/jobs/2", source="Board",
                   posted_date=date(2023, 1, 4), description=desc, extra={})
    assert consider(board) == (None, 1)  # a job board's old posting: too old
    got, too_old = consider(listed)
    assert too_old == 0 and got is not None  # still on the employer's page: kept


def test_a_location_cut_inside_a_tag_is_cleaned():
    from app.sources.odoo_partners import find_location
    page = '<i aria-label="Address"></i><span>Bonn, Germany</span> <div itemprop="address"'
    assert find_location(page, "", "https://x.de/jobs/a-1") == "Bonn, Germany"


def test_exclusions_also_catch_german_and_french_titles():
    from app.discovery import DEFAULT_CONFIG, title_relevant
    for title in ("Bilanzbuchhalter / Steuerfachangestellter (m/w/d) Odoo", "Team Leader avec expérience Odoo",
                  "Chef de projet Odoo", "ERP ProjektleiterIn (m/w/d)", "Stage Odoo développeur", "Werkstudent Odoo"):
        assert not title_relevant(title, DEFAULT_CONFIG)[0], title
    for title in ("Odoo-Functional Consultant Berlin (m/w/d)", "Business Analyst Technico-Fonctionnel Odoo",
                  "Python-Entwickler/Odoo-Entwickler (m/w/d)"):
        assert title_relevant(title, DEFAULT_CONFIG)[0], title
