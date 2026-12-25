"""Answer memory (app/answers.py): kept from your own answers, matched by wording, never for sensitive questions."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import answers
from app.db import Answer, Base
from tests.test_display import client  # noqa: F401  (shared app + in-memory database)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_an_answer_is_found_again_under_other_wording(db):
    assert answers.learn(db, "Which Odoo versions have you worked with? *", "15, 16 and 17")
    db.commit()
    assert answers.match(db, "Which Odoo versions have you worked with (optional)") == "15, 16 and 17"
    assert answers.match(db, "Which versions of Odoo have you worked with?") == "15, 16 and 17"  # close wording
    assert answers.match(db, "Please tell us: which Odoo versions have you worked with?") == "15, 16 and 17"  # one inside the other
    assert answers.match(db, "Which ERP systems have you used?") is None


def test_opposite_wording_never_shares_an_answer(db):
    answers.learn(db, "Do you require visa sponsorship?", "No")
    db.commit()
    assert answers.match(db, "Do you not require visa sponsorship?") is None
    assert answers.match(db, "Do you require visa sponsorship", options=["Yes", "No"]) == "No"


def test_sensitive_and_profile_questions_are_never_kept(db):
    for q in ("Gender", "What is your date of birth?", "Aadhaar number", "I agree to the privacy policy", "Email", "First name",
              "Are you a veteran?", "Do you have a disability?"):
        assert not answers.learn(db, q, "x"), q
    assert db.query(Answer).count() == 0


def test_answers_about_one_employer_stay_with_it(db):
    answers.learn(db, "Why do you want to work at Acme?", "Acme builds Odoo for factories.", company="Acme")
    answers.learn(db, "Are you willing to travel?", "Yes", company="Acme")
    db.commit()
    assert answers.match(db, "Why do you want to work at Acme?", company="Acme") == "Acme builds Odoo for factories."
    assert answers.match(db, "Why do you want to work at Acme?", company="Beta") is None
    assert answers.match(db, "Are you willing to travel?", company="Beta") == "Yes"  # fits every employer


def test_a_changed_answer_replaces_the_old_one(db):
    answers.learn(db, "Notice period in days", "30")
    answers.learn(db, "Notice period in days", "15")
    db.commit()
    row = db.query(Answer).one()
    assert row.answer == "15" and row.uses == 2


def test_choices_and_ties(db):
    answers.learn(db, "Can you start within 30 days?", "Yes")
    db.commit()
    assert answers.match(db, "Can you start within 30 days?", options=["Yes, I can", "No"]) == "Yes, I can"
    assert answers.match(db, "Can you start within 30 days?", options=["Maybe"]) is None  # not one of the choices
    answers.learn(db, "Can you start within 30 days?", "Yes")
    db.add(Answer(question="Can you start within 30 days", key="can you start within 30 days", answer="No", company=""))
    db.commit()
    assert answers.match(db, "Can you start within 30 days?") is None  # two answers just as close, and different


def test_the_saved_answers_page(client):  # noqa: F811
    client, _ = client
    r = client.post("/answers", data={"question": "Which Odoo versions have you worked with?", "answer": "16 and 17"})
    assert r.status_code == 200 and "Saved." in r.text and "16 and 17" in r.text
    client.post("/answers", data={"question": "Why Acme?", "answer": "Factories.", "company": "Acme"})
    page = client.get("/answers").text
    assert "only for Acme" in page
    refused = client.post("/answers", data={"question": "Date of birth", "answer": "x"}).text
    assert "isn&#39;t one Elakku fills" in refused or "isn't one Elakku fills" in refused
    import re
    first = int(re.search(r'action="/answers/(\d+)"', page).group(1))
    assert "Saved. The next form" in client.post(f"/answers/{first}", data={"answer": "15, 16 and 17"}).text
    assert "Removed." in client.post(f"/answers/{first}", data={"answer": "x", "delete": "1"}).text
