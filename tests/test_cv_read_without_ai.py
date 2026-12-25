"""Reading a CV without AI (online there's often none): its headings, then each job's title, company, dates and
lines, copied word for word for the person to check."""
from pathlib import Path

from app import cvimport

SAMPLE = (Path(__file__).parent / "sample_cv.txt").read_text()

# The layout Elakku's own CVs and many PDF exports use: title and dates on one line, the company under it.
PDF_LAYOUT = """Asha Rao
Chennai, India | +91 90000 00000 | asha@example.com

PROFESSIONAL EXPERIENCE
Odoo Developer                                                     Apr 2025 – Present
Acme Software Private Limited (Acme Global) · Coimbatore, India
 • Built a purchase approval flow in Odoo 17 with email approvals and an RFQ price
   check for buyers.
 • Trained users on Inventory.
Junior Developer                                                   Jul 2023 – Mar 2025
Beta Infotech Pvt Ltd · Chennai, India
 • Fixed invoice reports in QWeb.

SKILLS
Odoo development        Odoo 17 · QWeb · XML
Backend                 Python · PostgreSQL

EDUCATION
Bachelor of Computer Applications (BCA), Anna University, Chennai          2020-2023
"""


def test_a_plain_cv_is_read_in_full():
    f, notes = cvimport.rule_fields(SAMPLE)
    assert f["current_designation"] == "Python Developer" and f["location"] == "Bengaluru, Karnataka, India"
    acme, bright = f["employment"]
    assert (acme["title"], acme["company"], acme["location"], acme["start"], acme["end"]) == \
        ("Python Developer", "Acme Analytics Pvt Ltd", "Bengaluru", "2024-06", None)
    assert [h["text"] for h in acme["highlights"]][0] == "Built REST APIs in Django and FastAPI used by the sales dashboard."
    assert (bright["title"], bright["start"], bright["end"]) == ("Software Engineering Intern", "2024-01", "2024-05")
    assert f["education"] == [{"degree": "B.E. Computer Science", "institution": "Anna University", "years": "2020 – 2024"}]
    assert "FastAPI" in f["skills"] and "pytest" in f["skills"]
    assert f["projects"][0]["name"] == "Expense Tracker" and f["summary"].startswith("Python developer with two years")
    assert "2 job(s)" in notes[0] and "copied from your CV" in notes[0]


def test_a_pdf_layout_with_wrapped_lines_and_group_labels():
    f, _ = cvimport.rule_fields(PDF_LAYOUT)
    acme, beta = f["employment"]
    assert acme["company"] == "Acme Software Private Limited (Acme Global)" and acme["title"] == "Odoo Developer"
    assert acme["highlights"][0]["text"] == ("Built a purchase approval flow in Odoo 17 with email approvals and an RFQ price "
                                            "check for buyers.")  # a wrapped line stays one line
    assert len(acme["highlights"]) == 2 and beta["title"] == "Junior Developer" and beta["end"] == "2025-03"
    assert f["skills"] == ["Odoo 17", "QWeb", "XML", "Python", "PostgreSQL"]  # "Odoo development" is a label, not a skill
    assert f["education"][0]["institution"] == "Anna University" and f["education"][0]["years"] == "2020-2023"


def test_without_ai_the_import_uses_the_headings(monkeypatch):
    monkeypatch.setattr(cvimport.ai, "ai_status", lambda: {"available": False, "message": "No AI."})
    profile, notes = cvimport.build_draft({"name": "", "contact": {}, "skills": {}}, SAMPLE)
    assert profile["name"] == "Priya Raman" and profile["contact"]["email"] == "priya.raman@example.com"
    assert [j["company"] for j in profile["employment"]] == ["Acme Analytics Pvt Ltd", "Bright Labs"]
    assert profile["summary"].startswith("Python developer") and "headings" in notes[0]


def test_every_cv_is_read_back_the_way_a_hiring_system_does():
    from app.cvcheck import read_back
    profile = {"employment": [{"company": "Acme Software Private Limited (Acme Global)", "title": "Odoo Developer", "start": "2025-04"},
                              {"company": "Beta Infotech Pvt Ltd", "title": "Junior Developer", "start": "2023-07"}],
               "skills": {"technical": ["Python"]}, "education": [{"degree": "BCA"}]}
    assert read_back(PDF_LAYOUT, profile) == []
    no_dates = PDF_LAYOUT.replace("Jul 2023 – Mar 2025", "")
    assert read_back(no_dates, profile) == ["Beta Infotech Pvt Ltd: the job doesn't come back as a job (title, company and dates together)."]
    wrong = PDF_LAYOUT.replace("Apr 2025 – Present", "May 2025 – Present")
    assert "start date doesn't come back as 2025-04" in read_back(wrong, profile)[0]


def test_the_cvs_own_summary_is_kept_when_the_ai_reads_the_rest(monkeypatch):
    text = PDF_LAYOUT.replace("PROFESSIONAL EXPERIENCE", "SUMMARY\nFunctional consultant with 4 years of ERP projects.\n\n"
                                                         "PROFESSIONAL EXPERIENCE")
    monkeypatch.setattr(cvimport, "ai_fields", lambda t: ({"employment": [], "skills": ["SQL"]}, []))
    draft, _ = cvimport.build_draft({"contact": {}}, text)
    assert draft["summary"] == "Functional consultant with 4 years of ERP projects."
