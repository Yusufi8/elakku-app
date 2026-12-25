"""Ready to send: every job whose CV you approved and haven't applied to yet, with the one thing left to do for each.

Email jobs show the email exactly as it would go out (to, subject, text, attachments) and Send, when sending from your
own Gmail is set up (app/mailer.py), or an email draft to open in your mail app when it isn't. Form jobs (job portals,
company job systems) open the form for the browser extension to fill when you click it; the extension records the
application when you press Submit. Nothing is sent or submitted without your OK: your click, or your approval of a job when you turned on "send email applications when I approve".
"""
import json

from .channels import CHANNELS, detect, mailto


def _files(v) -> dict:
    f = json.loads(v.files_json or "{}")
    return {"cv1": f.get("cv_1page_pdf", ""), "cv2": f.get("cv_2page_pdf", ""), "cover": f.get("cover_pdf", "")}


def ready_jobs(jobs, profile: dict) -> list[dict]:
    """The approved jobs not applied to yet, best match first, each with its channel and what to send."""
    from . import mailer
    rows = []
    for j in jobs:
        v = next((v for v in j.cv_versions if v.status == "Approved"), None)
        if j.status != "Approved" or not v:
            continue
        ch = detect(j)
        key = ch["key"] if ch["key"] in CHANNELS else "company_website"
        from .knockout import check
        row = {"job": j, "cv": v, "channel": ch, "key": key, "files": _files(v),
               "link": ch["url"] or j.job_url, "kind": "email" if key == "email" else "form", "knockouts": check(j, profile)}
        if row["kind"] == "email":
            d = mailer.draft(j, profile)
            row["email"] = {**{k: d[k] for k in ("to", "subject", "body", "blockers")},
                            "files": [p.name for p in d["files"]], "can_send": mailer.ready(),
                            "mailto": mailto(d["to"], d["subject"], d["body"]), "needs_line": "[ADD:" in d["body"]}
        rows.append(row)
    return sorted(rows, key=lambda r: r["job"].score or 0, reverse=True)
