"""Sprint 15: waiting CVs the profile no longer backs are found and made again from it (app/remake.py), since after a
big profile change nearly every waiting CV can be refused at Approve. The approval check itself (app/evidence.py) is replaced here by a stand-in that refuses any CV with "OLD" in it."""
import json
import threading

import pytest

from app import evidence, main, remake, tgui
from app.db import CVVersion, Job
from tests.test_display import client  # noqa: F401  (shared app + in-memory database)

PROFILE = {"name": "Asha Rao", "current_designation": "Odoo Consultant", "employment": [{"title": "Consultant"}],
           "summary": "Odoo consultant.", "preferences": {"remote": True}}


@pytest.fixture(autouse=True)
def _stand_ins(monkeypatch):
    monkeypatch.setattr(evidence, "check_cv", lambda doc, profile: {"problems": 2 if "OLD" in json.dumps(doc) else 0})
    monkeypatch.setattr(remake, "load_profile", lambda: PROFILE)
    remake._MEMO.update(key=None, ids=[], working=False)
    remake._RUN.update(running=False, result=None)


def _waiting(Session, rows):
    """Jobs with one waiting CV each: (job id, line on its CV)."""
    s = Session()
    for jid, line in rows:
        s.add(Job(id=jid, title="Odoo Developer", company=f"Co{jid}", status="Awaiting Review", score=70, description=""))
        s.add(CVVersion(job_id=jid, version=1, base_key="developer", status="Awaiting Review", folder="x",
                        doc_json=json.dumps({"header": {"headline": "Odoo Developer"}, "sections": [line]}),
                        package_json="{}"))
    s.commit()
    return s


def test_the_fingerprint_follows_what_cvs_are_made_from_only():
    a = remake.fingerprint(PROFILE)
    assert a == remake.fingerprint({**PROFILE, "preferences": {"remote": False}})  # not on a CV
    assert a != remake.fingerprint({**PROFILE, "summary": "Odoo consultant and developer."}) and len(a) == 16


def test_only_the_cvs_approving_would_refuse_are_found(client):  # noqa: F811
    _, Session = client
    s = _waiting(Session, [(101, "OLD wording"), (102, "current wording")])
    assert [v.job_id for v in remake.unbacked(s)] == [101]


def test_remaking_makes_a_new_version_from_the_profile_and_tailors_it(client, monkeypatch):  # noqa: F811
    _, Session = client
    s = _waiting(Session, [(111, "OLD one"), (112, "OLD two"), (113, "fine")])
    from app import morning, packages
    made = []

    def fresh(db, job):  # as packages.generate_package does: attached through the relationship, no refresh
        made.append(job.id)
        v = CVVersion(job=job, version=job.cv_versions[0].version + 1, base_key="developer", status="Awaiting Review",
                      folder="y", doc_json=json.dumps({"sections": ["current wording"]}), package_json="{}")
        db.add(v)
        packages.supersede_older(job.cv_versions, v)
        db.commit()
        return v
    monkeypatch.setattr(packages, "generate_package", fresh)
    seen = []

    def tailor(db):  # the morning tailoring: it must see the new versions waiting (28 Dec it saw none)
        todo = [j.id for j in morning.waiting(db) if j.cv_versions[0].version == 2]
        seen.append(todo)
        return [{"job": j, "changed": 3} for j in todo] if len(seen) == 1 else []
    monkeypatch.setattr(morning, "tailor", tailor)
    s.close()
    s = Session(expire_on_commit=False)  # as the app's own sessions are (app/db.py)
    r = remake.remake(s)
    assert sorted(seen[0]) == [111, 112]
    assert sorted(made) == [111, 112] and r == {"made": 2, "failed": 0, "tailored": 2, "still": 0}
    old = s.query(CVVersion).filter_by(job_id=111, version=1).one()
    assert old.status == "Superseded"  # kept, marked replaced
    assert "All waiting CVs can be approved now" in remake.say(r) and "tailored 2" in remake.say(r)


def test_one_that_fails_stays_and_is_counted(client, monkeypatch):  # noqa: F811
    _, Session = client
    s = _waiting(Session, [(121, "OLD")])
    from app import packages

    def broken(db, job):
        raise RuntimeError("PDF maker missing")
    monkeypatch.setattr(packages, "generate_package", broken)
    r = remake.remake(s, tailor=False)
    assert r == {"made": 0, "failed": 1, "tailored": 0, "still": 1}
    assert "1 couldn't be made" in remake.say(r) and "1 still have lines" in remake.say(r)


def test_pages_get_the_count_worked_out_in_the_background(client, monkeypatch):  # noqa: F811
    _, Session = client
    s = _waiting(Session, [(131, "OLD")])
    monkeypatch.setattr(remake, "SessionLocal", Session)
    assert remake.known(s) is None  # being worked out: pages show nothing yet
    for t in threading.enumerate():
        if t.name == "elakku-unbacked":
            t.join(5)
    assert remake.known(s) == 1  # remembered for this profile and these waiting CVs
    monkeypatch.setattr(remake, "load_profile", lambda: {**PROFILE, "summary": "changed"})
    assert remake.known(s) is None  # the profile changed: worked out again


def test_today_offers_the_remake_and_the_button_starts_it(client, monkeypatch):  # noqa: F811
    c, _ = client
    monkeypatch.setattr(main, "_remake_state", lambda db: {"n": 25, "running": False, "result": None})
    html = c.get("/").text
    assert "25 waiting CVs have lines your profile no longer backs" in html and 'action="/cvs/remake"' in html
    started = []
    monkeypatch.setattr(remake, "start", lambda: started.append(1) or True)
    r = c.post("/cvs/remake", follow_redirects=False)
    assert r.status_code == 303 and "Making%20those%20CVs%20again" in r.headers["location"] and started
    monkeypatch.setattr(main, "_remake_state", lambda db: {"n": 0, "running": True, "result": None})
    assert "Making the waiting CVs again from your profile" in c.get("/").text


def test_telegram_remake_and_the_warning_under_review(client, monkeypatch):  # noqa: F811
    _, Session = client
    s = _waiting(Session, [(141, "fine")])
    assert "nothing to make again" in tgui.remake_reply(s)[0]["text"]
    s2 = _waiting(Session, [(142, "OLD")])
    monkeypatch.setattr(remake, "start", lambda: True)
    assert "Making 1 CV again" in tgui.remake_reply(s2)[0]["text"]
    monkeypatch.setattr(tgui, "remake_count", lambda db: 3)
    monkeypatch.setattr(tgui, "cv_messages", lambda job: [{"text": "the CV"}])
    out = tgui.next_review(s2)
    assert "3 waiting CVs have lines your profile no longer backs" in out[-1]["text"] and "/remake" in out[-1]["text"]
    assert "/remake" in tgui.HELP


def test_the_approval_refusal_names_the_remake():
    import inspect
    from app import packages
    assert "/remake" in inspect.getsource(packages.review)


def test_the_server_command_runs_it_in_each_accounts_own_settings(monkeypatch, tmp_path):
    from types import SimpleNamespace
    from app.hosted import jobs
    users = [{"id": 1, "email": "asha@example.test"}, {"id": 2, "email": "ravi@example.test"}]
    monkeypatch.setattr(jobs.store, "users", lambda: users)
    monkeypatch.setattr(jobs, "home", lambda uid: tmp_path / str(uid))
    for u in users:
        (tmp_path / str(u["id"]) / "data").mkdir(parents=True)
        (tmp_path / str(u["id"]) / "data" / "master_profile.json").write_text("{}")
    monkeypatch.setattr(jobs, "env_for", lambda uid: {"ELAKKU_UID": str(uid)})
    ran, said = [], []
    monkeypatch.setattr(jobs, "say", said.append)

    def run(cmd, **kw):
        ran.append((cmd[-1], kw["env"]["ELAKKU_UID"]))
        return SimpleNamespace(stdout="Making 2 CV(s) again from your profile...\nMade 2 CV(s) again. All waiting CVs can be approved now.\n", stderr="")
    monkeypatch.setattr(jobs.subprocess, "run", run)
    assert jobs.remake_all("asha@example.test") == 1 and ran == [("app.remake", "1")]
    assert said[0].startswith("Remake for #1: Making 2 CV(s)") and "can be approved now" in said[0]
    assert jobs.remake_all() == 2


def test_tailor_only(client, monkeypatch, capsys):  # noqa: F811
    from app import morning
    rounds = iter([[{"job": 1, "changed": 2}, {"job": 2, "changed": 0}], [{"job": 3, "changed": 1}], []])
    monkeypatch.setattr(morning, "tailor", lambda db: next(rounds))
    _, Session = client
    monkeypatch.setattr(remake, "SessionLocal", Session)
    monkeypatch.setattr("app.db.init_db", lambda: None)
    assert remake.main(["--tailor"]) == 0
    assert "The AI tailored 2 waiting CV(s)" in capsys.readouterr().out
