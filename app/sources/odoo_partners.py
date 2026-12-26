"""Careers pages of Odoo partners, and of Odoo S.A. itself.

1. Odoo's public partner directory lists the partners of each country (cached for 14 days). The countries are the
   person's own: where they live and the places they'd move to (profile → preferred places), else India.
2. Most partners run their site on Odoo, whose /jobs page lists openings (and /jobs/page/2… when there are more).
3. Each opening's page gives the full description.

Employer-owned pages, so a listing found here is the original posting. odoo.com's robots.txt allows the directory,
its country pages and /jobs (not its searches or filtered lists, which this never opens).
"""
import html
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from urllib.parse import urlsplit

from . import RawJob, html_to_text
from ..config import SHARED_DIR, log
from .fetch import Blocked, get
from ..eligibility import detect_country

NAME = "Odoo partner sites"
DIRECTORY = "https://www.odoo.com/partners/country/{}"
ODOO_SA = {"name": "Odoo S.A.", "site": "https://www.odoo.com"}  # Odoo hires in India, Belgium, Dubai and elsewhere
CACHE = SHARED_DIR / "odoo_partners.json"
CACHE_DAYS = 14
HOME_PAGES, ABROAD_PAGES = 14, 2  # directory pages read: the home country in full, the best-ranked partners elsewhere
COUNTRIES = {  # the directory's own names for each country
    "india": "india-101", "uae": "united-arab-emirates-2", "saudi": "saudi-arabia-185", "qatar": "qatar-180",
    "oman": "oman-166", "kuwait": "kuwait-118", "bahrain": "bahrain-23", "singapore": "singapore-190",
    "malaysia": "malaysia-151", "uk": "united-kingdom-222", "ireland": "ireland-99", "belgium": "belgium-20",
    "netherlands": "netherlands-159", "germany": "germany-56", "france": "france-74", "luxembourg": "luxembourg-129",
    "switzerland": "switzerland-41", "spain": "spain-67", "italy": "italy-106", "us": "united-states-224",
    "canada": "canada-36", "australia": "australia-14",
}
PLACES = [  # a preferred place -> the directory countries it means
    (r"\bindia\b|chennai|bangalore|bengaluru|mumbai|pune|hyderabad|delhi|kolkata|coimbatore|ahmedabad", ["india"]),
    (r"\buae\b|dubai|abu dhabi|emirates", ["uae"]), (r"saudi|riyadh|jeddah", ["saudi"]), (r"qatar|doha", ["qatar"]),
    (r"\boman\b|muscat", ["oman"]), (r"kuwait", ["kuwait"]), (r"bahrain", ["bahrain"]), (r"\bgulf\b|middle east|\bgcc\b", ["uae", "saudi", "qatar"]),
    (r"singapore", ["singapore"]), (r"malaysia|kuala lumpur", ["malaysia"]),
    (r"united kingdom|\buk\b|england|london", ["uk"]), (r"ireland|dublin", ["ireland"]),
    (r"belgium|brussels", ["belgium"]), (r"netherlands|amsterdam", ["netherlands"]), (r"germany|berlin|munich", ["germany"]),
    (r"france|paris", ["france"]), (r"luxembourg", ["luxembourg"]), (r"switzerland|zurich|geneva", ["switzerland"]),
    (r"spain|madrid", ["spain"]), (r"italy|milan", ["italy"]),
    (r"\beurope\b|\beu\b", ["belgium", "netherlands", "germany", "france", "luxembourg", "ireland"]),
    (r"united states|\busa\b|\bus\b", ["us"]), (r"canada|toronto", ["canada"]), (r"australia|sydney|melbourne", ["australia"]),
]
SKIP_HOSTS = re.compile(r"odoo\.(com|sh|fm)|odoocdn|gstatic|googleapis|facebook|twitter|linkedin|instagram|tiktok|"
                        r"youtube|github|wa\.me|google|apple\.com|x\.com", re.I)
JOB_LINK = re.compile(r'href="((?:https?://[^"]+)?/jobs/(?:detail/)?[a-z0-9][a-z0-9-]*-\d+)"', re.I)


def countries_for(profile: dict) -> list[str]:
    """The directory countries for this person: where they live first, then the places they'd move to."""
    loc = profile.get("locations") or {}
    places = [loc.get("current_working") or "", loc.get("home") or ""] + list(loc.get("preferred") or [])
    out = []
    for place in places:
        for pattern, names in PLACES:
            if re.search(pattern, place or "", re.I):
                out += [COUNTRIES[n] for n in names if COUNTRIES[n] not in out]
    return out or [COUNTRIES["india"]]


def _get(url, timeout=None):
    try:
        return get(url, timeout=timeout)
    except Blocked:
        return None


def _read_cache() -> dict:
    data = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    if "partners" in data:  # the first version: one country, India
        data = {"countries": {COUNTRIES["india"]: data}}
    return data.get("countries", {})


def cached(country: str) -> list[dict]:
    """The saved partners of one directory country, however old; [] when it was never read."""
    return (_read_cache().get(country) or {}).get("partners") or []


def partner_sites(refresh: bool = False, countries: list[str] | None = None) -> list[dict]:
    """The partners' websites in these directory countries (India by default), each country cached for 14 days."""
    countries = countries or [COUNTRIES["india"]]
    cache, out = _read_cache(), []
    for i, country in enumerate(countries):
        got = cache.get(country) or {}
        if not refresh and got.get("partners") and time.time() - got.get("fetched", 0) < CACHE_DAYS * 86400:
            partners = got["partners"]
        else:
            partners = _crawl(country, HOME_PAGES if i == 0 else ABROAD_PAGES)
            if partners:  # never cache a failed crawl
                cache[country] = {"fetched": time.time(), "partners": partners}
                # The shared folder isn't in the saved copy (app/hosted/jobs.py SKIP_FILES), so on GitHub's daily run it
                # doesn't exist yet: without this every partner-site search there failed (22-26 Dec).
                CACHE.parent.mkdir(parents=True, exist_ok=True)
                tmp = CACHE.with_name(f"{CACHE.name}.{os.getpid()}.tmp")  # online, other accounts may read it meanwhile
                tmp.write_text(json.dumps({"countries": cache}, indent=1))
                tmp.replace(CACHE)
            else:
                partners = got.get("partners") or []
        out += [p for p in partners if p["site"] not in {o["site"] for o in out}]
    return out


ENTRY = re.compile(r'href="(?P<path>/partners/[a-z0-9-]+-\d+)\?country_id=\d+"(?P<body>.*?)</a>', re.S)
NAME_GRADE = re.compile(r'<h5[^>]*>\s*<span>(?P<name>[^<]+)</span>\s*(?:<span class="badge[^"]*">(?P<grade>[^<]+)</span>)?')
REFS = re.compile(r"(\d+)\s*References?")
EXPERTS = re.compile(r"(\d+)\s*Certified Experts?")
INDUSTRY = re.compile(r'(\d+)\s*<span class="text-muted">([^<]+)</span>')


def details(page: str) -> dict:
    """What a directory list page says about each partner: {profile path: {"name", "grade", "references", "experts",
    "industries": [(clients, industry)]}}. The Pitch page ranks partners by these (app/pitch.py)."""
    out = {}
    for m in ENTRY.finditer(page):
        body, n = m.group("body"), NAME_GRADE.search(m.group("body"))
        if not n:
            continue
        refs, experts = REFS.search(body), EXPERTS.search(body)
        out[m.group("path")] = {
            "name": html.unescape(n.group("name")).strip(), "grade": (n.group("grade") or "").strip(),
            "references": int(refs.group(1)) if refs else 0, "experts": int(experts.group(1)) if experts else 0,
            "industries": [[int(c), html.unescape(i).strip()] for c, i in INDUSTRY.findall(body) if "Certified" not in i]}
    return out


def _crawl(country: str, pages: int) -> list[dict]:
    country_id = country.rsplit("-", 1)[-1]
    profiles, about = [], {}
    for page in range(1, pages + 1):
        r = _get(DIRECTORY.format(country) + (f"/page/{page}" if page > 1 else ""), timeout=60)
        if not r:
            break
        found = re.findall(rf'href="(/partners/[a-z0-9-]+-\d+)\?country_id={country_id}"', r.text)
        new = [p for p in dict.fromkeys(found) if p not in profiles]
        if not new:
            break
        profiles += new
        about.update(details(r.text))

    def site_of(path):
        r = _get("https://www.odoo.com" + path, timeout=40)  # the profile path without the query string robots.txt disallows
        if not r:
            return None
        site = next((u for u in re.findall(r'href="(https?://[^"]+)"', r.text) if not SKIP_HOSTS.search(u)), None)
        if not site:
            return None
        return {"name": path.rsplit("/", 1)[-1].rsplit("-", 1)[0].replace("-", " ").title(), **about.get(path, {}),
                "site": site, "profile": "https://www.odoo.com" + path}

    with ThreadPoolExecutor(4) as ex:  # one host (odoo.com): the polite fetcher still spaces the requests
        partners = [p for p in ex.map(site_of, profiles) if p]
    log.info("Odoo partner directory (%s): %d profiles, %d websites", country, len(profiles), len(partners))
    return partners


def _listing(partner: dict) -> list[RawJob]:
    try:
        origin = "{0.scheme}://{0.netloc}".format(urlsplit(partner["site"]))
    except ValueError:
        return []
    links, pages = {}, 15 if partner is ODOO_SA else 5
    for page in range(1, pages + 1):
        r = _get(origin + "/jobs" + (f"/page/{page}" if page > 1 else ""))
        if not r:
            break
        real_origin = "{0.scheme}://{0.netloc}".format(urlsplit(str(r.url)))
        before = len(links)
        links.update(dict.fromkeys(l if l.startswith("http") else real_origin + l for l in JOB_LINK.findall(r.text)))
        if len(links) == before or f"/jobs/page/{page + 1}" not in r.text:
            break  # no more pages
    # On the employer's own careers page right now, so open, whatever date the posting carries.
    return [RawJob(title="", company=partner["name"], url=l, source=NAME, extra={"aggregator": False, "listed_now": True})
            for l in links]


def fetch(cfg: dict) -> list[RawJob]:
    from ..profile import load_profile
    countries = cfg.get("countries") or countries_for(load_profile())
    partners = [ODOO_SA] + partner_sites(cfg.get("refresh_directory", False), countries)
    with ThreadPoolExecutor(8) as ex:
        jobs = [j for chunk in ex.map(_listing, partners) for j in chunk]
    # Titles come from the URL slug for filtering; the detail page fills in the rest.
    for j in jobs:
        slug = j.url.rstrip("/").rsplit("/", 1)[-1]
        j.title = re.sub(r"-\d+$", "", slug).replace("-", " ").title()
    return jobs


# Odoo's website builder ships a sample job ("Lead the entire sales cycle … Valid work permit for Belgium") that many
# partner sites leave under their real openings. It isn't the job: it's cut off, from its first heading on.
SAMPLE = re.compile(r"(?:\n\s*Customer Relationship\s*\n\s*Personal Evolution\b.*)?\n\s*Responsibilities\s*\n"
                    r"\s*-\s*Lead the entire sales cycle\b.*", re.S)


def without_sample(text: str) -> str:
    """The posting without Odoo's sample job text, when it's there."""
    if "Valid work permit for Belgium" not in (text or "") or "Lead the entire sales cycle" not in text:
        return text
    return SAMPLE.sub("", text).rstrip()


def fetch_detail(job: RawJob) -> None:
    r = _get(job.url)
    if not r:
        return
    page = r.text
    for m in re.finditer(r"<script[^>]*application/ld\+json[^>]*>(.*?)</script>", page, re.S | re.I):
        try:
            data = json.loads(m.group(1))
        except json.JSONDecodeError:
            continue
        for item in data if isinstance(data, list) else data.get("@graph", [data]):
            if isinstance(item, dict) and "JobPosting" in str(item.get("@type", "")):
                job.title = item.get("title") or job.title
                if item.get("datePosted"):
                    try:
                        job.posted_date = datetime.fromisoformat(item["datePosted"][:10]).date()
                    except ValueError:
                        pass
                org = item.get("hiringOrganization") or {}
                job.company = org.get("name") or job.company
    if job.company == ODOO_SA["name"]:
        job.posted_date = None  # Odoo's openings stay posted all year: their 2023 dates don't say they're old
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S)
    if h1 and html_to_text(h1.group(1)):
        job.title = html_to_text(h1.group(1))
    main = re.search(r'(?is)<main[^>]*>(.*?)</main>', page)
    text = html_to_text(main.group(1) if main else page)
    job.description = without_sample(text)[:8000]
    job.location = find_location(page, text, job.url) or job.location


INDIAN_STATES = {"TN", "GJ", "KL", "MH", "KA", "DL", "TS", "TG", "AP", "UP", "HR", "WB", "RJ", "MP", "PB", "OR", "OD",
                 "CH", "GA", "BR", "JH", "UK", "AS"}


def find_location(page: str, text: str, url: str) -> str:
    """Where the job is, from the most reliable clue available. Empty when the page doesn't say."""
    # 1. Odoo website job pages: an icon labelled "Address" followed by "City, ST, Country"
    m = re.search(r'aria-label="Address"[^>]*>(.{0,300})', page, re.S)
    if m:
        loc = re.sub(r"\s*,\s*", ", ", re.sub(r"\s+", " ", html_to_text(m.group(1)).replace("\n", " "))).strip(" ,")
        loc = re.split(r"\s{2,}|\||<", loc)[0].strip(" ,")[:80]  # the 300 characters may end inside a tag
        if re.search(r"[A-Za-z]", loc):
            return loc
    # 2. a map-marker icon followed by "City , ST"
    for mk in re.finditer(r"fa-map-marker", page):
        near = re.sub(r"\s+", " ", html_to_text(page[mk.end():mk.end() + 250]))
        cm = re.search(r"\b([A-Z][A-Za-z .]{2,30}?)\s*,\s*([A-Z]{2})\b", near)
        if cm:
            return f"{cm.group(1).strip()}, {cm.group(2)}" + (", India" if cm.group(2) in INDIAN_STATES else "")
    # 3. an explicit "Location: ..." line in the description
    lm = re.search(r"(?:job\s+)?location\s*[:\-]\s*([^\n|]{3,60})", text, re.I)
    if lm:
        return lm.group(1).strip(" .")
    # 4. a city or country in the job link (e.g. ".../odoo-erp-consultant-toulouse-713")
    slug = url.rstrip("/").rsplit("/", 1)[-1].replace("-", " ")
    country = detect_country(slug)
    if country:
        city = next((w for w in slug.split() if detect_country(w) == country), "")
        return f"{city.title()}, {country}" if city and city.lower() != country.lower() else country
    return ""
