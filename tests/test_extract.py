from app.extract import extract, parse_experience, parse_salary, parse_sponsorship, split_sections


def test_experience_ranges():
    assert parse_experience("We need 2–4 years of proven experience")[1] == 2
    assert parse_experience("Minimum 1 year of Odoo development")[1] == 1
    assert parse_experience("3+ years in Python")[1] == 3
    assert parse_experience("Freshers welcome")[1] == 0
    assert parse_experience("Great team culture")[1] is None


def test_salary_monthly_inr():
    text, cur, low, high = parse_salary("Compensation: 30,000.00 - 70,000.00 per month")
    assert cur == "INR" or cur == ""
    assert low == 360_000 and high == 840_000


def test_salary_lpa_and_foreign():
    _, cur, low, high = parse_salary("CTC ₹4 - 6 LPA")
    assert cur == "INR" and low == 400_000 and high == 600_000
    _, cur, low, high = parse_salary("Salary AED 8,000 - 12,000 per month")
    assert cur == "AED" and high == 144_000


def test_salary_ignores_years():
    assert parse_salary("2-4 years of experience")[0] == ""


def test_work_arrangement():
    from app.extract import parse_work_arrangement
    assert parse_work_arrangement("Fully remote role across India") == "remote"
    assert parse_work_arrangement("Hybrid: 3 days in office") == "hybrid"
    assert parse_work_arrangement("Work from office, Chennai") == "onsite"
    assert parse_work_arrangement("Benefits: work from home. Work Location: In person") == "unknown"


def test_sponsorship_phrases():
    assert parse_sponsorship("We are unable to sponsor visas.")[0] == "not_offered"
    assert parse_sponsorship("Candidates must have the right to work in the UK")[0] == "not_offered"
    assert parse_sponsorship("Visa sponsorship and relocation assistance provided")[0] == "offered"
    assert parse_sponsorship("Visa sponsorship and relocation assistance provided")[1] == "offered"


def test_required_vs_preferred():
    jd = "Requirements\nStrong Python and Odoo ORM\nPostgreSQL\nNice to have\nDocker\nOWL framework"
    req, pref = split_sections(jd)
    assert "Docker" in pref and "Python" in req
    ex = extract(jd, "Odoo Developer")
    assert "python" in ex.required_skills and "docker" in ex.preferred_skills
    assert ex.mentions_odoo


def test_what_a_job_says_it_does_not_need_is_only_a_plus():
    ex = extract("Run UAT and train users.\nPython is not required. This is a functional role.", "Odoo Implementation Executive")
    assert "python" not in ex.required_skills and "python" in ex.preferred_skills
    ex = extract("Python is a must; Odoo knowledge not mandatory.")
    assert ex.required_skills == ["python"] and ex.preferred_skills == ["odoo"]
    assert "user training" in extract("You will train the warehouse users before go-live.").required_skills
