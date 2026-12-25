"""Matching by meaning: worked out once per profile and job (a stand-in model here), shown in words, and measured on
your own Yes and No decisions before it may change a score."""
import json
from types import SimpleNamespace

from app import eval_matching, meaning
from app.db import Job

FULL = "We are hiring an Odoo functional consultant to configure Sales and Inventory for our clients. " * 5


def fake_embed(texts):
    """Close to the profile when the text mentions Odoo; a fixed vector otherwise."""
    return [[1.0, 0.0] if ("odoo" in t.lower()) else [0.6, 0.8] for t in texts]


def test_matches_are_worked_out_once_and_again_when_the_profile_changes(client, monkeypatch, tmp_path):  # noqa: F811
    c, Session = client
    monkeypatch.setattr(meaning, "embed", fake_embed)
    monkeypatch.setattr(meaning, "STATE", tmp_path / "meaning.json")
    s = Session()
    s.add_all([Job(id=301, title="Odoo Consultant", company="A", description=FULL),
               Job(id=302, title="Sales Executive", company="B", description="Sell FMCG products to shops. " * 15)])
    s.commit()
    profile = {"current_designation": "Odoo Developer", "skills": {"technical": ["Python"]}}
    assert meaning.update(s, profile) >= 2
    assert s.get(Job, 301).meaning == 1.0 and s.get(Job, 302).meaning == 0.6
    assert meaning.update(s, profile) == 0  # nothing new: nothing worked out again
    profile["summary"] = "I build Odoo modules."
    assert meaning.update(s, profile) >= 2  # a changed profile: every job again


def test_the_match_in_words_and_never_on_a_snippet():
    assert meaning.level(SimpleNamespace(meaning=0.84, description=FULL)) == "very close to your work"
    assert meaning.level(SimpleNamespace(meaning=0.70, description=FULL)) == "related to your work"
    assert meaning.level(SimpleNamespace(meaning=0.84, description="Odoo Developer at Acme")) == "not enough of the job's text yet"
    assert meaning.level(SimpleNamespace(meaning=None, description=FULL)) == ""


def test_a_missing_model_never_stops_the_daily_search(client, monkeypatch, tmp_path):  # noqa: F811
    c, Session = client
    monkeypatch.setattr(meaning, "STATE", tmp_path / "meaning.json")
    monkeypatch.setattr(meaning, "embed", lambda texts: (_ for _ in ()).throw(OSError("no network")))
    s = Session()
    s.add(Job(id=303, title="Odoo Developer", company="C", description=FULL))
    s.commit()
    assert meaning.update(s, {"current_designation": "x"}) == 0 and s.get(Job, 303).meaning is None


def test_the_measure_is_the_chance_a_yes_ranks_above_a_no(capsys, monkeypatch):
    assert eval_matching.auc([(0.9, True), (0.8, True), (0.3, False), (0.2, False)]) == 1.0
    assert eval_matching.auc([(0.5, True), (0.5, False)]) == 0.5
    monkeypatch.setattr(eval_matching, "SessionLocal", lambda: _EmptyDB())
    eval_matching.main([])
    assert "Not enough decisions yet" in capsys.readouterr().out


class _EmptyDB:
    def query(self, *_):
        return self

    def filter(self, *_):
        return self

    def all(self):
        return []


from tests.test_display import client  # noqa: E402,F401  (shared app + in-memory database)
