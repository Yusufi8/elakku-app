"""Decision 123 (docs/plan-2027-01-sprint15.md, 30 Dec): a site that refuses every page is a failed source, not a quiet
day. On 30 Dec Shine answered 403 to every search page and the morning search said "shine: 0 listings in 9s", so no
warning showed anywhere and the morning message's "failed in its last 2 searches" line could never name it."""
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import discovery
from app.db import Base, DiscoveryRun
from app.sources import fetch, shine

QUERIES = ["odoo-jobs", "erp-developer-jobs"]
SHINE_PAGE = ('<article class="result-card_card x"><meta itemProp="url" content="https://www.shine.com/jobs/odoo-dev/acme/1"/>'
              '<button aria-label="Share Odoo Developer"></button><span class="result-card_company">Acme</span></article>')


@pytest.fixture
def site(monkeypatch):
    """Answers by address: a number is an HTTP status, text is a page, an exception is raised. robots.txt allows all."""
    answers = {}

    def request(url, **kw):
        a = answers.get(url, 404)
        if isinstance(a, Exception):
            raise a
        return fetch.Response(url, 200, a.encode()) if isinstance(a, str) else fetch.Response(url, a, b"")
    monkeypatch.setattr(fetch, "request", request)
    monkeypatch.setattr(fetch, "allowed", lambda url: True)
    monkeypatch.setattr(fetch, "_wait", lambda host: None)
    return answers


@pytest.fixture
def search(monkeypatch):
    """Runs run_discovery() over the given sources into a database of its own; returns the finished run."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine, expire_on_commit=False)
    monkeypatch.setattr(discovery, "SessionLocal", session)
    monkeypatch.setattr(discovery, "is_running", lambda: False)
    monkeypatch.setattr(discovery, "_ingest", lambda db, raws, cfg, stats, details, verify=True: len(raws))

    def run(sources: dict) -> DiscoveryRun:
        monkeypatch.setattr(discovery, "SOURCES", sources)
        monkeypatch.setattr(discovery, "load_config", lambda: {"sources": {
            k: {"enabled": True, "queries": QUERIES} for k in sources}})
        return session().get(DiscoveryRun, discovery.run_discovery("schedule"))
    run.session = session
    return run


def test_a_site_refusing_every_page_is_a_failed_source(site, search, capsys):
    from app.hosted import jobs as hosted_jobs  # here, not at the top: the online settings load on first import
    for q in QUERIES:
        site[shine.BASE + q] = 403
    run = search({"shine": shine.fetch})
    assert run.status == "done"
    assert run.log == ("shine: FAILED (SourceDown: all 2 page(s) failed, the last with HTTP 403 for "
                       "https://www.shine.com/job-search/erp-developer-jobs)")
    assert json.loads(run.stats_json)["shine"]["error"].startswith("SourceDown: all 2 page(s) failed")
    hosted_jobs.report(1, f"2026-12-30 10:04 Search #{run.id} done: 0 new job(s).\n{run.log}")
    assert "Daily search for #1: shine failed: SourceDown: all 2 page(s) failed" in capsys.readouterr().out
    assert discovery.source_trouble(search.session()) == []  # once can be a site's bad hour
    search({"shine": shine.fetch})
    (t,) = discovery.source_trouble(search.session())
    assert t["name"] == "Shine" and t["why"] == "the site refused automatic visits"
    assert discovery.trouble_note(search.session()).startswith(
        "⚠️ Shine failed in its last 2 searches (the site refused automatic visits)")


def test_one_page_working_keeps_the_source_with_a_count(site, search):
    site[shine.BASE + "odoo-jobs"] = SHINE_PAGE
    site[shine.BASE + "erp-developer-jobs"] = 403
    run = search({"shine": shine.fetch})
    assert run.log.startswith("shine: 1 listings in ") and run.log.endswith("s (1 of 2 pages failed)")
    assert discovery._RAN.match(run.log)["err"] is None  # a working search, as far as the warnings go


def test_a_source_that_asked_for_nothing_stays_a_quiet_day(site, search):
    for q in QUERIES:
        site[shine.BASE + q] = 403
    run = search({"shine": shine.fetch, "jooble": lambda cfg: []})  # no key: Jooble asks for nothing
    shine_line, jooble_line = run.log.splitlines()
    assert shine_line.startswith("shine: FAILED (SourceDown:")
    assert jooble_line.startswith("jooble: 0 listings in ")  # Shine's failed pages are not counted against it


def test_the_reason_never_shows_a_keyed_address(site):
    fetch.pages_reset()
    site["https://api.example/jobs?key=SECRET"] = 403
    assert fetch.post_json("https://api.example/jobs?key=SECRET", {"q": "odoo"}, shown="https://api.example/jobs") is None
    site["https://slow.example/jobs"] = TimeoutError("slow")
    assert fetch.get("https://slow.example/jobs") is None
    assert fetch.pages() == {"ok": 0, "failed": 2, "last": "TimeoutError for https://slow.example/jobs"}
    fetch.pages_reset()
    site["https://api.example/jobs?key=SECRET"] = 401
    fetch.post_json("https://api.example/jobs?key=SECRET", {"q": "odoo"}, shown="https://api.example/jobs")
    assert "SECRET" not in fetch.pages()["last"] and fetch.pages()["last"] == "HTTP 401 for https://api.example/jobs"


def test_failed_pages_in_plain_words():
    words = discovery.plain_failure
    assert words("SourceDown: all 6 page(s) failed, the last with HTTP 403 for https://www.shine.com/job-search/odoo-jobs") \
        == "the site refused automatic visits"
    assert words("SourceDown: all 1 page(s) failed, the last with HTTP 429 for https://x.example/") \
        == "the site refused automatic visits"
    assert words("SourceDown: all 1 page(s) failed, the last with HTTP 503 for https://x.example/") == "the site answered 503"
    assert words("SourceDown: all 2 page(s) failed, the last with TimeoutError for https://x.example/") \
        == "the site didn't answer in time"
    assert words("SourceDown: all 2 page(s) failed, the last with URLError for https://x.example/") == "couldn't reach the site"


def test_a_telegram_error_says_its_kind_and_never_the_key():
    import httpx
    from app.telegram import said
    assert said(httpx.ReadTimeout("")) == "ReadTimeout"  # 30 Dec: the log showed a bare "Telegram:"
    assert said(httpx.ConnectError("[Errno -3] Temporary failure in name resolution")) \
        == "ConnectError: [Errno -3] Temporary failure in name resolution"
    assert said(ValueError("Conflict: terminated by other getUpdates request")) == \
        "Conflict: terminated by other getUpdates request"  # Telegram's own words, as before
    leaked = said(httpx.ConnectError("for https://api.telegram.org/bot123456789:AAE-x_Yz/getUpdates"))
    assert "123456789" not in leaked and "AAE-x_Yz" not in leaked and "bot…/getUpdates" in leaked


def test_a_pasted_link_or_address_lookup_stays_out_of_the_sources_tally(site):
    """Known limit (a) of decision 134, closed: on the laptop app the search runs in a thread, and a link pasted
    meanwhile counted in the running source's tally (hiding a refusal, or making a quiet source look failed)."""
    fetch.pages_reset()
    site["https://careers.example/job/1"] = 403
    assert fetch.get("https://careers.example/job/1", count=False) is None
    site["https://careers.example/job/2"] = "<html>a job</html>"
    assert fetch.get("https://careers.example/job/2", count=False)
    assert fetch.pages() == {"ok": 0, "failed": 0, "last": ""}
