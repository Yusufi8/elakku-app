"""Offers outside India: compared in your own currency, Gulf pay without income tax, amounts read per currency, and a
reminder before the reply-by date."""
import copy
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import automations, main, offers
from app.db import Base, Job
from tests.test_resume import PROFILE


def _job(company, offer: offers.Offer, title="Odoo Developer"):
    return SimpleNamespace(id=hash(company) % 1000, company=company, title=title, offer_json=offers.dump(offer))


def test_offers_are_ranked_in_your_currency():
    dubai = _job("Dubai Co", offers.Offer(ctc=120000, currency="AED"))
    chennai = _job("Chennai Co", offers.Offer(ctc=1200000, currency="INR"))
    london = _job("London Co", offers.Offer(ctc=30000, currency="GBP"))
    rows = offers.compare([chennai, london, dubai], "INR")
    assert [r["job"].company for r in rows] == ["London Co", "Dubai Co", "Chennai Co"]
    by = {r["job"].company: r for r in rows}
    assert by["Dubai Co"]["kind"] == "in hand (no income tax there)" and by["Dubai Co"]["month"] == 10000
    assert by["London Co"]["kind"] == "before tax" and by["Chennai Co"]["kind"] == "in hand"
    assert offers.compare([dubai], "AED")[0]["mine"] == 10000


def test_the_reply_asks_in_the_offers_own_currency():
    p = copy.deepcopy(PROFILE)
    p["application_facts"] = {"authorized_to_work_in": ["UAE"]}
    p.setdefault("compensation", {})["expected_india_min_annual"] = 150000  # what you expect where you live: AED here
    job = SimpleNamespace(title="Odoo Developer", company="Dubai Co", description="Odoo, Python", location="Dubai, UAE")
    text = offers.negotiation(job, offers.Offer(ctc=120000, currency="AED"), p, [])["text"]
    assert "AED 150,000" in text and "CTC" not in text and "LPA" not in text
    other = offers.negotiation(job, offers.Offer(ctc=30000, currency="GBP"), p, [])["text"]
    assert "hoping for" not in other  # a home expectation isn't a figure for another currency


@pytest.fixture
def db(monkeypatch, tmp_path):
    monkeypatch.setattr(automations, "SENT", tmp_path / "sent.json")
    e = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(e)
    return sessionmaker(bind=e, expire_on_commit=False)()


def test_an_offer_in_dirhams_is_read_as_written(db, monkeypatch):
    job = Job(title="Odoo Developer", company="Dubai Co", status="Interview Completed")
    db.add(job)
    db.commit()
    main.app.dependency_overrides[main.get_db] = lambda: db
    try:
        c = TestClient(main.app, client=("127.0.0.1", 50000))
        c.post(f"/jobs/{job.id}/offer", data={"ctc": "120k", "currency": "aed", "deadline": "20 Dec"})
        o = offers.load(db.get(Job, job.id))
        assert (o.ctc, o.currency) == (120000, "AED") and db.get(Job, job.id).salary_offered == "AED 120,000"
        r = c.post(f"/jobs/{job.id}/offer", data={"ctc": "lots", "currency": "AED"}, follow_redirects=False)
        assert "Offer%20not%20saved" in r.headers["location"]
    finally:
        main.app.dependency_overrides.clear()


def test_a_reminder_before_the_reply_by_date(db, monkeypatch):
    today = date(2026, 12, 14)
    soon = Job(title="Odoo Developer", company="Soon Co", status="Offer Received",
               offer_json=offers.dump(offers.Offer(ctc=1, deadline=(today + timedelta(days=1)).isoformat())))
    later = Job(title="Odoo Developer", company="Later Co", status="Offer Received",
                offer_json=offers.dump(offers.Offer(ctc=1, deadline="30 Dec 2026")))
    vague = Job(title="Odoo Developer", company="Vague Co", status="Offer Received",
                offer_json=offers.dump(offers.Offer(ctc=1, deadline="end of the week")))
    db.add_all([soon, later, vague])
    db.commit()
    out = automations.offer_deadlines(db, today)
    assert len(out) == 1 and "Soon Co" in out[0]["text"] and "tomorrow" in out[0]["text"]
    assert automations.offer_deadlines(db, today) == []  # once
    assert "today" in automations.offer_deadlines(db, today + timedelta(days=1))[0]["text"]
