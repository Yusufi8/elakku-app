"""Work-authorization decision for one job: does the candidate need a visa?

The candidate is authorized to work in the countries their profile lists (application_facts.authorized_to_work_in,
asked in the first-run questions); India when it lists none. Remote eligibility (can I do this job from home?) and
visa sponsorship (do I need a work permit for the employer's country?) are separate questions: a foreign employer
that lets you work from your own country needs no visa from you.
"""
import re
from dataclasses import asdict, dataclass

from .places import EUROPE_PLACES, GULF_AND_ASIA, INDIA_PLACES, UK_PLACES, US_PLACES, us_state_code

def abroad_answer(home: str = "India") -> str:
    return (f"Yes. I am currently based in {place_name(home)} and would require employment visa sponsorship "
            "to work in the advertised country.")


def review_placeholder(home: str = "India") -> str:
    return (f"[CHECK: confirm whether this remote role accepts people working from {place_name(home)} before "
            "answering. If it does, the answer is No; if you must live and work in the employer's "
            "country, the answer is Yes.]")


INDIA = INDIA_PLACES
COUNTRIES = {
    "United States": ["usa", "united states", "u\\.s\\.", "us", "america"],
    "United Kingdom": UK_PLACES,  # before Europe: a UK work right isn't an EU one
    "Europe": [p for p in EUROPE_PLACES if p not in UK_PLACES],
    **GULF_AND_ASIA,
}
# Regions a posting may name that include the person's country ("must be located in APAC").
REGIONS = {"India": {"apac", "asia", "asia pacific", "asia-pacific", "south asia"},
           "Europe": {"emea", "europe", "eu", "eea"}, "United Kingdom": {"emea", "europe", "uk"},
           "UAE": {"emea", "mena", "middle east", "gcc", "gulf"}, "Saudi Arabia": {"emea", "mena", "middle east", "gcc", "gulf"},
           "Qatar": {"emea", "mena", "middle east", "gcc", "gulf"}, "Singapore": {"apac", "asia", "asia pacific", "asia-pacific"},
           "Malaysia": {"apac", "asia", "asia pacific", "asia-pacific"}, "Philippines": {"apac", "asia", "asia pacific", "asia-pacific"},
           "United States": {"north america", "americas", "us", "usa"}, "Canada": {"north america", "americas"}}

# Remote role says people in India may apply / work from India
# Words that make "worldwide" or "in India" about who may apply, not about the company ("used by companies worldwide").
_WHO = r"(candidates?|applicants?|people|talent|anyone|hire|hiring|open to|work(?:ing)? from|based|located|live|living|reside|remote)"
def _home_rx(home: str) -> str:
    """The names a posting uses for the person's country: "india", or "uae|dubai|…"."""
    words = {"India": ["india"], **{k: [w for w in v if len(w) > 2 or k == "United Kingdom"] for k, v in COUNTRIES.items()}}.get(
        home, [re.escape(home.lower())])
    return "|".join(words)


def home_allowed(home: str = "India") -> re.Pattern:
    """The posting says people in the person's country (or anywhere) may do this remote role."""
    h = _home_rx(home)
    return re.compile(
        rf"(remote\s*[\(\-–,:]\s*({h}|worldwide|anywhere|global)|\b({h})[\s-]*(based|remote)|"
        + _WHO + rf"[^.\n]{{0,40}}\b(in|from) (?:the )?({h})\b|"
        + _WHO + r"[^.\n]{0,40}(anywhere|worldwide|world-wide|any country|any location)|"
        r"work from anywhere|anywhere in the world|globally remote|location[:\s]+(anywhere|worldwide)|fully distributed)", re.I)


def home_excluded(home: str = "India") -> re.Pattern:
    h = _home_rx(home)
    return re.compile(rf"\b(not|no|except|excluding|excludes|cannot|can't|unable)\b[^.\n]{{0,40}}\b({h})\b"
                      rf"|\b({h})\b[^.\n]{{0,25}}\b(excluded|not eligible|ineligible)", re.I)


INDIA_ALLOWED, INDIA_EXCLUDED = home_allowed(), home_excluded()
INCLUDES_INDIA = REGIONS["India"]
# Role needs the person to live in / be authorized for a specific country.
# A bare "we don't sponsor visas" is NOT here: it says nothing about where a remote employee may live.
PLACE = r"(?:the )?(u\.s\.?|[a-z]{2,}(?: [a-z]{2,}){0,2})"
LOCAL_AUTH = re.compile(
    r"(?:authori[sz]ed|eligible|permitted|right|authori[sz]ation|eligibility) to work (?:in|within) " + PLACE
    + r"|must (?:reside|live|be located|be based) (?:in|within) " + PLACE
    + r"|(?:citizens?|permanent residents?|green card holders?) only"
    + r"|\b(usa?|u\.s\.(?:a\.)?|uk|eu|canada)[- ]only\b", re.I)


@dataclass
class AuthDecision:
    scope: str                 # home | abroad | intl_remote | unknown
    country: str | None        # employer / job country when known
    sponsorship_required: str  # no | yes | review
    remote_from_home: bool | None  # the remote role can be done from the person's own country
    ask_by_default: bool       # include the visa question in the standard answers
    answer: str                # what to answer if the form asks about sponsorship
    work_auth_answer: str      # what to answer if the form asks "are you authorized to work in <country>?"
    reason: str

    def to_dict(self) -> dict:
        return asdict(self)


def place_name(country: str | None) -> str:
    return {"UAE": "the UAE", "United States": "the United States", "United Kingdom": "the United Kingdom",
            "Philippines": "the Philippines"}.get(country, country or "the employer's country")


ABROAD_ANSWER = abroad_answer()
REVIEW_PLACEHOLDER = review_placeholder()


def authorized(profile: dict) -> list[str]:
    """Where the person may work without a visa, as detect_country names them ("Dubai" → "UAE", "Germany" → "Europe").
    The first is home. India when the profile doesn't say."""
    raw = (profile.get("application_facts") or {}).get("authorized_to_work_in") or []
    out = []
    for name in ([raw] if isinstance(raw, str) else raw):
        c = detect_country(str(name)) or str(name).strip().title()
        if c and c not in out:
            out.append(c)
    return out or ["India"]


def decide_for(job, profile: dict) -> "AuthDecision":
    return decide(job.location or "", job.work_arrangement or "unknown", job.description or "", authorized(profile))


def _has(text: str, words: list[str]) -> bool:
    return any(re.search(rf"\b{w}\b", text) for w in words)


def detect_country(text: str) -> str | None:
    t = (text or "").lower()
    if _has(t, INDIA):
        return "India"
    for country, words in COUNTRIES.items():
        if _has(t, words):
            return country
    if us_state_code(text) or _has(t, [re.escape(p) for p in US_PLACES]):
        return "United States"  # "Austin, TX", "New York"
    return None


def decide(location: str, arrangement: str, description: str = "", allowed: list[str] | None = None) -> AuthDecision:
    allowed = allowed or ["India"]
    home = allowed[0]
    where = place_name(home)
    abroad, review = abroad_answer(home), review_placeholder(home)
    country = detect_country(location)
    if not country:  # a country Elakku has no list for ("Nairobi, Kenya" for someone in Kenya)
        country = next((c for c in allowed if re.search(rf"\b({_home_rx(c)})\b", (location or "").lower())), None)
    desc = description or ""
    remote = arrangement == "remote" or "remote" in (location or "").lower()

    if country in allowed:
        here = place_name(country)
        return AuthDecision("home", country, "no", None, False, f"No. I am authorized to work in {here}.",
                            f"Yes, I am authorized to work in {here}.", f"The job is in {here}, where you are authorized to work.")

    if remote:
        local = LOCAL_AUTH.search(desc)
        local_country = None
        if local:
            phrase = next((g for g in local.groups() if g), "")
            local_country = detect_country(phrase.replace(".", "")) if phrase else None
            if phrase.strip().lower() in REGIONS.get(home, set()):
                local, local_country = None, home  # "must be located in APAC" includes India
        excluded = home_excluded(home).search(f"{location}\n{desc}")
        if excluded:
            return AuthDecision("intl_remote", country, "yes", False, True, abroad,
                                f"No. I would require employment visa sponsorship to work in {place_name(country)}.",
                                f'Remote, but the posting excludes {where} ("{excluded.group(0).strip()}").')
        home_ok = bool(home_allowed(home).search(f"{location}\n{desc}")) or local_country in allowed
        if local and local_country not in allowed:
            needed = local_country or country or "the employer's country"
            return AuthDecision("intl_remote", country or local_country, "yes", False, True, abroad,
                                f"No. I would require employment visa sponsorship to work in {place_name(needed)}.",
                                f'Remote, but the posting requires local work authorization ("{local.group(0).strip()}").')
        if home_ok:
            return AuthDecision("intl_remote", country, "no", True, True,
                                f"No. This role can be done remotely from {where}, where I am authorized to work.",
                                f"I am authorized to work in {where}, and would do this role remotely from {where}.",
                                f"Remote, and the posting allows working from {where}: no foreign visa is needed.")
        return AuthDecision("intl_remote" if country else "unknown", country, "review", None, True, review, review,
                            f"Remote, but the posting doesn't say whether people in {where} can do it. Check manually.")

    if country:
        return AuthDecision("abroad", country, "yes", False, True, abroad,
                            f"No. I would require employment visa sponsorship to work in {place_name(country)}.",
                            f"The job is based in {place_name(country)}; you are authorized to work in "
                            + " and ".join(place_name(c) for c in allowed) + " only.")
    return AuthDecision("unknown", None, "review", None, True, review, review,
                        "The job's country isn't clear. Check manually.")
