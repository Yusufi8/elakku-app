"""Understand job-related emails: which platform sent them, what they mean, and which tracked job they're about.

Plain rules, no AI, so every decision can be explained. Anything that would
change a job's status is only ever a *suggestion* you accept or dismiss.
"""
import html
import re
from difflib import SequenceMatcher
from email.utils import parseaddr

from ..dedup import norm_company, norm_title

PLATFORMS = {
    "LinkedIn": ["linkedin.com"],
    "Indeed": ["indeed.com", "indeedemail.com"],
    "Naukri": ["naukri.com", "naukrigulf.com"],
    "Glassdoor": ["glassdoor.com", "glassdoor.co.in"],
    "Foundit": ["foundit.in", "monsterindia.com"],
    "Shine": ["shine.com"],
    "Instahyre": ["instahyre.com"],
    "Wellfound": ["wellfound.com", "angel.co"],
    "Cutshort": ["cutshort.io"],
    "Hirist": ["hirist.tech", "hirist.com"],
}
CHANNEL_OF = {"LinkedIn": "linkedin", "Indeed": "indeed", "Naukri": "naukri", "Glassdoor": "glassdoor",
              "Foundit": "foundit", "Shine": "shine", "Instahyre": "instahyre", "Wellfound": "wellfound",
              "Cutshort": "cutshort"}
# Company job systems that send "we received your application" mail on the employer's behalf
ATS_SENDERS = ["greenhouse.io", "lever.co", "ashbyhq.com", "myworkday.com", "workday.com", "smartrecruiters.com",
               "keka.com", "zohorecruit", "darwinbox", "freshteam", "icims.com", "successfactors", "taleo"]

APPLIED = re.compile(r"(your application (was|has been|is) (sent|submitted|received)|application (sent|submitted|received)"
                     r"|thank(s| you) for (applying|your application|your interest in)|we('ve| have) received your application"
                     r"|indeed application:|you applied (to|for)|successfully applied|application confirmation)", re.I)
REJECTED = re.compile(r"(unfortunately|not (be )?moving forward|not been selected|were not selected|not selected for"
                      r"|regret to inform|decided to (move|proceed|go) (forward )?with other|position has been filled"
                      r"|will not be (proceeding|progressing)|not a (good )?(fit|match) at this time|no longer under consideration)", re.I)
# A rejection even when the subject reads like a confirmation ("Thank you for your application"). Plain
# "unfortunately" isn't enough: confirmations say "unfortunately we can't reply to everyone".
CLEAR_REJECTION = re.compile(r"(not (be )?moving forward|not been selected|were not selected|not selected for|regret to inform"
                             r"|decided to (move|proceed|go) (forward )?with other|position has been filled"
                             r"|will not be (proceeding|progressing)|no longer under consideration"
                             r"|unfortunately[^.\n]{0,80}(other candidates?|another candidate|decided to (move|proceed|go)))", re.I)
INTERVIEW = re.compile(r"(interview|schedule (a|your) (call|time|meeting)|your availability|shortlisted|next round"
                       r"|technical (round|discussion|assessment)|assessment link|coding (test|challenge)|hr round)", re.I)
ALERT = re.compile(r"(job alert|new jobs?|jobs? for you|recommended jobs?|matching jobs?|jobs? (you|that) may|is hiring"
                   r"|jobs? based on|similar jobs?|top jobs?|apply now|recommended for you)", re.I)
JOB_WORDS = re.compile(r"(odoo|openerp|erp|developer|consultant|engineer|analyst|programmer|python|implementation"
                       r"|functional|technical|specialist|support"
                       r"|nurse|nursing|teacher|tutor|lecturer|faculty|professor|trainer|accountant|accounts|auditor"
                       r"|executive|manager|designer|writer|editor|marketing|sales|recruiter|officer|assistant|associate"
                       r"|coordinator|technician|pharmacist|doctor|therapist|physiotherapist|clerk|receptionist|operator"
                       r"|supervisor|agent|representative|advisor|scientist|administrator|architect|intern|trainee|cashier"
                       r"|chef|driver|electrician|mechanic|welder|fitter|counsel+or|caretaker)", re.I)


def platform_of(sender: str) -> str | None:
    addr = parseaddr(sender)[1].lower()
    domain = addr.rsplit("@", 1)[-1]
    for name, domains in PLATFORMS.items():
        if any(domain == d or domain.endswith("." + d) for d in domains):
            return name
    return None


def is_ats_sender(sender: str) -> bool:
    return any(s in parseaddr(sender)[1].lower() for s in ATS_SENDERS)


# A job site's own confirmation of an application you made there ("Your application for Odoo Developer | Acme", Shine):
# only from a job site, and never when it mentions a rejection or an interview (a company's mail can open the same way).
SITE_APPLIED = re.compile(r"^\s*your application for\b", re.I)


def classify(sender: str, subject: str, text: str) -> str:
    """alert / applied / rejected / interview / other. Order matters: a rejection often mentions the interview."""
    head = f"{subject}\n{text[:3000]}"
    platform = platform_of(sender)
    if CLEAR_REJECTION.search(head):
        return "rejected"
    if APPLIED.search(subject) or (APPLIED.search(head) and not REJECTED.search(head)):
        return "applied"
    if REJECTED.search(head):
        return "rejected"
    if platform and SITE_APPLIED.search(subject) and not INTERVIEW.search(head):  # decision 137
        return "applied"
    if platform and (ALERT.search(subject) or ALERT.search(text[:500])):
        return "alert"
    if INTERVIEW.search(head) and not platform:  # portals mention 'interview' in tips and ads
        return "interview"
    if platform and len(re.findall(r"https?://", text)) >= 3:
        return "alert"
    return "other"


def html_to_text_with_links(fragment: str) -> str:
    """HTML email → text where every link becomes 'anchor text' then the URL on its own line,
    so the alert parser can pair job titles with job links."""
    t = re.sub(r"(?is)<(script|style|head)[^>]*>.*?</\1>", " ", fragment or "")
    t = re.sub(r'(?is)<a\b[^>]*href=["\']([^"\']+)["\'][^>]*>(.*?)</a>',
               lambda m: "\n" + re.sub(r"<[^>]+>", " ", m.group(2)).strip() + "\n" + html.unescape(m.group(1)) + "\n", t)
    t = re.sub(r"(?i)<\s*(br|/p|/li|/h[1-6]|/div|/tr|/td|/table)\s*/?>", "\n", t)
    t = re.sub(r"<[^>]+>", " ", t)
    t = html.unescape(t)
    t = re.sub(r"[ \t\xa0‌​]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


def company_hints(sender: str, subject: str, text: str) -> list[str]:
    """Company names an email is likely about, best first."""
    hints = []
    for pat in (r"(?:sent|submitted) to ([A-Z][\w&.,'() -]{1,60}?)(?:[.!\n]|$| for | on )",
                r"(?:application|applying) (?:to|at|with) ([A-Z][\w&.,'() -]{1,60}?)(?:[.!\n]|$| for | has )",
                r"interest in (?:joining |working at )?([A-Z][\w&.,'() -]{1,60}?)(?:[.!\n]|$| and )",
                r"(?:from|at) ([A-Z][\w&.'-]+(?: [A-Z][\w&.'-]+){0,3}) (?:team|hiring|recruit|talent)"):
        for m in re.finditer(pat, f"{subject}\n{text[:3000]}"):
            hints.append(m.group(1).strip(" .,-"))
    name, addr = parseaddr(sender)
    if name and not platform_of(sender):
        hints.append(re.sub(r"\b(careers?|jobs?|recruit\w*|talent|hr|team|hiring|no-?reply)\b", "", name, flags=re.I).strip(" -|,"))
    domain = addr.rsplit("@", 1)[-1].split(".")
    if len(domain) >= 2 and not platform_of(sender) and not is_ats_sender(sender) and domain[-2] not in ("gmail", "outlook", "yahoo"):
        hints.append(domain[-2])
    return [h for h in dict.fromkeys(hints) if h and len(h) > 1]


def match_job(jobs: list, sender: str, subject: str, text: str):
    """The tracked job this email is about, or None when unsure. A company match is required;
    when one company has several jobs, the title decides."""
    hints = [norm_company(h) for h in company_hints(sender, subject, text)]
    hints = [h for h in hints if h]
    blob = norm_title(f"{subject} {text[:3000]}")
    candidates = []
    for job in jobs:
        comp = norm_company(job.company or "")
        if not comp:
            continue
        hit = any(h == comp or (len(h) >= 4 and (h in comp or comp in h)) or SequenceMatcher(None, h, comp).ratio() >= 0.88
                  for h in hints) or (len(comp) >= 5 and f" {comp} " in f" {blob} ")
        if hit:
            title = norm_title(job.title or "")
            candidates.append((title in blob, SequenceMatcher(None, title, blob[:200]).ratio(), job))
    if not candidates:
        return None
    candidates.sort(key=lambda c: (c[0], c[1]), reverse=True)
    if len(candidates) > 1 and candidates[0][:1] == candidates[1][:1] and not candidates[0][0]:
        return None  # several jobs at this company and the title doesn't say which
    return candidates[0][2]


def snippet(text: str, n: int = 280) -> str:
    return re.sub(r"\s+", " ", text or "").strip()[:n]
