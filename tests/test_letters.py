"""Application answers: visa, salary, notice period, relocation, by job country."""
from types import SimpleNamespace

from tests.test_resume import PROFILE as BASE
from app.letters import application_answers

VISA = "Do you need visa sponsorship?"
PROFILE = dict(
    BASE,
    locations={"current_working": "Coimbatore, Tamil Nadu, India", "preferred": ["Chennai", "Remote India"]},
    compensation={"currency": "INR", "current_monthly_take_home": None, "current_annual_ctc": None,
                  "current_ctc_answer": "I would prefer to discuss compensation during the interview process.",
                  "expected_india_answer": "₹5 LPA or above", "expected_international": None},
    application_facts={"notice_period": "Immediate joiner", "authorized_to_work_in": ["India"]},
)


def job(location, arrangement="onsite", description="Python, Odoo ORM", currency=""):
    return SimpleNamespace(title="Odoo Developer", company="Acme", location=location, work_arrangement=arrangement,
                           description=description, salary_currency=currency, salary_text="")


def qa(j, profile=PROFILE):
    return application_answers(profile, j)


def test_indian_job_has_no_visa_question_but_answers_if_asked():
    r = qa(job("Chennai, India"))
    assert VISA not in r["answers"]
    assert r["if_asked"][VISA].startswith("No")
    assert r["if_asked"]["Are you authorized to work in India?"].startswith("Yes")


def test_abroad_job_answers_yes_with_exact_wording():
    r = qa(job("Dubai, UAE", currency="AED"))
    assert r["answers"][VISA] == ("Yes. I am currently based in India and would require employment visa sponsorship "
                                  "to work in the advertised country.")


def test_international_remote_allowed_from_india_says_no_visa():
    r = qa(job("Remote, Netherlands", "remote", "Open to candidates based in India.", "EUR"))
    assert r["answers"][VISA].startswith("No")
    assert "remotely from Coimbatore" in r["answers"]["Are you willing to relocate?"]


def test_unclear_remote_is_flagged_for_manual_check():
    r = qa(job("Remote", "remote", "Odoo developer"))
    assert r["answers"][VISA].startswith("[CHECK")


def test_salary_india():
    assert "₹5 LPA or above" in qa(job("Chennai, India"))["answers"]["Expected salary"]


def test_salary_abroad_is_not_converted_from_inr():
    ans = qa(job("Dubai, UAE", currency="AED"))["answers"]["Expected salary"]
    assert ans.startswith("[ADD") and "LPA" not in ans and "₹" not in ans


def test_salary_abroad_uses_approved_international_range():
    profile = dict(PROFILE, compensation=dict(PROFILE["compensation"], expected_international={"UAE": "AED 6,000-8,000 per month"}))
    assert qa(job("Dubai, UAE", currency="AED"), profile)["answers"]["Expected salary"] == "AED 6,000-8,000 per month"


def test_current_ctc_and_notice_period():
    a = qa(job("Chennai, India"))["answers"]
    assert a["Current salary (CTC)"] == "I would prefer to discuss compensation during the interview process."
    assert a["Notice period"] == "I am an immediate joiner."


def test_relocation_by_location():
    assert "No relocation" in qa(job("Coimbatore, India"))["answers"]["Are you willing to relocate?"]
    assert "relocating to Chennai" in qa(job("Chennai, India"))["answers"]["Are you willing to relocate?"]
    assert "remote" in qa(job("Remote, India", "remote"))["answers"]["Are you willing to relocate?"]
    assert "visa sponsorship" in qa(job("Singapore"))["answers"]["Are you willing to relocate?"]


def test_the_letter_and_email_are_ready_to_send_without_a_line_to_write():
    from types import SimpleNamespace
    from app.letters import _generic_email, _why_line, cover_letter
    from app.resume import build_cv
    job = SimpleNamespace(title="Odoo Developer", company="Acme", description="Odoo developer with Python.", location="Chennai")
    cv, _ = build_cv(PROFILE, "developer", 2, job.title, job.description)
    letter, email = cover_letter(PROFILE, job, cv), _generic_email(PROFILE, job, cv)["body"]
    assert "[ADD" not in letter and _why_line(PROFILE, job) in letter and "Acme" in _why_line(PROFILE, job)
    assert "[ADD" not in email and "interested in the Odoo Developer role at Acme. Please find my CV attached." in email
