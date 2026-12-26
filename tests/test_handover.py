"""GitHub's daily search and the laptop copy take turns with the data (app/hosted/sync.py: ask_handover, step_aside):
on 25 Dec two of three daily runs searched nothing because the laptop copy held the data. A folder stands in for the
Hugging Face dataset; two "copies" are the same process with a different HOLDER."""
import time

import pytest

from app.hosted import sync


@pytest.fixture
def store(tmp_path, monkeypatch):
    r = sync.FolderRemote(str(tmp_path / "dataset"))
    monkeypatch.setattr(sync, "remote", lambda: r)
    monkeypatch.setattr(sync, "enabled", lambda: True)
    monkeypatch.setattr(sync, "RESTORED", tmp_path / "restored.txt")
    monkeypatch.setattr(sync, "STARTED", tmp_path / "started.txt")
    monkeypatch.setattr(sync, "_state", {"signature": ("same",), "squashed": "", "saved": ""})
    monkeypatch.setattr(sync, "signature", lambda: ("same",))
    monkeypatch.setattr(sync, "save", lambda force=False: None)
    return r


def as_copy(monkeypatch, holder):
    monkeypatch.setattr(sync, "HOLDER", holder)


def test_the_laptop_steps_aside_for_githubs_search_and_comes_back_with_its_result(store, monkeypatch):
    as_copy(monkeypatch, "laptop")
    sync.take_lease(store)
    sync.RESTORED.write_text("snapshot-20261225-080000-000000.tar.gz.locked")
    store.put({"snapshot-20261225-080000-000000.tar.gz.locked": b"x"}, [])

    as_copy(monkeypatch, "github")
    assert sync.held_by_other(store) == "laptop"
    sync.ask_handover(store)

    as_copy(monkeypatch, "laptop")
    assert sync.handover_asked(store) == "github"
    assert sync.handover_asked(store) == ""  # answered once
    sync.step_aside("github", store)
    assert sync.blocked() == "github"

    as_copy(monkeypatch, "github")
    assert sync.held_by_other(store) == ""  # free: GitHub restores, searches and saves
    sync.take_lease(store)

    as_copy(monkeypatch, "laptop")
    assert not sync.can_follow()  # GitHub still writes
    as_copy(monkeypatch, "github")
    store.put({"snapshot-20261225-091000-000000.tar.gz.locked": b"y"}, [])  # its result
    sync.give_up_lease(store)

    as_copy(monkeypatch, "laptop")
    assert sync.can_follow()  # newer data and nothing unsaved here: start again with it


def test_without_newer_data_the_laptop_waits_then_takes_it_back_after_an_hour(store, monkeypatch):
    as_copy(monkeypatch, "github")
    sync.ask_handover(store)  # and then GitHub never finishes (its run died): the request stays
    as_copy(monkeypatch, "laptop")
    sync.RESTORED.write_text("snapshot-20261225-080000-000000.tar.gz.locked")
    store.put({"snapshot-20261225-080000-000000.tar.gz.locked": b"x"}, [])
    sync.step_aside("github", store)
    assert not sync.can_follow()  # GitHub hasn't saved yet
    sync._state["handed_over"] = time.time() - (sync.FOLLOW_AFTER_HANDOVER * 60 + 1)
    assert sync.can_follow()
    assert sync.took_back() == "timeout"


def test_when_githubs_search_saves_nothing_the_laptop_starts_again_at_once(store, monkeypatch):
    """26 Dec: GitHub's search had nothing new to save, so no newer snapshot came, and the laptop copy waited an hour."""
    as_copy(monkeypatch, "laptop")
    sync.take_lease(store)
    sync.RESTORED.write_text("snapshot-20261225-080000-000000.tar.gz.locked")
    store.put({"snapshot-20261225-080000-000000.tar.gz.locked": b"x"}, [])
    as_copy(monkeypatch, "github")
    sync.ask_handover(store)
    as_copy(monkeypatch, "laptop")
    assert sync.handover_asked(store) == "github"
    sync.step_aside("github", store)
    assert not sync.can_follow()  # GitHub hasn't started yet: its request is still there
    as_copy(monkeypatch, "github")
    sync.take_lease(store)  # restores and searches
    as_copy(monkeypatch, "laptop")
    assert not sync.can_follow()  # it's still writing
    as_copy(monkeypatch, "github")
    sync.give_up_lease(store)  # "Nothing new to save.", then fallback's finally
    as_copy(monkeypatch, "laptop")
    assert not sync.can_follow()  # lease free but the request still there: it may still save
    as_copy(monkeypatch, "github")
    sync.handover_done(store)
    as_copy(monkeypatch, "laptop")
    assert sync.can_follow()
    assert sync.took_back() == "nothing new"


def test_an_old_or_own_request_is_ignored(store, monkeypatch):
    import json
    from datetime import datetime, timedelta, timezone
    as_copy(monkeypatch, "laptop")
    old = (datetime.now(timezone.utc) - timedelta(minutes=sync.HANDOVER_MINUTES + 1)).isoformat(timespec="seconds")
    store.put({sync.HANDOVER: json.dumps({"by": "github", "at": old}).encode()}, [])
    assert sync.handover_asked(store) == ""
    sync.ask_handover(store)  # its own
    assert sync.handover_asked(store) == ""


def test_changes_made_while_stepped_aside_are_never_overwritten(store, monkeypatch):
    as_copy(monkeypatch, "laptop")
    sync.RESTORED.write_text("snapshot-20261225-080000-000000.tar.gz.locked")
    sync.step_aside("github", store)
    store.put({"snapshot-20261225-091000-000000.tar.gz.locked": b"y"}, [])
    monkeypatch.setattr(sync, "signature", lambda: ("changed here",))
    assert not sync.can_follow()  # the pages say so; the owner decides


def test_while_stepped_aside_the_laptop_copy_is_paused(store, monkeypatch, tmp_path):
    import os
    os.environ.setdefault("ELAKKU_HOSTED_ROOT", str(tmp_path / "hosted"))
    from fastapi.testclient import TestClient
    from app.hosted import gateway
    as_copy(monkeypatch, "laptop")
    assert not sync.paused()
    sync.step_aside("github", store)
    assert sync.paused()
    client = TestClient(gateway.app)
    r = client.get("/login")
    assert r.status_code == 503 and "Back in a few minutes" in r.text and r.headers["retry-after"] == "60"
    assert client.get("/healthz").status_code != 503  # the health check still answers


def test_a_copy_started_from_the_searchs_result_doesnt_answer_the_same_request_again(store, monkeypatch, tmp_path):
    """25 Dec, after the second live test: the restarted laptop copy read GitHub's request again and waited an hour."""
    as_copy(monkeypatch, "github")
    sync.ask_handover(store)
    as_copy(monkeypatch, "laptop")
    from datetime import datetime, timedelta, timezone
    later = (datetime.now(timezone.utc) + timedelta(minutes=3)).strftime(sync.STAMP)
    sync.STARTED.write_text(f"{sync.PREFIX}{later}{sync.SUFFIX}")  # GitHub's result, saved after its request
    assert sync.handover_asked(store) == ""
    earlier = (datetime.now(timezone.utc) - timedelta(minutes=3)).strftime(sync.STAMP)
    sync.STARTED.write_text(f"{sync.PREFIX}{earlier}{sync.SUFFIX}")  # started before the request: still answers it
    assert sync.handover_asked(store) == "github"


def test_github_withdraws_its_request_once_saved_or_given_up(store, monkeypatch):
    as_copy(monkeypatch, "github")
    sync.ask_handover(store)
    assert sync.HANDOVER in store.names()
    sync.handover_done(store)
    assert sync.HANDOVER not in store.names()
    sync.handover_done(store)  # nothing to withdraw: harmless
    as_copy(monkeypatch, "laptop")
    assert sync.handover_asked(store) == ""


def test_taking_the_data_back_after_an_hour_says_so(store, monkeypatch):
    as_copy(monkeypatch, "laptop")
    sync.step_aside("github", store)
    assert sync.took_back() == ""
    sync._state["handed_over"] = time.time() - (sync.FOLLOW_AFTER_HANDOVER * 60 + 1)
    assert sync.took_back() == "timeout"
