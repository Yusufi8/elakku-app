"""Pull structured facts out of a job description with plain rules.

Everything here is a reading of the posting text. When the text does not say
something, the field stays empty: nothing is guessed.
"""
import re
from functools import lru_cache
from dataclasses import dataclass, field

# canonical skill -> regex alternatives (word-boundary matched, case-insensitive)
SKILLS: dict[str, list[str]] = {
    "python": [r"python"],
    "odoo": [r"odoo", r"openerp"],
    "odoo orm": [r"\borm\b"],
    "xml": [r"\bxml\b"],
    "postgresql": [r"postgre\s*sql", r"postgres"],
    "sql": [r"\bsql\b"],
    "mysql": [r"mysql"],
    "javascript": [r"javascript", r"\bjs\b"],
    "owl": [r"\bowl\b"],
    "qweb": [r"qweb"],
    "rest api": [r"rest\s*(ful)?\s*api", r"\bapis?\b"],
    "xml-rpc": [r"xml-?rpc", r"json-?rpc"],
    "postman": [r"postman"],
    "git": [r"\bgit\b", r"github", r"gitlab", r"version control"],
    "linux": [r"linux", r"ubuntu"],
    "html": [r"\bhtml"],
    "css": [r"\bcss\b"],
    "docker": [r"docker"],
    "django": [r"django"],
    "flask": [r"flask"],
    "odoo.sh": [r"odoo\.sh"],
    "webhooks": [r"webhooks?"],
    "sales": [r"\bsales\b"],
    "purchase": [r"purchase", r"procurement"],
    "inventory": [r"inventory", r"warehouse", r"stock"],
    "manufacturing": [r"manufacturing", r"\bmrp\b"],
    "invoicing": [r"invoic"],
    "accounting": [r"accounting", r"accounts", r"finance"],
    "crm": [r"\bcrm\b"],
    "hr": [r"\bhr\b", r"hrms", r"payroll"],
    "pos": [r"\bpos\b", r"point of sale"],
    "ecommerce": [r"e-?commerce", r"website builder"],
    "project": [r"\bproject management\b"],
    "quality": [r"\bquality\b"],
    "bom": [r"\bbom\b", r"bill of materials"],
    "data migration": [r"data migration", r"migration", r"opening (?:stock|balances?)"],
    "uat": [r"\buat\b", r"user acceptance"],
    "requirements analysis": [r"requirement(s)? (gathering|analysis)", r"gap analysis", r"business analysis"],
    "user training": [r"training", r"\btrain(?:s|ed)?\b[^.;\n]{0,40}?\b(?:end[- ]?)?users\b"],
    "localization": [r"locali[sz]ation", r"\bvat\b", r"\bgst\b", r"zatca"],
}

# Skills Odoo and ERP postings often ask for besides Odoo's own: other ERP systems, other languages and frameworks,
# cloud and delivery tools. Only for reading postings (a job asking for SAP or C# shows them as missing); a CV only
# ever names skills from your own profile.
ERP_NEIGHBOURS: dict[str, list[str]] = {
    "sap": [r"\bsap\b", r"s/4\s?hana", r"\babap\b"], "microsoft dynamics": [r"dynamics\s*(365|nav|ax|crm|bc)\b", r"\bd365\b", r"business central"],
    "netsuite": [r"netsuite"], "erpnext": [r"erpnext", r"\bfrappe\b"], "zoho": [r"\bzoho\b"], "tally": [r"\btally\b"],
    "salesforce": [r"salesforce"], "java": [r"\bjava\b(?!\s*script)"], "c#/.net": [r"c#", r"\.net\b", r"\bdotnet\b"],
    "php": [r"\bphp\b", r"laravel"], "react": [r"react\.?js", r"\breact\b"], "angular": [r"\bangular"], "typescript": [r"typescript"],
    "node.js": [r"node\.?js"], "aws": [r"\baws\b", r"amazon web services"], "azure": [r"\bazure\b"],
    "kubernetes": [r"kubernetes", r"\bk8s\b"], "ci/cd": [r"\bci\s*/\s*cd\b", r"jenkins", r"github actions", r"gitlab ci"],
    "agile/scrum": [r"\bagile\b", r"\bscrum\b"], "jira": [r"\bjira\b"], "power bi": [r"power\s?bi\b"],
    "magento": [r"magento"], "shopify": [r"shopify"], "woocommerce": [r"woocommerce"], "excel": [r"\bexcel\b", r"spreadsheets?\b"],
}

TECH_SKILLS = {"python", "odoo", "odoo orm", "xml", "postgresql", "sql", "mysql", "javascript", "owl", "qweb",
               "rest api", "xml-rpc", "postman", "git", "linux", "html", "css", "docker", "django", "flask",
               "odoo.sh", "webhooks"}

PREFERRED_HEADINGS = re.compile(
    r"(nice to have|good to have|preferred|bonus|plus|desirable|added advantage|advantageous|optional)", re.I)
# "Python is not required", "no coding needed": what a sentence says the job does NOT need is at most a plus.
NOT_REQUIRED = re.compile(r"\b(?:not|never)\s+(?:a\s+)?(?:required|mandatory|necessary|needed|essential|a must|expected)\b|"
                          r"\bno need (?:for|to)\b|\bdon'?t need\b|\bdoes(?:n'?t| not) need\b|"
                          r"\bno (?:\w+ ){1,2}(?:required|needed|necessary)\b", re.I)
REQUIRED_HEADINGS = re.compile(
    r"(requirements?|required|must have|must-have|qualifications?|skills|what we.re looking for|who you are|responsibilit)",
    re.I)

ERP_OTHER = re.compile(r"\b(sap|oracle|netsuite|dynamics 365|microsoft dynamics|d365|erpnext|frappe|tally|zoho|"
                       r"workday|peoplesoft|salesforce|jd edwards|epicor|acumatica|infor|otm|hcm)\b", re.I)


@dataclass
class Extracted:
    required_skills: list[str] = field(default_factory=list)
    preferred_skills: list[str] = field(default_factory=list)
    experience_text: str = ""
    experience_min_years: float | None = None
    salary_text: str = ""
    salary_currency: str = ""
    salary_min_annual: float | None = None
    salary_max_annual: float | None = None
    work_arrangement: str = "unknown"
    sponsorship: str = "unstated"
    relocation: str = "unstated"
    mentions_odoo: bool = False
    odoo_versions: list[str] = field(default_factory=list)
    other_erp: list[str] = field(default_factory=list)


@lru_cache(maxsize=None)
def _compiled(pattern: str) -> re.Pattern:
    """Every skill pattern compiled once: there are more than Python's own cache of 512 keeps."""
    return re.compile(pattern, re.I)


def _find_skills(text: str, vocab: dict | None = None) -> set[str]:
    return set(_find_skills_ordered(text, vocab))


_found: dict[tuple[int, str], tuple[dict, list[str]]] = {}  # (vocabulary, text) -> skills: a CV check asks again and again


def _find_skills_ordered(text: str, vocab: dict | None = None) -> list[str]:
    """Skills in the order the text first mentions them (earlier usually means more important).
    `vocab` is the person's skill list (fields.vocabulary); the original Odoo/ERP list by default."""
    vocab = vocab or SKILLS
    key = (id(vocab), text)
    hit = _found.get(key)
    if hit and hit[0] is vocab:  # the same list object (kept in the entry, so its id can't be reused meanwhile)
        return list(hit[1])
    first = {}
    for skill, patterns in vocab.items():
        hits = [m.start() for p in patterns if (m := _compiled(p).search(text))]
        if hits:
            first[skill] = min(hits)
    out = sorted(first, key=first.get)
    if len(_found) > 4000:
        _found.clear()
    _found[key] = (vocab, out)
    return list(out)


def split_sections(description: str) -> tuple[str, str]:
    """Return (required-ish text, preferred text). Lines after a 'nice to have'
    style heading count as preferred until a required-style heading appears.
    A line that itself says 'preferred'/'plus' also counts as preferred, and so does a sentence saying
    something is not required."""
    required, preferred = [], []
    in_preferred = False
    for raw in description.splitlines():
        line = raw.strip()
        if not line:
            continue
        short = len(line) < 60
        if short and PREFERRED_HEADINGS.search(line):
            in_preferred = True
            continue
        if short and REQUIRED_HEADINGS.search(line):
            in_preferred = False
        if in_preferred or PREFERRED_HEADINGS.search(line):
            preferred.append(line)
            continue
        for sentence in re.split(r"(?<=[.!?;])\s+|\s[—–-]\s", line):
            (preferred if NOT_REQUIRED.search(sentence) else required).append(sentence)
    return "\n".join(required), "\n".join(preferred)


NUM = r"(\d+(?:\.\d+)?)"
EXP_PATTERNS = [
    re.compile(NUM + r"\s*(?:-|–|to)\s*" + NUM + r"\s*\+?\s*(?:years?|yrs?)", re.I),
    re.compile(r"(?:minimum|min\.?|at least|atleast)\s*(?:of\s*)?" + NUM + r"\s*\+?\s*(?:years?|yrs?)", re.I),
    re.compile(NUM + r"\s*\+\s*(?:years?|yrs?)", re.I),
    re.compile(NUM + r"\s*(?:years?|yrs?)\s*(?:of\s*)?(?:experience|exp)", re.I),
    re.compile(r"(?:experience|exp)\s*[:\-]?\s*" + NUM + r"\s*(?:years?|yrs?)", re.I),
]


# A sentence about the company ("Odoo Gold Partner with 12+ years of experience"), not about the candidate.
COMPANY_SENTENCE = re.compile(r"\b(we|our|us|company|founded|established|partner|clients?|team of|since|history|in business)\b", re.I)
CANDIDATE_WORDS = re.compile(r"\b(you|your|candidates?|applicants?|requir\w*|must|should|minimum|at least|need|needs|looking for|"
                             r"seeking|hiring|ideal(ly)?|expect\w*)\b", re.I)


def _sentence(text: str, start: int, end: int) -> str:
    a = max(text.rfind(".", 0, start), text.rfind("\n", 0, start)) + 1
    ends = [i for i in (text.find(".", end), text.find("\n", end)) if i != -1]
    return text[a:min(ends) if ends else len(text)]


def parse_experience(text: str) -> tuple[str, float | None]:
    fresher = re.search(r"\bfreshers?\b", text, re.I) and not re.search(
        r"\b(no|not|non)[- ]?freshers?\b|freshers?\s+(need not|not|cannot|can't|are not|will not)", text, re.I)
    if fresher and not re.search(r"\d+\s*(?:\+|-|–|to)?\s*\d*\s*(?:years?|yrs?)", text, re.I):
        return "Fresher", 0.0
    for pat in EXP_PATTERNS:
        for m in pat.finditer(text):
            low = float(m.group(1))
            if low > 25:  # e.g. "founded 50 years ago"
                continue
            sentence = _sentence(text, m.start(), m.end())
            if COMPANY_SENTENCE.search(sentence) and not CANDIDATE_WORDS.search(sentence):
                continue  # the company's history, not what the job asks for
            return m.group(0).strip(), low
    return "", None


def _amount(num: str, unit: str) -> float:
    value = float(num.replace(",", ""))
    unit = (unit or "").lower()
    if unit in ("k", "thousand"):
        value *= 1_000
    elif unit in ("l", "lakh", "lakhs", "lac", "lacs", "lpa"):
        value *= 100_000
    elif unit in ("cr", "crore"):
        value *= 10_000_000
    elif unit in ("m", "million"):
        value *= 1_000_000
    return value


CURRENCY = r"(₹|rs\.?|inr|a\$|s\$|\$|usd|aed|sgd|€|eur|£|gbp|\b(?:sar|qar|omr|bhd|kwd|myr|aud|nzd|chf|kes|zar)\b)"
UNIT = r"(?:(k|thousand|lakhs?|lacs?|lpa|l|crore|cr|million|m)\b)?"  # \b: "monthly" is not "m(illion)"
SALARY_RANGE = re.compile(
    CURRENCY + r"?\s*" + r"(\d[\d,]*(?:\.\d+)?)\s*" + UNIT + r"\s*(?:-|–|to)\s*" + CURRENCY + r"?\s*"
    + r"(\d[\d,]*(?:\.\d+)?)\s*" + UNIT + r"\s*(" + CURRENCY + r")?\s*(per month|/\s*month|a month|monthly|month|pm|p\.m\.|per annum|/\s*year|/\s*yr|/\s*annum|a year|per[- ]year|annually|lpa|pa|p\.a\.)?",
    re.I)
CURRENCY_MAP = {"₹": "INR", "rs": "INR", "rs.": "INR", "inr": "INR", "$": "USD", "usd": "USD", "aed": "AED",
                "sgd": "SGD", "€": "EUR", "eur": "EUR", "£": "GBP", "gbp": "GBP", "a$": "AUD", "s$": "SGD",
                **{c: c.upper() for c in ("sar", "qar", "omr", "bhd", "kwd", "myr", "aud", "nzd", "chf", "kes", "zar")}}


def parse_salary(text: str) -> tuple[str, str, float | None, float | None]:
    """Return (verbatim text, currency, min per year, max per year)."""
    for m in SALARY_RANGE.finditer(text):
        cur1, n1, u1, cur2, n2, u2, cur3, _, period = m.groups()
        cur = next((c for c in (cur1, cur2, cur3) if c), None)
        unit_hint = (u1 or u2 or "").lower()
        period = (period or "").lower()
        context = text[max(0, m.start() - 40):m.end() + 40].lower()
        if not cur and unit_hint not in ("l", "lakh", "lakhs", "lac", "lacs", "lpa") and "salary" not in context \
                and "ctc" not in context and "compensation" not in context:
            continue  # probably not money, e.g. "2-4 years"
        if re.search(r"(years?|yrs?)", text[m.end():m.end() + 8], re.I):
            continue
        if not cur and all(re.fullmatch(r"(19|20)\d\d", n) for n in (n1, n2)):
            continue  # "2023-2024 pass outs" is a batch of graduates, not pay
        if not cur and re.search(r"\b(call|phone|mobile|contact|whatsapp|tel)\b", context):
            continue  # "call 98400-12345"
        u1 = u1 or u2
        u2 = u2 or u1
        low, high = _amount(n1, u1), _amount(n2, u2)
        if low > high:
            low, high = high, low
        monthly = any(k in period for k in ("month", "pm", "p.m")) or "per month" in context or "/month" in context
        currency = CURRENCY_MAP.get((cur or "").lower().rstrip("."), "INR" if unit_hint in ("l", "lakh", "lakhs", "lac", "lacs", "lpa") else "")
        if not currency and ("₹" in context or "inr" in context or "lpa" in context):
            currency = "INR"
        yearly = bool(period) and not monthly
        if not monthly and not yearly and not unit_hint and currency in ("INR", "") and high < 150_000:
            monthly = True  # "Salary: 15000 - 20000" in India is a monthly figure; no Indian job pays that a year
        if monthly:
            low, high = low * 12, high * 12
        if high < 1000:  # amounts like "3-5" with no unit: not interpretable
            continue
        return m.group(0).strip(), currency, low, high
    m = SINGLE_LPA.search(text)  # "Up to 6 LPA", "CTC: 4.5 LPA"
    if m:
        value = float(m.group(2)) * 100_000
        return m.group(0).strip(), "INR", (None if m.group(1) else value), value
    return "", "", None, None


SINGLE_LPA = re.compile(r"(up ?to\s+)?(?:ctc|salary|package)?\s*[:\-]?\s*(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*(?:lpa|lakhs? (?:per annum|p\.?a\.?))", re.I)


def parse_work_arrangement(text: str, location: str = "") -> str:
    t = f"{location}\n{text}".lower()
    # "provide remote support" describes the work, not where it is done
    t = re.sub(r"remote (support|assistance|troubleshooting|teams?|clients?|users?|access|desktop|sessions?|servers?)", " ", t)
    if re.search(r"\bhybrid\b", t):
        return "hybrid"
    if re.search(r"remote\s*[:\-]\s*no\b|\bnot (a |an )?(fully )?remote\b|\bnon[- ]remote\b|\bno remote\b", t):
        return "onsite"
    if re.search(r"\b(fully remote|remote[- ]first|100% remote|work from home|wfh|remote \(|remote,|remote$|remote\b)", t) \
            and not re.search(r"no remote|not remote|remote not", t):
        if re.search(r"\b(on-?site|in-?office|work from office|wfo|in person)\b", t) and not re.search(r"remote[- ]first|fully remote", t):
            return "unknown"  # says both remote and on-site: let the candidate ask
        return "remote"
    if re.search(r"\b(on-?site|in-?office|work from office|wfo|in person)\b", t):
        return "onsite"
    return "unknown"


# Checked before anything that sounds like an offer: "Visa sponsorship is not available" mentions sponsorship too.
NO_SPONSORSHIP = [
    r"(no|not|unable to|cannot|can't|won't|will not|do not|does not|don't|doesn't)\s+(be able to\s+)?(offer|provide|support)?"
    r"\s*(any\s+)?(visa\s+|work\s+|employment\s+)?sponsor",
    r"sponsor\w*[^.\n]{0,40}\b(not|un)\s?(available|offered|provided|possible)",
    r"requir\w*\s+(visa\s+|work\s+)?sponsorship[^.\n]{0,60}(not be considered|ineligible|cannot|can't|unable|will not)",
    r"must (already )?(have|hold|possess) (a |an |the )?(valid )?(right|authori[sz]ation|work permit|work visa|employment visa"
    r"|[a-z]+ (work |employment )?visa)",
    r"(citizens?|green card|permanent residents?) only",
    r"without (the need for |requiring )?(visa |work )?sponsorship",
]


def parse_sponsorship(text: str) -> tuple[str, str]:
    t = text.lower()
    sponsorship = "unstated"
    if any(re.search(p, t) for p in NO_SPONSORSHIP):
        sponsorship = "not_offered"
    elif re.search(r"visa sponsorship|sponsor (your |a |the )?(work |employment )?visa|work visa (provided|support)|we sponsor"
                   r"|(provide|offer|arrange|support)\w*[^.\n]{0,30}\b(employment|work) visa"
                   r"|(employment|work) visa[^.\n]{0,20}\b(provided|offered|sponsored|support)", t):
        sponsorship = "offered"
    if re.search(r"\bno relocation\b|relocation[^.\n]{0,30}\b(not|un)\s?(available|offered|provided|possible)"
                 r"|(not|cannot|can't|won't|unable to|do not|does not)\s+(offer|provide|support|cover)[^.\n]{0,20}relocation", t):
        relocation = "unstated"  # a refusal is never "offered"
    else:
        relocation = "offered" if re.search(r"relocation (assistance|support|package|allowance|provided)", t) else "unstated"
    return sponsorship, relocation


def extract(description: str, title: str = "", location: str = "", vocab: dict | None = None) -> Extracted:
    full = f"{title}\n{description}"
    req_text, pref_text = split_sections(description)
    required = _find_skills_ordered(f"{title}\n{req_text}", vocab)
    preferred = [s for s in _find_skills_ordered(pref_text, vocab) if s not in required]
    ex = Extracted(required_skills=required, preferred_skills=preferred)
    ex.experience_text, ex.experience_min_years = parse_experience(full)
    ex.salary_text, ex.salary_currency, ex.salary_min_annual, ex.salary_max_annual = parse_salary(full)
    ex.work_arrangement = parse_work_arrangement(description, location)
    ex.sponsorship, ex.relocation = parse_sponsorship(full)
    ex.mentions_odoo = bool(re.search(r"odoo|openerp", full, re.I))
    ex.odoo_versions = sorted(set(re.findall(r"(?:odoo|v|version)\s*(\d{2})(?!\d)", full, re.I)))
    ex.other_erp = sorted({m.group(0).lower() for m in ERP_OTHER.finditer(full)})
    return ex
