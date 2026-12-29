"""Duplicate detection: same posting URL, or same company + very similar title + location."""
import re
from difflib import SequenceMatcher
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

TRACKING = re.compile(r"^(utm_|ref|refid|trk|tracking|source|src|position_in_results|jobtype|gclid|fbclid)", re.I)
# Legal endings only: "Bista Solutions" and "Bista Technologies" are different companies.
COMPANY_SUFFIX = re.compile(r"\b(private|pvt|ltd|limited|llp|inc|llc|gmbh|co|corp|plc|pte)\b\.?", re.I)
UNKNOWN = {"", "unknown company", "unknown", "confidential", "not disclosed"}
LEVEL = re.compile(r"\b(i{1,3}|iv|[1-4]|junior|jr|senior|sr|lead|principal|trainee|intern)\b")


BOARD_JOB = [  # one posting has many addresses on these boards: the job's own id decides
    (re.compile(r"linkedin\.com.*?(?:[?&]currentJobId=|/jobs/view/(?:[^/?#]*-)?)(\d{6,})", re.I), "https://linkedin.com/jobs/view/{}"),
    (re.compile(r"indeed\.[a-z.]+/.*[?&]v?jk=([0-9a-f]{10,})", re.I), "https://indeed.com/viewjob?jk={}"),
]


# A site's language at the start of the address (/nl/, /bg/, /fr_BE/, /pt-br/): Odoo websites, most partner careers
# pages, show the same job at /jobs/x and /bg/jobs/x (29 Dec: one job came in twice that way).
LANG_PREFIX = re.compile(r"^/[a-z]{2}(?:[_-][a-z]{2})?(?=/)", re.I)


def canonical_url(url: str) -> str:
    """The job's address reduced to what identifies it, for comparing (never shown or stored as the link)."""
    if not url:
        return ""
    for pattern, form in BOARD_JOB:
        if m := pattern.search(url):
            return form.format(m.group(1).lower())
    parts = urlsplit(url.strip())
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query) if not TRACKING.match(k)])
    host = parts.netloc.lower().removeprefix("www.")
    fragment = parts.fragment if parts.fragment.startswith("/") else ""  # "#/job/11": a single-page careers site's job id
    return urlunsplit((parts.scheme.lower() or "https", host, LANG_PREFIX.sub("", parts.path).rstrip("/"), query, fragment))


def norm_company(name: str) -> str:
    name = COMPANY_SUFFIX.sub(" ", name.lower())
    return re.sub(r"[^a-z0-9]+", " ", name).strip()


def norm_title(title: str) -> str:
    title = re.sub(r"\(.*?\)", " ", title.lower())
    return re.sub(r"[^a-z0-9]+", " ", title).strip()


def dedup_key(company: str, title: str, location: str) -> str:
    city = re.sub(r"[^a-z]+", " ", (location or "").lower()).split()
    return f"{norm_company(company)}|{norm_title(title)}|{city[0] if city else ''}"


def _city(location: str) -> str:
    words = re.sub(r"[^a-z]+", " ", (location or "").lower()).split()
    return words[0] if words else ""


def find_duplicate(candidate, existing):
    """Return the first existing job that is the same vacancy, else None.
    `candidate` and items of `existing` need title, company, location, job_url.
    The same title at the same company in Chennai and in Dubai are two vacancies; so are "Developer I" and "II",
    two different job links on one site, and two listings whose company is unknown."""
    url = canonical_url(candidate.job_url)
    comp = norm_company(candidate.company)
    title = norm_title(candidate.title)
    key = dedup_key(candidate.company, candidate.title, candidate.location)
    city = _city(candidate.location)
    for job in existing:
        other = canonical_url(job.job_url)
        if url and other == url:
            return job
        if norm_company(job.company) != comp or comp in UNKNOWN:
            continue
        if dedup_key(job.company, job.title, job.location) == key:
            return job  # same company, title and city: the same vacancy, or a repost of it
        if url and other and urlsplit(url).netloc == urlsplit(other).netloc:
            continue  # same site, different links and titles: the site itself says these are different jobs
        if _city(job.location) != city or LEVEL.findall(norm_title(job.title)) != LEVEL.findall(title):
            continue
        if SequenceMatcher(None, norm_title(job.title), title).ratio() >= 0.9:
            return job
    return None
