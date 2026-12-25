"""Import jobs from pasted job-alert emails (LinkedIn, Naukri, Indeed).

These sites block automated reading, so Elakku never visits them. You paste
the alert email you received; Elakku pulls out each job link and the title
and company printed next to it. Descriptions are not in alert emails: open the
job, copy its description into Elakku, and it is scored properly.
"""
import re
from datetime import date

from . import RawJob

PATTERNS = [
    ("LinkedIn alert", re.compile(r"https?://(?:[a-z]+\.)?linkedin\.com/(?:comm/)?jobs/view/(?:[a-z0-9-]*-)?(\d{6,})", re.I),
     lambda m: f"https://www.linkedin.com/jobs/view/{m.group(1)}"),
    ("Naukri alert", re.compile(r"https?://(?:www\.)?naukri\.com/job-listings-([a-z0-9-]+?)-(\d{10,14})", re.I),
     lambda m: f"https://www.naukri.com/job-listings-{m.group(1)}-{m.group(2)}"),
    ("Indeed alert", re.compile(r"https?://(?:[a-z]+\.)?indeed\.com/[^\s?\"'<>]*\?[^\s\"'<>]*?\bjk=([a-f0-9]{8,})", re.I),
     lambda m: f"https://in.indeed.com/viewjob?jk={m.group(1)}"),
]
BOILERPLATE = re.compile(r"^(view job|apply|see all jobs|new jobs? (match|for)|unsubscribe|easy apply|be an early applicant|"
                         r"actively recruiting|promoted|\d+ (applicants?|connections?)|this company is actively hiring|"
                         r"job alert|manage alerts|https?://|\[image|<)", re.I)


def _context_lines(segment: str) -> list[str]:
    """Readable lines in the text between the previous job link and this one."""
    lines = [re.sub(r"<[^>]+>", " ", l).strip(" \t-•|") for l in segment[-600:].splitlines()]
    return [l for l in lines if l and not BOILERPLATE.search(l) and len(l) < 120][-3:]


def parse_alert(text: str) -> list[RawJob]:
    matches = sorted(((m.start(), m.end(), source, canon(m)) for source, pattern, canon in PATTERNS
                      for m in pattern.finditer(text)), key=lambda x: x[0])
    jobs, seen, prev_end = [], set(), 0
    for start, end, source, url in matches:
        line_end = text.find("\n", end)  # the rest of the link's line (tracking parameters) is not context
        segment, prev_end = text[prev_end:start], (line_end if line_end != -1 else len(text))
        if url in seen:
            continue
        seen.add(url)
        ctx = _context_lines(segment)
        # Alerts print title, company and (usually) location above each link.
        title = ctx[0] if ctx else ""
        company = ctx[1] if len(ctx) > 1 else ""
        location = ctx[2] if len(ctx) > 2 else ""
        if not title and source == "Naukri alert":  # fall back to the URL slug: title-company-city-experience
            title = url.rsplit("/", 1)[-1].removeprefix("job-listings-").rsplit("-", 1)[0].replace("-", " ").title()
        jobs.append(RawJob(title=title or "Job from alert", company=company or "Unknown company", url=url,
                           source=source, location=location,
                           extra={"aggregator": True, "needs_description": True}))
    return jobs


GENERIC_JOB_WORDS = re.compile(r"(odoo|openerp|\berp\b|developer|consultant|engineer|analyst|programmer|python|"
                               r"implementation|functional|technical|specialist"
                               # job titles of other professions
                               r"|nurse|nursing|teacher|tutor|lecturer|faculty|professor|trainer|accountant|accounts|auditor"
                               r"|executive|manager|designer|writer|editor|marketing|sales|recruiter|officer|assistant|associate"
                               r"|coordinator|technician|pharmacist|doctor|therapist|physiotherapist|clerk|receptionist|operator"
                               r"|supervisor|agent|representative|advisor|scientist|administrator|architect|intern|trainee|cashier"
                               r"|chef|driver|electrician|mechanic|welder|fitter|counsel+or|caretaker)", re.I)
# Link texts in alert emails that are not a job: headers, search pages, previews, buttons.
NOT_A_JOB = re.compile(r"^(your job alert|see all|view all|view jobs|\d+ new|new .*(jobs?|vacanc)|top employers|sign in|find jobs"
                       r"|manage|update now|we are looking|we.re hiring|apply now|jobs? (for|in|like)|recommended)"
                       r"|\bjobs? (in|for|matching|near)\b|\bjobs?$|vacanc(y|ies)\b|\.\.\.$|…$", re.I)
NOISE_LINE = re.compile(r"(school alum|alumni|connections?|applicants?|actively recruiting|easy apply|easily apply|promoted"
                        r"|early applicant|responses managed|top applicant|^new$|viewed|^·$|be among the first|hiring multiple)", re.I)
SALARY_LINE = re.compile(r"(₹|€|\$|£|\binr\b|\baed\b|\blpa\b|\b\d+(\.\d+)?k\b|lakh|a (day|month|year)|per (month|annum|year)|/\s*(yr|year|month))", re.I)
POSTED_LINE = re.compile(r"^(\d+\+? (minutes?|hours?|days?|weeks?|months?) ago|today|yesterday|just posted|posted .*)$", re.I)
EXPERIENCE_LINE = re.compile(r"(\d+\s*(-|–|to)\s*\d+\s*(years?|yrs?|year\(s\))|\d+\+?\s*(years?|yrs?|year\(s\)))", re.I)
ARRANGEMENT = re.compile(r"\((remote|hybrid|on-?site)\)", re.I)


def job_link_ok(url: str, title: str) -> bool:
    """Only real job postings. Portals' own job links have a known shape; tracking links
    (Naukri, Naukrigulf, others) are accepted when their link text reads as a job title."""
    low = url.lower()
    if "linkedin.com" in low:
        return bool(re.search(r"/jobs/view/\d+", low))
    if "indeed.com" in low:
        return bool(re.search(r"[?&]jk=[a-f0-9]{8,}", low))
    return True


def parse_links_with_titles(text: str, source: str) -> list[RawJob]:
    """HTML alert emails (after html_to_text_with_links): a link text that reads as a job title,
    followed by its job link, is a job. The lines after it carry company · location, salary,
    experience and posting age; social noise ("2 school alumni", "Easy Apply") is skipped.
    Tracking-redirect links are kept as they are."""
    from .shine import relative_date
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    jobs, seen = [], set()
    for i in range(len(lines) - 1):
        title, url = lines[i], lines[i + 1]
        if not re.match(r"^https?://", url) or re.match(r"^https?://", title):
            continue
        if len(title) > 120 or BOILERPLATE.search(title) or NOT_A_JOB.search(title) or not GENERIC_JOB_WORDS.search(title):
            continue
        if not job_link_ok(url, title):
            continue
        for _, pattern, canon in PATTERNS:  # known job links get their clean form
            m = pattern.search(url)
            if m:
                url = canon(m)
                break
        if url in seen:
            continue
        seen.add(url)
        company = location = salary = experience = ""
        posted = None
        for l in lines[i + 2:i + 9]:
            if re.match(r"^https?://", l):
                if l.split("?")[0] == lines[i + 1].split("?")[0]:
                    continue  # the same job link repeated
                break  # the next job starts
            if BOILERPLATE.search(l) or NOISE_LINE.search(l):
                continue
            if POSTED_LINE.match(l):
                posted = relative_date(l.replace("+", ""))
            elif SALARY_LINE.search(l) and not salary:
                salary = l
            elif EXPERIENCE_LINE.search(l) and not experience and len(l) < 40:
                experience = l
            elif not company:
                if " · " in l:  # LinkedIn: "Company · City (Remote)"
                    company, location = (x.strip() for x in l.split(" · ", 1))
                else:
                    company = l
            elif not location:
                location = l
        arrangement = "unknown"
        m = ARRANGEMENT.search(location)
        if m:
            arrangement = m.group(1).lower().replace("on site", "onsite").replace("on-site", "onsite")
            location = ARRANGEMENT.sub("", location).strip(" ,")
        jobs.append(RawJob(title=title, company=company or "Unknown company", url=url, source=source, location=location,
                           work_arrangement=arrangement, salary_text=salary, posted_date=posted,
                           extra={"aggregator": True, "needs_description": True, "experience": experience}))
    return jobs
