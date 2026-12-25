"""How you apply for a job, and what each way of applying needs.

The channel is detected from the job's links and description; you can always
change it. Each channel says which CV format to use (your rule: 1-page ATS CV
for job portals and company job systems, 2-page CV for company-website uploads
and email), whether a cover letter fits, and the steps to follow.
"""
import re
from urllib.parse import quote

ATS_HOSTS = {
    "greenhouse": "Greenhouse", "lever.co": "Lever", "ashbyhq": "Ashby", "myworkdayjobs": "Workday",
    "workday": "Workday", "smartrecruiters": "SmartRecruiters", "keka.com": "Keka", "zohorecruit": "Zoho Recruit",
    "darwinbox": "Darwinbox", "freshteam": "Freshteam", "recruitee": "Recruitee", "breezy.hr": "Breezy",
    "bamboohr": "BambooHR", "workable": "Workable", "jobvite": "Jobvite", "icims": "iCIMS", "teamtailor": "Teamtailor",
    "successfactors": "SuccessFactors", "taleo": "Taleo", "gohire": "GoHire", "jobs.personio": "Personio",
}
PORTALS = {"linkedin.com": "linkedin", "naukri.com": "naukri", "indeed.": "indeed", "shine.com": "shine",
           "cutshort.io": "cutshort", "foundit.": "foundit", "glassdoor.": "glassdoor", "instahyre.": "instahyre",
           "wellfound.": "wellfound", "remotive.com": "remote_board", "weworkremotely.com": "remote_board",
           "jooble.": "jooble"}
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
EMAIL_HINT = re.compile(r"(send|share|mail|email|forward)[^.\n]{0,60}(cv|resume|profile)|(cv|resume)[^.\n]{0,40}(to|at)\s*[:\-]?\s*\S+@", re.I)

PORTAL_STEPS = [
    "Open the job on {label} (app or website) and tap Apply.",
    "Upload the 1-page ATS CV when asked (PDF).",
    "Answer screening questions with the answers below; copy your details from the quick-copy panel.",
    "If the portal sends you to the company's own site, switch the channel to Company job system and follow those steps.",
]
CHANNELS = {
    "ats": {"label": "Company job system", "cv": 1, "cover": "If the form has a cover letter box or upload",
            "steps": ["Open the apply link.", "Upload the 1-page ATS CV (PDF): these systems read the text, so the simple layout matters.",
                      "Upload or paste the cover letter if there is a field for it.",
                      "Fill the form from the quick-copy panel and the answers below.", "Review everything, then click Submit yourself."]},
    "company_website": {"label": "Company website", "cv": 2, "cover": "Yes, upload it next to the CV",
                        "steps": ["Open the job on the company's website and click Apply.", "Upload the 2-page CV (PDF) and the cover letter (PDF).",
                                  "Fill the form from the quick-copy panel and the answers below.", "Review, then click Submit yourself."]},
    "email": {"label": "Email", "cv": 2, "cover": "Yes, as the email text",
              "steps": ["Click 'Open email draft': your email app opens with the subject and text filled in.",
                        "Attach the 2-page CV (PDF). Attach the cover letter PDF too if you like.",
                        "Read it, fill any [ADD: ...] gaps, then send it yourself."]},
    "linkedin": {"label": "LinkedIn", "cv": 1, "cover": "Optional",
                 "steps": ["Open the job on LinkedIn (app or website).",
                           "Easy Apply: upload the 1-page ATS CV (PDF or DOCX, under 2 MB) and answer the questions with the answers below.",
                           "If it says 'Apply' (not Easy Apply), it opens the company's site: switch the channel to Company job system or Company website.",
                           "Optional: after applying, send the LinkedIn note below to the recruiter or hiring manager."]},
    "naukri": {"label": "Naukri", "cv": 1, "cover": "Not used",
               "steps": ["Once: make sure your Naukri profile has the headline and key skills from the Naukri profile kit, and the 1-page ATS CV as your resume. Naukri sends your profile and that CV to the employer.",
                         "Open the job in the Naukri app or website and tap Apply.",
                         "Answer the employer's questions with the answers below.",
                         "If it says 'Apply on company site', switch the channel to Company job system or Company website."]},
    "indeed": {"label": "Indeed", "cv": 1, "cover": "Optional", "steps": [s.format(label="Indeed") for s in PORTAL_STEPS]},
    "shine": {"label": "Shine", "cv": 1, "cover": "Not used", "steps": [s.format(label="Shine") for s in PORTAL_STEPS]},
    "cutshort": {"label": "Cutshort", "cv": 1, "cover": "Optional", "steps": [s.format(label="Cutshort") for s in PORTAL_STEPS]},
    "foundit": {"label": "Foundit", "cv": 1, "cover": "Not used", "steps": [s.format(label="Foundit") for s in PORTAL_STEPS]},
    "glassdoor": {"label": "Glassdoor", "cv": 1, "cover": "Optional", "steps": [s.format(label="Glassdoor") for s in PORTAL_STEPS]},
    "instahyre": {"label": "Instahyre", "cv": 1, "cover": "Not used", "steps": [s.format(label="Instahyre") for s in PORTAL_STEPS]},
    "wellfound": {"label": "Wellfound", "cv": 1, "cover": "Optional", "steps": [s.format(label="Wellfound") for s in PORTAL_STEPS]},
    "jooble": {"label": "Jooble", "cv": 1, "cover": "Optional", "steps": [s.format(label="Jooble") for s in PORTAL_STEPS]},
    "remote_board": {"label": "Remote job board", "cv": 1, "cover": "Usually yes",
                     "steps": ["Open the posting; remote boards send you on to the employer's own application page.",
                               "Most employers there use a job system: upload the 1-page ATS CV and the cover letter.",
                               "Check the visa / work-from-India note on this page before you apply."]},
    "referral": {"label": "Referral", "cv": 2, "cover": "Short note instead",
                 "steps": ["Send your contact the 2-page CV and a two-line note on the role.", "Ask them to share the official apply link too, and apply there."]},
    "other": {"label": "Other", "cv": 1, "cover": "Optional", "steps": ["Apply through the official channel the posting names.", "Use the 1-page ATS CV unless they ask for a detailed CV."]},
}


def emails_in(text: str) -> list[str]:
    found = []
    for m in EMAIL.finditer(text or ""):
        e = m.group(0).rstrip(".")
        if not re.search(r"(noreply|no-reply|example\.|sentry|wixpress|@2x)", e, re.I) and e not in found:
            found.append(e)
    return found


def detect(job) -> dict:
    """Best guess of how to apply. Returns {"key", "label", "reason", "email", "ats", "url"}: `url` is the page to
    apply on (the employer's apply link when there is one, else the posting)."""
    links = [u for u in (job.apply_url, job.job_url) if u]
    url = links[0] if links else ""
    for link in links:
        low = link.lower()
        for host, name in ATS_HOSTS.items():
            if host in low:
                return {"key": "ats", "label": f"Company job system ({name})", "reason": f"The apply link is a {name} page.",
                        "email": None, "ats": name, "url": link}
    emails = emails_in(job.description or "")
    if emails and EMAIL_HINT.search(job.description or ""):
        said = "The address you gave for this pitch" if getattr(job, "source", "") == "pitch" else "The posting asks for CVs by email"
        return {"key": "email", "label": "Email", "reason": f"{said} ({emails[0]}).",
                "email": emails[0], "ats": None, "url": url}
    # The employer's own apply link beats the job board it was found on.
    if job.apply_url and not any(host in job.apply_url.lower() for host in PORTALS):
        return {"key": "company_website", "label": "Company website", "reason": "The job board links to the company's own application page.",
                "email": emails[0] if emails else None, "ats": None, "url": job.apply_url}
    for link in links:
        low = link.lower()
        for host, key in PORTALS.items():
            if host in low:
                return {"key": key, "label": CHANNELS[key]["label"], "reason": f"The job link is on {CHANNELS[key]['label']}.",
                        "email": emails[0] if emails else None, "ats": None, "url": link}
    if links:
        return {"key": "company_website", "label": "Company website", "reason": "The job is on the company's own site.",
                "email": emails[0] if emails else None, "ats": None, "url": url}
    if emails:
        return {"key": "email", "label": "Email", "reason": f"The posting gives an email address ({emails[0]}).",
                "email": emails[0], "ats": None, "url": ""}
    return {"key": "other", "label": "Other", "reason": "No link or email saved for this job.", "email": None, "ats": None, "url": ""}


def mailto(to: str, subject: str, body: str) -> str:
    return f"mailto:{quote(to or '')}?subject={quote(subject)}&body={quote(body)}"
