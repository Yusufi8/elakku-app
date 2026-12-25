"""CSV and Excel exports of the tracker."""
import csv
import io

from openpyxl import Workbook
from openpyxl.utils import get_column_letter

COLUMNS = [
    ("id", "#"), ("company", "Company"), ("title", "Position"), ("location", "Location"),
    ("work_arrangement", "Work arrangement"), ("score", "Match score"), ("recommendation", "Recommendation"),
    ("status", "Status"), ("salary_text", "Salary (as advertised)"), ("experience_text", "Experience asked"),
    ("posted_date", "Posted"), ("job_url", "Job URL"), ("apply_url", "Apply URL"), ("verify_state", "Link check"),
    ("cv_version", "CV version"), ("applied_date", "Applied"), ("recruiter_contact", "Recruiter contact"),
    ("interview_dates", "Interview dates"), ("follow_up_date", "Follow-up"), ("salary_offered", "Salary offered"),
    ("source", "Source"), ("notes", "Notes"),
]


def _row(job) -> list:
    values = []
    for attr, _ in COLUMNS:
        v = getattr(job, attr)
        values.append("" if v is None else v)
    return values


def to_csv(jobs) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([label for _, label in COLUMNS])
    for job in jobs:
        w.writerow([str(v) for v in _row(job)])
    return buf.getvalue()


def to_xlsx(jobs) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Applications"
    ws.append([label for _, label in COLUMNS])
    for job in jobs:
        ws.append(_row(job))
    for i, (_, label) in enumerate(COLUMNS, start=1):
        ws.column_dimensions[get_column_letter(i)].width = max(10, min(45, len(label) + 6))
    ws.freeze_panes = "A2"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
