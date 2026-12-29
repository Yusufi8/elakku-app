"""The website starts the daily search itself whenever it's awake, stays awake on Render while it runs, and the hourly
replies check no longer waits a day behind it (decision 122)."""
import asyncio
import threading
from datetime import date

import pytest

from app.hosted import gateway, sync


@pytest.fixture
def gw(tmp_path, monkeypatch):
    monkeypatch.setattr(gateway, "SEARCH_HERE_FILE", tmp_path / "search-here-until.txt")
    monkeypatch.delenv("ELAKKU_SEARCH_HERE_UNTIL", raising=False)
    monkeypatch.setattr(sync, "_state", {"signature": None, "squashed": "", "saved": ""})
    monkeypatch.setattr(sync, "HOLDER", sync.MAIN)
    monkeypatch.setattr(gateway, "SERVER_SEARCHES", True)
    monkeypatch.setitem(gateway.SEARCH, "running", False)
    return gateway


def test_the_website_searches_by_itself_with_no_date(gw, monkeypatch):
    assert gw.search_here_until() is None
    assert gw.searches_here(today=date(2027, 1, 1)) and gw.searches_here(today=date(2027, 6, 1))
    assert "whenever it's awake" in gw.search_here_why()
    monkeypatch.setattr(gw, "SERVER_SEARCHES", False)  # ELAKKU_SERVER_SEARCHES=0: GitHub's run alone, as before
    assert not gw.searches_here(today=date(2027, 1, 1))


def test_a_laptop_copy_still_needs_its_date_and_steps_back_when_the_website_is_back(gw, monkeypatch):
    monkeypatch.setattr(sync, "HOLDER", "laptop")
    assert not gw.searches_here(today=date(2026, 12, 30))
    gw.SEARCH_HERE_FILE.write_text("2027-01-01")
    assert gw.searches_here(today=date(2026, 12, 30)) and "until 2027-01-01" in gw.search_here_why()
    sync._state["blocked"] = sync.MAIN
    assert not gw.searches_here(today=date(2026, 12, 30))


def test_the_website_doesnt_search_while_githubs_run_holds_the_data(gw):
    sync._state.update(handed_over=1.0, blocked="github")
    assert not gw.searches_here(today=date(2027, 1, 1))


def run_round(gw, monkeypatch, starts=True):
    """One hourly round with a search round that ends a moment after it starts (or one someone else started)."""
    calls = []
    monkeypatch.setattr(gw, "SEARCH_POLL", 0.01)
    monkeypatch.setattr(gw, "acts_here", lambda: True)
    monkeypatch.setattr(gw.sync, "enabled", lambda: False)
    monkeypatch.setattr(gw.jobs, "replies_all", lambda: calls.append(("replies", gw.SEARCH["running"])))

    def start():
        if not starts:
            gw.SEARCH["running"] = True  # GitHub's run is searching
            return False
        gw.SEARCH["running"] = True
        calls.append(("search", True))
        threading.Timer(0.05, lambda: gw.SEARCH.update(running=False)).start()
        return True
    monkeypatch.setattr(gw, "start_search", start)
    asyncio.run(gw.hourly_round())
    return calls


def test_the_replies_check_runs_after_this_hours_search_round(gw, monkeypatch):
    # It was skipped every hour on the laptop copy (26-29 Dec), so employers' replies came once a day
    assert run_round(gw, monkeypatch) == [("search", True), ("replies", False)]


def test_no_replies_check_while_a_search_someone_else_started_runs(gw, monkeypatch):
    assert run_round(gw, monkeypatch, starts=False) == []


def test_render_stays_awake_while_the_search_runs():
    seen, stop = [], threading.Event()

    def get(url, timeout):
        seen.append(url)
        if len(seen) == 2:
            raise OSError("offline for a moment")  # not the end: the next visit may work
        if len(seen) == 3:
            stop.set()
    visits = gateway._keep_awake(stop, url="https://elakku.example", every=0.01, get=get)
    assert seen == ["https://elakku.example/healthz"] * 3 and visits == 2
    assert gateway._keep_awake(threading.Event(), url="", every=0.01) == 0  # not on Render: never


def test_the_keep_awake_visits_start_only_on_render_and_stop_with_the_search(monkeypatch):
    started, stops = [], []

    class FakeThread:
        def __init__(self, target, args, name, daemon):
            started.append(name)
            stops.append(args[0])

        def start(self):
            pass
    monkeypatch.setattr(gateway.jobs, "search_all", lambda: None)
    monkeypatch.setattr(gateway.threading, "Thread", FakeThread)
    monkeypatch.setattr(gateway, "KEEP_AWAKE_URL", "")
    gateway._search_everyone()
    assert started == []  # the laptop copy: its public address is the website's, never woken from here
    monkeypatch.setattr(gateway, "KEEP_AWAKE_URL", "https://elakku.example")
    gateway._search_everyone()
    assert started == ["keep-awake"] and stops[0].is_set() and not gateway.SEARCH["running"]
