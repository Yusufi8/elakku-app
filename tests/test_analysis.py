"""The AI's second read of a posting: only points it can quote from the posting are kept, it runs here or on your
laptop for the online Elakku (after the forms waiting there), and Odoo's sample job text is cut from partner sites."""
import copy
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import analysis, approve, main, worker
from app.db import Base, Job
from tests.test_resume import PROFILE

POSTING = ("We are hiring an Odoo Developer in Chennai. Requirements: 2+ years of Odoo 16 development, "
           "strong Python and PostgreSQL. You must sign a service agreement of 18 months. "
           "Rotational night shifts apply during go-lives. Knowledge of Tamil is mandatory. " * 2)

ANSWER = {"role": "A mid-level Odoo developer building custom modules.",
          "must_haves": [{"point": "2 years of Odoo 16", "quote": "2+ years of Odoo 16 development"},
                         {"point": "Made up", "quote": "10 years of SAP experience"},
                         {"point": "Too short", "quote": "Odoo"}],
          "watch_outs": [{"point": "18-month bond", "quote": "service   agreement of 18 months"},
                         {"point": "Night shifts", "quote": "Rotational night shifts apply"},
                         {"point": "Night shifts again", "quote": "rotational NIGHT shifts apply"},
                         "not a dict"],
          "ask": ["Is the bond negotiable?", "", 7, "What are the shift hours?", "Q3", "Q4"]}


def test_only_quoted_points_are_kept():
    out = analysis.check(ANSWER, POSTING)
    assert [x["point"] for x in out["must_haves"]] == ["2 years of Odoo 16"]
    assert [x["point"] for x in out["watch_outs"]] == ["18-month bond", "Night shifts"]
    assert out["ask"] == ["Is the bond negotiable?", "What are the shift hours?", "Q3"]
    assert analysis.check("nonsense", POSTING) == {"role": "", "must_haves": [], "watch_outs": [], "ask": []}
    assert analysis.found("“Knowledge of Tamil is mandatory.”", POSTING)


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(approve, "TASKS", tmp_path / "tasks.json")
    monkeypatch.setattr(approve, "SEEN", tmp_path / "seen")
    def dispatch(task_id):
        if next(t for t in approve.tasks() if t["id"] == task_id)["kind"] == "analyse":
            pytest.fail("a read never goes to the cloud browser")
    monkeypatch.setattr("app.cloudbrowser.dispatch", dispatch)
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(e)
    s = sessionmaker(bind=e, expire_on_commit=False)()
    s.add_all([Job(title="Odoo Developer", company="Acme", description=POSTING, status="Verified", score=80),
               Job(title="Odoo Consultant", company="Beta", description=POSTING, status="Verified", score=70),
               Job(title="Odoo Lead", company="Gamma", description="short", status="Verified", score=90),
               Job(title="Odoo Intern", company="Delta", description=POSTING, status="Verified", score=40)])
    s.commit()
    return s


def _ai(monkeypatch, available=True, answer=ANSWER):
    monkeypatch.setattr("app.ai.ai_status", lambda: {"available": available, "model": "qwen2.5:3b",
                                                     "message": "Ollama isn't running."})
    monkeypatch.setattr("app.ai.chat_json", lambda *a, **k: copy.deepcopy(answer))


def test_reads_the_best_new_jobs_here(db, monkeypatch):
    _ai(monkeypatch)
    assert analysis.after_search(db, PROFILE, bar=60) == 2  # not the snippet, not the one under your bar
    acme = db.query(Job).filter(Job.company == "Acme").one()
    r = analysis.load(acme)
    assert r["model"] == "qwen2.5:3b" and [x["point"] for x in r["watch_outs"]] == ["18-month bond", "Night shifts"]
    assert analysis.after_search(db, PROFILE, bar=60) == 0  # read once


def test_the_online_elakku_asks_your_laptop(db, monkeypatch):
    _ai(monkeypatch, available=False)
    monkeypatch.setattr("app.config.HOSTED", True)
    assert analysis.where() == ""  # no laptop has ever connected
    approve.SEEN.write_text("2026-12-15T09:00")
    assert analysis.where() == "laptop"
    assert analysis.after_search(db, PROFILE, bar=60) == 2
    approve.queue(99, "preview")  # a form you're waiting for goes first
    assert approve.take()["kind"] == "preview"
    task = approve.take()
    assert task["kind"] == "analyse"
    payload = approve.task_payload(db, task)
    assert payload["job"]["description"] == POSTING and "fill" not in payload
    approve.task_result(db, task["id"], {"analysis": {**ANSWER, "model": "qwen2.5:3b", "at": "2026-12-15T10:00"}})
    job = db.get(Job, task["job_id"])
    assert [x["point"] for x in analysis.load(job)["must_haves"]] == ["2 years of Odoo 16"]  # checked again online


def test_the_laptop_reads_and_sends_it_back(monkeypatch):
    _ai(monkeypatch)
    sent = []

    class R:
        status_code = 200
        headers = {"x-elakku-next": "1800"}

        def raise_for_status(self):
            pass

        def json(self):
            return {"task": {"id": 3, "kind": "analyse", "job_id": 1},
                    "job": {"title": "Odoo Developer", "company": "Acme", "location": "", "description": POSTING}}
    monkeypatch.setattr(worker.httpx, "get", lambda *a, **k: R())
    monkeypatch.setattr(worker.httpx, "post", lambda url, **k: sent.append((url, k["json"])))
    assert worker.work_once("https://elakku.example", "key")
    url, body = sent[0]
    assert url.endswith("/api/worker/done") and body["task_id"] == 3 and body["analysis"]["role"]
    _ai(monkeypatch, available=False)
    sent.clear()
    worker.work_once("https://elakku.example", "key")
    assert "Ollama" in sent[0][1]["error"]


def test_the_job_page(db, monkeypatch):
    _ai(monkeypatch)
    monkeypatch.setattr(main, "load_profile", lambda: copy.deepcopy(PROFILE))
    main.app.dependency_overrides[main.get_db] = lambda: db
    try:
        c = TestClient(main.app, client=("127.0.0.1", 50000))
        assert "Get a second read" in c.get("/jobs/1").text
        assert "Get a second read" not in c.get("/jobs/3").text  # only a snippet: nothing to read
        r = c.post("/jobs/1/analyse", follow_redirects=False)
        assert r.status_code == 303 and "Read" in r.headers["location"]
        page = c.get("/jobs/1").text
        assert "18-month bond" in page and "service   agreement of 18 months" in page and "Read it again" in page
        assert "10 years of SAP" not in page
    finally:
        main.app.dependency_overrides.clear()


def test_odoos_sample_job_text_is_cut():
    from app.sources.odoo_partners import without_sample
    real = "Odoo Developer\nRequirements:\n- Python\n- Odoo 16"
    sample = ("\n Customer Relationship\n Personal Evolution\n Autonomy\n Responsibilities\n- Lead the entire sales cycle"
              "\n- Achieve monthly sales objectives\n Must Have\n- Valid work permit for Belgium\n Our Product\n Discover")
    assert without_sample(real + sample) == real
    assert without_sample(real) == real
    assert without_sample(real + "\n Responsibilities\n- Lead the entire sales cycle\n- Valid work permit for Belgium") == real


def test_a_saved_result_must_be_this_version():
    job = Job(title="x", company="y", analysis_json=json.dumps({"version": 0, "role": "old"}))
    assert analysis.load(job) is None


def test_the_server_says_how_long_the_laptop_waits():
    from app import worker
    assert worker._next_wait("1800") == 1800 and worker._next_wait(None) == worker.EVERY
    assert worker._next_wait("5") == 30 and worker._next_wait("99999") == 3600 and worker._next_wait("soon") == worker.EVERY


def test_the_laptop_asks_less_often_while_the_online_version_is_down():
    from app import worker
    waits = [worker.EVERY]
    for _ in range(8):
        waits.append(worker._after_error(waits[-1]))
    assert waits[1] == 2 * worker.EVERY and waits[-1] == 1800
    assert worker._next_wait("60") == 60  # one good answer and it's back to what the server says


def test_the_laptop_waits_for_a_waking_website_and_asks_again_soon(monkeypatch):
    """Decision 130: a sleeping Render server takes a minute or two to start and bring its data back; the laptop
    waited 120 s, then 30 minutes, by which time the website was asleep again."""
    import httpx
    from app import worker
    monkeypatch.setattr(worker, "_errors", [0])
    asked = []

    def slow(url, headers=None, timeout=None):
        asked.append(timeout)
        raise httpx.ReadTimeout("timed out")
    monkeypatch.setattr(worker.httpx, "get", slow)
    with pytest.raises(httpx.ReadTimeout):
        worker.work_once("https://elakku.example", "key")
    assert asked == [worker.WAKE_WAIT] and worker.WAKE_WAIT >= 300
    assert worker._wait_after(httpx.ReadTimeout("timed out"), 1800) == worker.EVERY  # that ask woke it: soon again
    assert worker._wait_after(httpx.ReadTimeout("timed out"), worker.EVERY) == 2 * worker.EVERY  # still not: back off
    assert worker._wait_after(httpx.ConnectError("refused"), 2 * worker.EVERY) == 4 * worker.EVERY

    class Ok:
        status_code, headers = 200, {"x-elakku-next": "1800"}

        def raise_for_status(self):
            pass

        def json(self):
            return {}
    monkeypatch.setattr(worker.httpx, "get", lambda url, headers=None, timeout=None: Ok())
    assert not worker.work_once("https://elakku.example", "key") and worker._errors == [0]  # a good answer resets
    assert worker._wait_after(httpx.ConnectError("refused"), 1800) == 1800  # a first refusal isn't a waking server


def test_the_form_filler_works_for_the_online_copy_open_on_this_laptop(monkeypatch):
    from app import worker

    class R:
        def __init__(self, status, body):
            self.status_code, self._body = status, body

        def json(self):
            return self._body
    monkeypatch.setattr(worker.httpx, "get", lambda url, timeout: R(200, {"ok": True, "holder": "laptop"}))
    assert worker._here() == "http://127.0.0.1:8090"
    monkeypatch.setattr(worker.httpx, "get", lambda url, timeout: R(200, {"ok": True, "holder": "server"}))
    assert worker._here() == ""  # something else on that port (e.g. a staging copy): not used

    def down(url, timeout):
        raise worker.httpx.ConnectError("refused")
    monkeypatch.setattr(worker.httpx, "get", down)
    assert worker._here() == ""
