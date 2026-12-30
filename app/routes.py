"""How to apply to a job, found by itself: the company's own site and the address that takes applications.

Searched in this order, stopping at the first hit (research, 24 Dec 2026: docs/plan-2026-12-sprint7-zero-effort.md):

    1. an address written in the job post                                  95%  "in the job post"
    2. a hiring address (hr@, careers@, jobs@…) on the company's careers,
       jobs or contact page                                                 90%  "on <page>"
    3. the company's general address (info@, contact@) on its site          70%  "general address on <page>"
    4. a person's address on the company's careers page                     60%
    5. careers@<their domain>, when the domain takes email (its MX record)  35%  a GUESS: the button says so

The company's site comes from the job's own link when it's the company's site, else from the Odoo partner directory
(app/sources/odoo_partners.py, names matched). Pages are read politely (robots.txt, a pause between requests: the
polite fetcher), at most 7 per company, and each company is looked up once a fortnight. Nothing asks a mail server
whether a mailbox exists (it gets your address blacklisted, and Render and home connections block it). No search
engine is used: the free ones are gone or need a card.

What's found is kept with where it was found and the words around it (data/routes.json), so the card in Telegram can
show it, and nothing is sent to a guessed address without your tap on a button that says "guess".
"""
import html
import json
import re
import time
from difflib import SequenceMatcher
from urllib.parse import urljoin, urlsplit

from .config import DATA_DIR, log

STORE = DATA_DIR / "routes.json"
DAYS = 14
PAGES = ("", "/careers", "/career", "/jobs", "/contactus", "/contact", "/contact-us", "/about-us")
MAX_PAGES = 7
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
OBFUSCATED = re.compile(r"([A-Za-z0-9._%+-]+)\s*[\[\(\{]\s*at\s*[\]\)\}]\s*([A-Za-z0-9-]+(?:\s*[\[\(\{]\s*dot\s*[\]\)\}]\s*[A-Za-z0-9-]+)+)", re.I)
HIRING = re.compile(r"^(hr|careers?|jobs?|recruit\w*|talent\w*|hiring|people|resume|cv|apply|hrd|placements?|join\w*)[._-]?", re.I)
HIRING_WORD = re.compile(r"recruit|career|job|talent|hiring|\bhr\b|vacatur|vacanc|bewerb|stellen|emploi|empleo|lavora|"
                         r"werken|rekryt|apply|cv\b", re.I)
GENERAL = re.compile(r"^(info|contact|hello|enquir\w*|inquir\w*|office|admin|mail|team)[._-]?", re.I)
NEVER = re.compile(r"^(no-?reply|donotreply|support|sales|billing|accounts?|privacy|abuse|webmaster|postmaster|marketing|"
                   r"press|media|security|legal|feedback|newsletter)[._-]?|example\.|sentry|wixpress|\.(png|jpe?g|gif|svg|webp)$", re.I)
JOB_SITES = re.compile(r"linkedin\.|indeed\.|naukri\.|shine\.com|glassdoor|monster|foundit|timesjobs|cutshort|instahyre|"
                       r"himalayas|arbeitnow|jooble|wellfound|angel\.co|google\.|lever\.co|greenhouse\.io|ashbyhq|"
                       r"workable|smartrecruiters|myworkdayjobs|odoo\.com", re.I)
FREE_MAIL = re.compile(r"@(gmail|yahoo|hotmail|outlook|live|rediffmail|icloud|proton(mail)?)\.", re.I)


# --- what's kept --------------------------------------------------------------------------------------------------

def _load() -> dict:
    try:
        return json.loads(STORE.read_text())
    except (FileNotFoundError, ValueError):
        return {}


def _save(data: dict) -> None:
    STORE.parent.mkdir(parents=True, exist_ok=True)
    STORE.write_text(json.dumps(data, ensure_ascii=False, indent=1))


def kept(job) -> dict | None:
    """What was found for this job: {"email", "confidence", "source", "url", "quote", "guess", "site"} or None."""
    found = _load().get("jobs", {}).get(str(job.id))
    return found or None


def mark_bad(email: str) -> None:
    """A bounce came back from this address: it's never offered again."""
    data = _load()
    data.setdefault("bad", [])
    if email.lower() not in data["bad"]:
        data["bad"].append(email.lower())
    for k, v in list(data.get("jobs", {}).items()):
        if (v or {}).get("email", "").lower() == email.lower():
            data["jobs"][k] = None
    _save(data)


# --- reading pages ------------------------------------------------------------------------------------------------

def _decode_cf(hexstr: str) -> str:
    """Cloudflare's hidden addresses (data-cfemail): the first byte is the key."""
    try:
        b = bytes.fromhex(hexstr)
        return "".join(chr(c ^ b[0]) for c in b[1:])
    except ValueError:
        return ""


def emails_in(page: str) -> list[tuple[str, str]]:
    """Addresses on a page, with the words around each: mailto links, plain text, "hr [at] acme [dot] com", and
    Cloudflare's hidden ones."""
    found = []
    for m in re.finditer(r'data-cfemail="([0-9a-fA-F]+)"', page):
        found.append((_decode_cf(m.group(1)), m.start()))
    for m in re.finditer(r'mailto:([^"\'?>\s]+)', page, re.I):
        found.append((html.unescape(m.group(1)), m.start()))
    text = html.unescape(re.sub(r"<[^>]+>", " ", re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", page)))
    text = re.sub(r"\s+", " ", text)
    for m in EMAIL.finditer(text):
        found.append((m.group(0), -m.start() - 1))
    for m in OBFUSCATED.finditer(text):
        domain = re.sub(r"\s*[\[\(\{]\s*dot\s*[\]\)\}]\s*", ".", m.group(2), flags=re.I)
        found.append((f"{m.group(1)}@{domain}", -m.start() - 1))
    out, seen = [], set()
    for email, at in found:
        email = email.strip().strip(".").lower()
        if not EMAIL.fullmatch(email) or email in seen or NEVER.search(email.split("@")[0]) or NEVER.search(email):
            continue
        seen.add(email)
        where = text[max(0, -at - 1 - 80):-at - 1 + len(email) + 80] if at < 0 else ""
        out.append((email, where.strip()))
    return out


def _domain(url: str) -> str:
    host = urlsplit(url).netloc.lower().split(":")[0]
    return re.sub(r"^www\d?\.", "", host)


def _same_org(email: str, domain: str) -> bool:
    d = email.split("@")[1]
    return d == domain or d.endswith("." + domain) or domain.endswith("." + d)


def rank(email: str, page_url: str, domain: str) -> tuple[int, str]:
    """(confidence, why) for an address found on the company's page. An address on the careers page beats a general
    one: it's where the company points people who want to work there."""
    local = email.split("@")[0]
    careers_page = bool(re.search(r"career|job|join|hiring|vacanc|recruit", page_url, re.I))
    own = _same_org(email, domain)
    if HIRING.match(local):
        return (90 if own else 80), "hiring address"
    if careers_page and own and HIRING_WORD.search(local):  # "subsidiary-recruitment@", "vacatures@", "bewerbung@"
        return 75, "an address on the careers page"
    if GENERAL.match(local):
        return (70 if own else 55), "general address"
    if careers_page and own:  # a person's address: maybe the recruiter, maybe not
        return 60, "an address on the careers page"
    return 0, ""


# Countries an address or page can be marked for ("contactfr@", "hr.uk@", "/de/contact").
ISO = {"india": "in", "france": "fr", "luxembourg": "lu", "switzerland": "ch", "germany": "de", "belgium": "be",
       "netherlands": "nl", "spain": "es", "italy": "it", "united kingdom": "uk", "united states": "us",
       "united arab emirates": "ae", "uae": "ae", "saudi arabia": "sa", "qatar": "qa", "kuwait": "kw", "oman": "om",
       "bahrain": "bh", "canada": "ca", "australia": "au", "singapore": "sg", "malaysia": "my", "austria": "at",
       "portugal": "pt", "poland": "pl", "morocco": "ma", "mexico": "mx", "ireland": "ie", "denmark": "dk",
       "sweden": "se", "norway": "no", "finland": "fi", "egypt": "eg", "kenya": "ke", "south africa": "za",
       "thailand": "th", "vietnam": "vn", "indonesia": "id", "philippines": "ph", "hong kong": "hk", "japan": "jp",
       "brazil": "br", "chile": "cl", "colombia": "co", "peru": "pe", "argentina": "ar", "tunisia": "tn"}
CODES = set(ISO.values()) | {"gb"}


def job_country(job) -> str:
    """The two-letter code of the job's country ("in"), or "" when the post doesn't say."""
    try:
        from .geo import where
        name = (where(job).get("country") or "").lower()
    except Exception:
        name = ""
    return ISO.get(name, "")


def marked_for(email: str, page_url: str) -> str:
    """The country an address is for, when it says so: "contactfr@" → "fr", an address on /de/contact → "de"."""
    local = email.split("@")[0].lower()
    m = HIRING.match(local) or GENERAL.match(local)
    tail = re.sub(r"^[._-]", "", local[m.end():]) if m else ""
    if tail in CODES and local not in ("contactus", "joinus", "mailus", "infous"):  # "contact us", not the US
        return "uk" if tail == "gb" else tail
    seg = re.match(r"^/([a-z]{2})(?:[-_][a-z]{2})?/", urlsplit(page_url).path.lower())
    return seg.group(1) if seg and seg.group(1) in CODES and seg.group(1) not in ("en",) else ""


def fit(found: dict, country: str) -> int:
    """An address's confidence for this job: lower when it's marked for another country than the job's."""
    conf = found["confidence"]
    if not country or found.get("guess"):
        return conf
    mark = marked_for(found["email"], found.get("url") or "")
    if mark and mark != country:
        return max(conf - 30, 30)
    return conf + 3 if mark == country else conf


# --- the company's site -------------------------------------------------------------------------------------------

def _norm(name: str) -> str:
    name = re.sub(r"\b(private|pvt|ltd|limited|llp|inc|llc|gmbh|technologies|technology|tech|solutions|software|"
                  r"consulting|consultancy|services|systems|infotech|india|global|the)\b\.?", " ", (name or "").lower())
    return re.sub(r"[^a-z0-9]", "", name)


def company_site(job) -> str:
    """The company's own website: the job's link when it's on the company's site, else the Odoo partner directory."""
    for url in (job.apply_url, job.job_url):
        if url and url.startswith("http") and not JOB_SITES.search(urlsplit(url).netloc):
            parts = urlsplit(url)
            return f"{parts.scheme}://{parts.netloc}"
    want = _norm(job.company)
    if len(want) < 3:
        return ""
    try:
        from .sources.odoo_partners import COUNTRIES, cached
        partners = [p for c in COUNTRIES.values() for p in cached(c)]
    except Exception:
        partners = []
    best, score = "", 0.0
    for p in partners:
        have = _norm(p.get("name", ""))
        s = 1.0 if have == want else SequenceMatcher(None, have, want).ratio() if have else 0
        if s > score:
            best, score = p.get("site", ""), s
    if score >= 0.88 and best:
        parts = urlsplit(best)
        return f"{parts.scheme}://{parts.netloc}"
    return _site_in_text(job) or _site_by_name(job.company) or _site_by_wikidata(job.company, job_country(job))


def _site_in_text(job) -> str:
    """A web address the post itself gives ("visit www.acme.in"), when its name matches the company's."""
    want = _norm(job.company)
    for m in re.finditer(r"\b(?:https?://)?(?:www\.)?([a-z0-9-]+\.(?:com|in|co\.in|io|net|org|tech|ai|co))\b",
                         (job.description or "").lower()):
        host = m.group(1)
        if JOB_SITES.search(host) or FREE_MAIL.search("@" + host):
            continue
        name = re.sub(r"[^a-z0-9]", "", host.split(".")[0])
        if name and (name in want or want in name or SequenceMatcher(None, name, want).ratio() >= 0.8):
            return f"https://{'www.' if not host.startswith('www.') else ''}{host}"
    return ""


def _site_by_name(company: str) -> str:
    """Try the obvious addresses for the company's name (acme.com, acme.in, acme.co.in, with and without a word
    like "tech"): kept only when the home page names the company. A few seconds; once a fortnight per company."""
    want = _norm(company)
    if len(want) < 4:
        return ""
    full = re.sub(r"[^a-z0-9]", "", re.sub(r"\b(private|pvt|ltd|limited|llp|inc|llc)\b\.?", " ", (company or "").lower()))
    words = [w for w in re.findall(r"[a-z0-9]+", (company or "").lower())]
    for stem in dict.fromkeys([full, want]):
        for tld in (".com", ".in", ".co.in"):
            host = stem + tld
            page = _fetch(f"https://www.{host}") or _fetch(f"https://{host}")
            title = " ".join(re.findall(r"(?is)<title[^>]*>(.*?)</title>", page or "")[:1]).lower()
            if page and words and (words[0] in title or words[0] in (page[:20000].lower())):
                return f"https://www.{host}"
    return ""


WIKIDATA = "https://www.wikidata.org/w/api.php"


def _legal_name_off(company: str) -> str:
    """"Grüne Erde GmbH" → "Grüne Erde": search engines match the name people use."""
    name = re.sub(r"(?i)\b(private|pvt|ltd|limited|llp|inc|llc|gmbh|s\.?a\.?|s\.?a\.?s|b\.?v|ag|co\.?,?)\.?(?=\s|$|,)", " ",
                  company or "")
    return re.sub(r"\s+", " ", name).strip(" ,.-")


def _site_by_wikidata(company: str, country: str = "") -> str:
    """The company's official website from Wikidata (free, open, no key; property P856), when an entry's name matches
    the company's and, when both are known, its country (P17) is the job's: two firms can share a name. Known
    companies only; small firms usually have no entry."""
    import httpx
    from .sources.fetch import USER_AGENT
    want = _norm(company)
    if len(want) < 3:
        return ""
    h = {"User-Agent": USER_AGENT}  # generic: nothing about who runs it
    try:
        r = httpx.get(WIKIDATA, params={"action": "wbsearchentities", "search": _legal_name_off(company)[:80],
                                        "language": "en", "type": "item", "limit": 5, "format": "json"},
                      headers=h, timeout=15)
        ids = [e["id"] for e in r.json().get("search") or []
               if _norm(e.get("label", "")) == want or SequenceMatcher(None, _norm(e.get("label", "")), want).ratio() >= 0.9]
        if not ids:
            return ""
        r = httpx.get(WIKIDATA, params={"action": "wbgetentities", "ids": "|".join(ids[:3]), "props": "claims",
                                        "format": "json"}, headers=h, timeout=15)
        entities = r.json().get("entities") or {}

        def values(qid, prop):
            return [((c.get("mainsnak") or {}).get("datavalue") or {}).get("value")
                    for c in ((entities.get(qid) or {}).get("claims") or {}).get(prop) or []]

        for qid in ids[:3]:
            lands = [v.get("id") for v in values(qid, "P17") if isinstance(v, dict) and v.get("id")]
            if country and not lands:
                continue  # no country on the entry: can't tell it's this firm
            if country:
                got = httpx.get(WIKIDATA, params={"action": "wbgetentities", "ids": "|".join(lands[:5]), "props": "claims",
                                                  "format": "json"}, headers=h, timeout=15).json().get("entities") or {}
                codes = {str(((c.get("mainsnak") or {}).get("datavalue") or {}).get("value") or "").lower()
                         for e in got.values() for c in ((e.get("claims") or {}).get("P297") or [])}
                if ("gb" if country == "uk" else country) not in codes:
                    continue  # a firm of the same name in another country
            for url in values(qid, "P856"):
                url = url if isinstance(url, str) else ""
                if url.startswith("http") and not JOB_SITES.search(urlsplit(url).netloc):
                    parts = urlsplit(url)
                    return f"{parts.scheme}://{parts.netloc}"
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:
        log.info("Wikidata lookup for %s: %s", company, type(e).__name__)
    return ""


def _mx(domain: str) -> bool:
    """Does the domain take email (an MX record), asked over DNS-over-HTTPS (Cloudflare's free resolver)?"""
    import httpx
    try:
        r = httpx.get("https://cloudflare-dns.com/dns-query", params={"name": domain, "type": "MX"},
                      headers={"accept": "application/dns-json"}, timeout=10)
        return any(a.get("type") == 15 for a in r.json().get("Answer") or [])
    except Exception:
        return False


def _fetch(url: str) -> str:
    from .sources.fetch import Blocked, get
    try:
        r = get(url, timeout=20, count=False)  # an address lookup, not a search's page
    except Blocked:
        return ""
    return r.text if r else ""


# --- the search ---------------------------------------------------------------------------------------------------

def find(job, refresh: bool = False) -> dict | None:
    """The best address to apply to this job by email, found and kept (see the module's notes). None when nothing
    was found; then the job's form or site is the way."""
    from .channels import detect
    data = _load()
    jobs, bad = data.setdefault("jobs", {}), set(data.get("bad") or [])
    key = str(job.id)
    if not refresh and key in jobs and time.time() - (data.get("at", {}).get(key) or 0) < DAYS * 86400:
        return jobs[key]
    result = None
    posted = (detect(job).get("email") or "").strip().lower()
    if posted and posted not in bad:
        result = {"email": posted, "confidence": 95, "source": "in the job post", "url": job.job_url or "",
                  "quote": _around(job.description or "", posted), "guess": False, "site": ""}
    site = "" if result else company_site(job)
    if site and not result:
        result = _from_site(site, bad, data, job_country(job))
    jobs[key] = result
    data.setdefault("at", {})[key] = time.time()
    _save(data)
    return result


def _around(text: str, email: str) -> str:
    i = text.lower().find(email)
    return re.sub(r"\s+", " ", text[max(0, i - 80):i + len(email) + 60]).strip() if i >= 0 else ""


def _from_site(site: str, bad: set, data: dict, country: str = "") -> dict | None:
    """Read the company's pages (once a fortnight per company) and pick the best address for a job in `country`."""
    domain = _domain(site)
    sites = data.setdefault("sites", {})
    cached = sites.get(domain)
    if cached and time.time() - cached.get("at", 0) < DAYS * 86400:
        found = cached["found"]
    else:
        found, pages, read = [], [site.rstrip("/") + p for p in PAGES], 0
        home = _fetch(pages[0])
        if home:  # the site's own links to its careers and contact pages come first
            links = re.findall(r'href="([^"#]+)"', home)
            own = [urljoin(site + "/", u) for u in links
                   if re.search(r"career|job|join|contact|hiring", u, re.I) and _domain(urljoin(site + "/", u)) == domain]
            pages = [pages[0]] + list(dict.fromkeys(own[:4] + pages[1:]))
        for url in pages:
            if read >= MAX_PAGES:
                break
            page = home if url == pages[0] else _fetch(url)
            read += 1
            for email, where in emails_in(page or ""):
                conf, why = rank(email, url, domain)
                if conf:
                    found.append({"email": email, "confidence": conf, "why": why, "url": url, "quote": where[:200]})
        guess = f"careers@{domain}"
        if not any(f["confidence"] >= 60 for f in found) and _mx(domain):
            found.append({"email": guess, "confidence": 35, "why": "a guess: nothing published, but the domain takes email",
                          "url": site, "quote": "", "guess": True})
        sites[domain] = {"at": time.time(), "found": found}
    for f in found:  # kept pages are scored again with today's rules
        again = (0, "") if f.get("guess") else rank(f["email"], f["url"], domain)
        if again[0]:
            f["confidence"], f["why"] = again
    ok = [f for f in found if f["email"] not in bad and not FREE_MAIL.search(f["email"])]
    if not ok:
        return None
    best = max(ok, key=lambda f: (fit(f, country), "career" in f["url"]))
    conf = fit(best, country)
    path = urlsplit(best["url"]).path or "/"
    source = best["why"] if best.get("guess") else f"{best['why']} on {domain}{path if path != '/' else ''}"
    mark = "" if best.get("guess") else marked_for(best["email"], best["url"])
    if mark and country and mark != country:
        source += f" (for {mark.upper()}, not the job's country)"
    return {"email": best["email"], "confidence": min(conf, 95), "source": source, "url": best["url"],
            "quote": best.get("quote", ""), "guess": bool(best.get("guess")), "site": site}


def find_many(db, jobs, limit: int = 40) -> dict:
    """Look up the address for the best jobs that don't have one yet (the daily search calls this). {"looked", "found"}."""
    looked = found = 0
    for job in jobs[:limit]:
        try:
            r = find(job)
        except Exception as e:  # one company's broken page doesn't stop the rest
            log.info("Route for job %s: %s", job.id, type(e).__name__)
            continue
        looked += 1
        found += bool(r)
    return {"looked": looked, "found": found}
