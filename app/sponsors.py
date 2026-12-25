"""Evidence about the employer for a job abroad: can it sponsor the visa?

Two public registers say which employers may sponsor a work visa: the UK's register of licensed sponsors (Skilled
Worker route) and the Dutch IND's register of recognised sponsors for work. Each is downloaded at most once a week and
kept in SHARED_DIR/sponsors (online, one copy for every account) as a short list of names. In the Gulf (UAE, Saudi Arabia, Qatar, Oman, Bahrain, Kuwait) the
law has the employer arrange the work visa, so a hire from abroad is usually sponsored unless the posting says it wants
people who already have a visa. For Germany and the Netherlands a stated salary is compared with the EU Blue Card
threshold.
"""
import csv
import gzip
import html
import io
import json
import os
import re
import unicodedata
from datetime import datetime, timedelta

import httpx

from . import pay
from .config import SHARED_DIR, log

FOLDER = SHARED_DIR / "sponsors"
WEEK = timedelta(days=7)
RETRY = timedelta(days=1)  # after a failed download
MIN_NAMES = 1000  # fewer means the page changed, not that the employers left (UK: about 120,000; NL: about 13,000)
BROWSER = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
UK_PAGE = "https://www.gov.uk/government/publications/register-of-licensed-sponsors-workers"
UK_API = "https://www.gov.uk/api/content/government/publications/register-of-licensed-sponsors-workers"
NL_PAGE = "https://ind.nl/en/public-register-recognised-sponsors/public-register-work"
REGISTERS = {"UK": "the UK register of licensed sponsors", "NL": "the Dutch IND register of recognised sponsors"}

GULF = {"UAE", "Saudi Arabia", "Qatar", "Oman", "Bahrain", "Kuwait"}
# A Gulf posting that wants people who already have a visa, or are already in the country.
_GULF_PLACE = r"(?:uae|dubai|abu dhabi|sharjah|ksa|saudi(?: arabia)?|riyadh|jeddah|qatar|doha|oman|muscat|bahrain|kuwait|gcc)"
GULF_OWN_VISA = re.compile(
    r"\bown (?:residence |work |employment )?visa\b|\bvisa[:\s-]+own\b|\bvisit visa\b|\btransfer(?:r)?able (?:residence |work )?visa\b"
    r"|\b(?:husband|spouse|father|family|dependent)(?:'s)? visa\b|\bvalid (?:residence |work )?visa (?:holders?|required|is required)\b"
    r"|\blocal hires? only\b|\blocal (?:candidates|applicants|residents) only\b|\bonly local (?:candidates|applicants|hires)\b"
    r"|\b(?:candidates|applicants)\b[^.\n]{0,25}\b(?:in|within|from|based in|residing in) (?:the )?" + _GULF_PLACE + r" only\b"
    + r"|\b" + _GULF_PLACE + r"[- ]based (?:candidates|applicants) only\b"
    r"|\bcurrently (?:residing|based|living|located) in (?:the )?" + _GULF_PLACE + r"\b"
    r"|\bimmediate joiners? in (?:the )?" + _GULF_PLACE + r"\b", re.I)

# EU Blue Card salary thresholds, gross per year, for the year named. Germany: the Federal Ministry of the Interior's
# figures for 2026 (the lower one is for shortage occupations, IT included, and new graduates), as published on
# https://www.make-it-in-germany.com/en/visa-residence/types/eu-blue-card (confirmed 14 Dec 2026 by
# https://taxnews.ey.com/news/2025-2249 and https://www.rtpartner.de/en/immigration/blaue-karte-eu-mindestgehalt-2026/;
# 2027: EUR 53,100 and 48,108.60). Netherlands: IND "Required amounts income requirements",
# 1 Jan-31 Dec 2026, https://ind.nl/en/required-amounts-income-requirements (EUR 5,942 a month without holiday pay;
# EUR 4,754 for recent graduates), times 12.
BLUE_CARD = {
    "Germany": {"year": 2026, "annual": 50_700, "lower": 45_934.20, "lower_for": "shortage occupations such as IT"},
    "Netherlands": {"year": 2026, "annual": 5_942 * 12, "lower": 4_754 * 12, "lower_for": "recent graduates"},
}
EU_COUNTRIES = {
    "Netherlands": ["netherlands", "nederland", "holland", "amsterdam", "rotterdam", "utrecht", "the hague", "den haag",
                    "eindhoven", "groningen", "delft", "leiden", "haarlem", "nijmegen", "tilburg", "breda", "arnhem",
                    "amstelveen", "hoofddorp", "schiphol", "zwolle", "almere", "amersfoort", "den bosch", "maastricht"],
    "Germany": ["germany", "deutschland", "berlin", "munich", "münchen", "hamburg", "frankfurt", "cologne", "köln", "ulm",
                "stuttgart", "düsseldorf", "dusseldorf", "leipzig", "dresden", "hanover", "hannover", "nuremberg",
                "nürnberg", "bonn", "karlsruhe", "mannheim", "essen", "dortmund", "bremen", "heidelberg", "darmstadt"],
}

# Words that end a company's name without telling companies apart.
LEGAL = {"ltd", "limited", "plc", "llp", "lp", "bv", "nv", "vof", "holding", "holdings", "group", "inc", "incorporated",
         "llc", "gmbh", "ag", "sa", "sarl", "corp", "corporation", "co", "cic", "pvt", "private", "the"}
# Words a register name or a posting may add to the same company ("Accenture (UK) Limited" for "Accenture").
GENERIC = LEGAL | {"uk", "gb", "united", "kingdom", "great", "britain", "england", "international", "global", "worldwide",
                   "europe", "european", "emea", "nederland", "netherlands", "benelux", "operations", "trading", "company"}


def normalise(name: str) -> str:
    """'Shell International Ltd.' -> 'shell international'; 'ASML Netherlands B.V.' -> 'asml netherlands'."""
    s = unicodedata.normalize("NFKD", name or "")
    s = "".join(c for c in s if not unicodedata.combining(c)).lower().replace("&", " and ")
    s = re.sub(r"\b([a-z])\.(?=[a-z]\b)", r"\1", s)  # b.v. -> bv., s.a.r.l. -> sarl.
    words = re.sub(r"['’]", "", s)
    words = re.sub(r"[^a-z0-9]+", " ", words).split()
    while words and words[0] == "the":
        words = words[1:]
    end = len(words)
    while end > 1 and words[end - 1] in LEGAL:
        end -= 1
    return " ".join(words[:end])


def _path(register: str):
    return FOLDER / f"{register.lower()}.json.gz"


_cache: dict = {}


def _load(register: str) -> dict | None:
    """The saved copy: {normalised name: name as listed}, or None when there's none yet."""
    p = _path(register)
    if not p.exists():
        return None
    stamp = p.stat().st_mtime
    hit = _cache.get(register)
    if hit and hit[0] == stamp:
        return hit[1]
    try:
        names = json.loads(gzip.decompress(p.read_bytes()))["names"]
    except (OSError, ValueError, KeyError) as e:
        log.warning("Sponsor register %s unreadable: %s", register, e)
        return None
    by_first: dict = {}
    for n in names:
        by_first.setdefault(n.split(" ", 1)[0], []).append(n)
    _cache[register] = (stamp, {"names": names, "by_first": by_first})
    return _cache[register][1]


def _save(register: str, names: dict, source: str) -> None:
    FOLDER.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"fetched": datetime.now().isoformat(timespec="seconds"), "source": source, "names": names},
                      ensure_ascii=False, separators=(",", ":"))
    tmp = _path(register).with_suffix(f".{os.getpid()}.tmp")  # online, two accounts may refresh it at once
    tmp.write_bytes(gzip.compress(body.encode()))
    tmp.replace(_path(register))  # whole or not at all: a failed write keeps the old copy


def _register_code(country: str) -> str | None:
    c = (country or "").strip().lower()
    return {"uk": "UK", "united kingdom": "UK", "gb": "UK", "nl": "NL", "netherlands": "NL"}.get(c)


def lookup(company: str, country: str) -> dict | None:
    """Is this company on the country's sponsor register? None when the country has no register here, or it hasn't
    been downloaded yet. The name must match whole words: "Shell" finds "Shell International Ltd" but never
    "Shellfish Ltd", and only extra words like "UK", "International" or "Holding" may differ."""
    register = _register_code(country)
    data = _load(register) if register else None
    q = normalise(company)
    if not data or len(q) < 2:
        return None
    names = data["names"]
    if q in names:
        return {"listed": True, "register": register, "name": names[q]}
    qw = q.split()
    best, similar = None, []
    for cand in ([] if all(w in GENERIC for w in qw) else data["by_first"].get(qw[0], [])):
        cw = cand.split()
        longer, shorter = (cw, qw) if len(cw) > len(qw) else (qw, cw)
        if longer[:len(shorter)] != shorter:
            continue
        if all(w in GENERIC for w in longer[len(shorter):]):
            if best is None or len(cand) < len(best):
                best = cand
        elif len(cw) > len(qw):
            similar.append(cand)
    if best:
        return {"listed": True, "register": register, "name": names[best]}
    # Not listed under this name. Longer names that start with it ("Amazon UK Services Ltd" for "Amazon") may be the
    # same employer under its legal name, or another company: shown to check, never counted either way.
    return {"listed": False, "register": register, "name": None,
            "similar": [names[c] for c in sorted(similar, key=len)[:3]]}


# Downloads

def _fetch(url: str) -> bytes:
    """One polite request with a time limit. Tests replace this (tests/conftest.py): nothing is downloaded there."""
    r = httpx.get(url, headers={"User-Agent": BROWSER, "Accept-Language": "en"}, timeout=httpx.Timeout(60, connect=20),
                  follow_redirects=True)
    r.raise_for_status()
    return r.content


def _uk_csv_url() -> str:
    """The CSV's address changes with each daily edition: read it from the gov.uk page's own data."""
    try:
        for a in json.loads(_fetch(UK_API))["details"]["attachments"]:
            if "csv" in (a.get("content_type") or "") or (a.get("url") or "").endswith(".csv"):
                return a["url"]
    except (httpx.HTTPError, ValueError, KeyError):
        pass
    found = re.search(r'href="(https://assets\.publishing\.service\.gov\.uk/[^"]+\.csv)"', _fetch(UK_PAGE).decode("utf-8", "replace"))
    if not found:
        raise ValueError("no CSV link on the gov.uk page")
    return found.group(1)


def parse_uk(raw: bytes) -> dict:
    """Organisations licensed for the Skilled Worker route."""
    out = {}
    for row in csv.DictReader(io.StringIO(raw.decode("utf-8-sig", "replace"))):
        name = (row.get("Organisation Name") or "").strip()
        if name and "skilled worker" in (row.get("Route") or "").lower():
            out.setdefault(normalise(name), name)
    out.pop("", None)
    return out


def parse_nl(raw: bytes) -> dict:
    """The organisation column of the IND's table (each name is the row's header cell)."""
    out = {}
    for cell in re.findall(r'<th[^>]*scope="row"[^>]*>(.*?)</th>', raw.decode("utf-8", "replace"), re.S):
        name = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", cell))).strip()
        if name:
            out.setdefault(normalise(name), name)
    out.pop("", None)
    return out


def _download(register: str) -> tuple[dict, str]:
    if register == "UK":
        url = _uk_csv_url()
        return parse_uk(_fetch(url)), url
    return parse_nl(_fetch(NL_PAGE)), NL_PAGE


def _state() -> dict:
    try:
        return json.loads((FOLDER / "state.json").read_text())
    except (OSError, ValueError):
        return {}


def refresh(force: bool = False, now: datetime | None = None) -> list[str]:
    """Download the registers that are a week old (or missing). A failed download keeps the old copy and is tried
    again the next day. Returns the registers that were updated."""
    now = now or datetime.now()
    state, done = _state(), []
    for register in REGISTERS:
        s = state.get(register, {})
        ok, tried = (datetime.fromisoformat(s[k]) if s.get(k) else None for k in ("ok", "tried"))
        if not force and ((ok and now - ok < WEEK) or (tried and now - tried < RETRY)):
            continue
        s["tried"] = now.isoformat(timespec="seconds")
        try:
            names, source = _download(register)
            if len(names) < MIN_NAMES:  # a changed page, not a real register: keep what we have
                raise ValueError(f"only {len(names)} names found")
            _save(register, names, source)
            s["ok"], s["count"], s["source"] = s["tried"], len(names), source
            done.append(register)
            log.info("Sponsor register %s updated: %d names", register, len(names))
        except Exception as e:  # offline, the site changed, a slow server: the old copy stays
            log.warning("Sponsor register %s not updated (the old copy stays): %s", register, e)
        state[register] = s
    if state:
        FOLDER.mkdir(parents=True, exist_ok=True)
        (FOLDER / "state.json").write_text(json.dumps(state, indent=1))
    return done


# What the scores use

def eu_country(location: str) -> str | None:
    """Netherlands or Germany when the location names one of them or their cities."""
    t = (location or "").lower()
    for country, words in EU_COUNTRIES.items():
        if any(re.search(rf"\b{re.escape(w)}\b", t) for w in words):
            return country
    return None


def gulf_own_visa(text: str) -> str | None:
    """The phrase in a Gulf posting that asks for people who already have a visa, if there is one."""
    m = GULF_OWN_VISA.search(text or "")
    return m.group(0).strip() if m else None


def evidence(job, auth) -> dict | None:
    """For a job abroad that needs a visa: {"kind": listed | not_listed | unsure | gulf | gulf_own_visa, "reason",
    "concern"}.
    None when there's nothing to say (a job at home, or no register for that country)."""
    if auth.scope != "abroad" or auth.sponsorship_required != "yes":
        return None
    if auth.country in GULF:
        phrase = gulf_own_visa(job.description or "")
        if phrase:
            return {"kind": "gulf_own_visa", "reason": f'In the Gulf the employer usually arranges the work visa, but this '
                                                       f'posting wants people who already have one ("{phrase}").',
                    "concern": f'The posting asks for candidates with their own visa or already in the country ("{phrase}").'}
        return {"kind": "gulf", "reason": "In the Gulf the employer arranges the work visa.", "concern": None}
    country = "UK" if auth.country == "United Kingdom" else "NL" if eu_country(job.location or "") == "Netherlands" else None
    company = getattr(job, "company", "") or ""
    hit = lookup(company, country) if country and company else None
    if not hit:
        return None
    where = REGISTERS[hit["register"]]
    if hit["listed"]:
        stop = "" if hit["name"].endswith(".") else "."
        return {"kind": "listed", "reason": f"On {where} as {hit['name']}{stop}", "concern": None,
                "register": hit["register"], "name": hit["name"]}
    if hit["similar"]:
        return {"kind": "unsure", "reason": f"Not on {where} under this name. Check whether the employer is one of "
                                            f"the similar names there: {'; '.join(hit['similar'])}",
                "concern": None, "register": hit["register"], "name": None}
    visa = "a Skilled Worker visa" if country == "UK" else "a highly skilled migrant permit"
    text = f"Not on {where}: it can't sponsor {visa} unless it registers."
    return {"kind": "not_listed", "reason": text, "concern": text, "register": hit["register"], "name": None}


def blue_card(job, auth) -> str | None:
    """For a job in Germany or the Netherlands that needs a visa and states its pay: does it meet the EU Blue Card
    salary threshold?"""
    if auth.scope != "abroad" or auth.country != "Europe":
        return None
    country = eu_country(job.location or "")
    rule = BLUE_CARD.get(country)
    low, high = job.salary_min_annual, job.salary_max_annual
    if not rule or not (low or high):
        return None
    cur = (job.salary_currency or "EUR").upper()
    low, high = (pay.convert(v, cur, "EUR") if v else None for v in (low, high))
    if low is None and high is None:
        return None
    low, high = low or high, high or low
    need, lower = rule["annual"], rule["lower"]
    head = f"EU Blue Card ({country}, {rule['year']}): needs EUR {need:,.0f} a year"
    if low >= need:
        return f"{head}; the stated pay meets it."
    if high >= need:
        return f"{head}; the stated pay meets it only at the top of the range."
    if high >= lower:
        return f"{head}; the stated pay is under it, but meets the EUR {lower:,.0f} for {rule['lower_for']}."
    return f"{head}; the stated pay is under it (EUR {lower:,.0f} for {rule['lower_for']})."


# What the job page shows

TONE = {"listed": "good", "gulf": "good", "unsure": "warn", "not_listed": "bad", "gulf_own_visa": "bad"}


def updated(register: str) -> str | None:
    """When this register was last downloaded, e.g. "12 Dec 2026"."""
    ok = _state().get(register, {}).get("ok")
    return f"{datetime.fromisoformat(ok):%d %b %Y}" if ok else None


def visa_box(job, profile: dict) -> dict | None:
    """For a job abroad that needs a visa, everything known about it in one place: {"lines": [(tone, text)],
    "source": when the register was downloaded, or that it isn't yet}. None when no visa is needed."""
    from .eligibility import decide_for
    auth = decide_for(job, profile)
    if auth.scope != "abroad" or auth.sponsorship_required != "yes":
        return None
    lines, employer = [], evidence(job, auth)
    if job.sponsorship == "offered":
        lines.append(("good", "The posting offers visa sponsorship."))
    elif job.sponsorship == "not_offered":
        lines.append(("bad", "The posting says it won't sponsor a visa."))
    elif not employer or employer["kind"] != "gulf":  # in the Gulf the employer arranges it anyway
        lines.append(("warn", "The posting doesn't say whether it sponsors a visa."))
    if employer:
        lines.append((TONE[employer["kind"]], employer["reason"]))
    if job.relocation == "offered":
        lines.append(("good", "The posting offers help with relocation."))
    blue, rule = blue_card(job, auth), BLUE_CARD.get(eu_country(job.location or "") or "")
    if blue:
        lines.append(("good" if blue.endswith("meets it.") else "warn" if "only at the top" in blue else "bad", blue))
    elif rule and auth.country == "Europe":
        lines.append(("warn", f"EU Blue Card ({eu_country(job.location)}, {rule['year']}): needs EUR {rule['annual']:,.0f} "
                              "a year; the posting doesn't state the pay, so ask before you apply."))
    register = _register_code("UK" if auth.country == "United Kingdom" else
                              "NL" if eu_country(job.location or "") == "Netherlands" else "")
    source = None
    if register:
        when = updated(register)
        source = (f"{REGISTERS[register][0].upper()}{REGISTERS[register][1:]} was downloaded on {when}; it's checked "
                  "again every week." if when else
                  f"{REGISTERS[register][0].upper()}{REGISTERS[register][1:]} isn't downloaded yet: it comes with the "
                  "next daily search.")
    return {"lines": lines, "source": source}
