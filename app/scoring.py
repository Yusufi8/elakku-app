"""100-point job scoring against the master profile, with a reason for every point.

Weights (from the Elakku brief):
  technical skills 30, Odoo experience 25, role 15, salary 10,
  location 10, experience eligibility 5, sponsorship/relocation 5.
"""
import re
from dataclasses import asdict, dataclass, field

from . import pay, sponsors
from .extract import Extracted, TECH_SKILLS
from .eligibility import authorized, decide_for, detect_country, place_name
from .fields import FIELDS, SENIOR, field_ids, is_odoo, job_field, related, role_match
from .places import CHENNAI_AREAS, EUROPE_PLACES, INDIA_PLACES, UK_PLACES, US_PLACES, us_state_code
from .profile import current_city, experience_phrase, experience_years

# Bump when the scoring rules change: every saved job is re-scored once, at the next start (app/main.py).
SCORING_VERSION = 11
SKILL_PRIOR = 2  # skills each job counts as also naming, half-matched (see the skill match)
SHORT_DESCRIPTION = 200  # characters; less than this is a title and a line or two, not a job description

@dataclass
class Criterion:
    name: str
    points: float
    max_points: int
    reasons: list[str] = field(default_factory=list)


@dataclass
class ScoreResult:
    total: int
    recommendation: str
    criteria: list[Criterion]
    matching_skills: list[str]
    missing_required: list[str]
    missing_preferred: list[str]
    hard_blockers: list[str]
    concerns: list[str]
    summary: str

    def to_dict(self) -> dict:
        return asdict(self)


LANGUAGE_MARKERS = [
    ("French", r"\b(h/f|f/h|consultant·e|ingénieur|développeur|chef de projet)\b|é"),
    ("German", r"\b(m/w/d|w/m/d|m/f/d|entwickler|berater)\b"),
    ("Spanish", r"\b(consultor/a|analista funcional|desarrollador)\b"),
    ("Italian", r"\b(analista funzionale|sviluppatore|amministrazione)\b"),
    ("Dutch", r"\b(ontwikkelaar|adviseur)\b"),
    ("Japanese", r"[\u3040-\u30ff\u4e00-\u9fff]"),
]


# Spoken languages a posting may ask for, with the words the posting may use for each (English, German, French,
# Dutch, Spanish). Each person's own languages come from their profile.
LANGUAGES = {
    "English": r"english|englisch|anglais|engels|inglés", "German": r"german|deutsch\w*|allemand|duits|alemán",
    "French": r"french|französisch\w*|français|francais|frans|francés", "Dutch": r"dutch|flemish|niederländisch|néerlandais|nederlands",
    "Arabic": r"arabic|arabisch|arabe", "Spanish": r"spanish|spanisch|espagnol|español|spaans", "Italian": r"italian|italienisch|italien",
    "Portuguese": r"portuguese|portugiesisch|portugais|português", "Polish": r"polish|polnisch|polonais", "Swedish": r"swedish|schwedisch",
    "Danish": r"danish|dänisch", "Norwegian": r"norwegian|norwegisch", "Finnish": r"finnish|finnisch", "Turkish": r"turkish|türkisch",
    "Russian": r"russian|russisch|russe", "Japanese": r"japanese|japanisch|japonais", "Chinese": r"chinese|mandarin|cantonese|chinesisch",
    "Korean": r"korean", "Malay": r"malay|bahasa", "Hindi": r"hindi", "Tamil": r"tamil", "Urdu": r"urdu",
}
MUST = re.compile(r"\b(fluent|fluency|native|mother tongue|proficien\w*|business[- ]level|professional[- ]level|excellent|"
                  r"very good|strong|good command|good knowledge|must|required|requirement|mandatory|essential|speaking|"
                  r"speaker|spoken and written|written and spoken|c1|c2|b2|fließend|verhandlungssicher|sehr gute|gute|"
                  r"kenntnisse|maîtrise|courant|exigé|obligatoire|vereist|vloeiend)\b", re.I)
PLUS = re.compile(r"\b(plus|advantage|advantageous|nice to have|preferred|desirable|bonus|asset|optional|beneficial|"
                  r"von vorteil|wünschenswert|un plus|un atout|atout|souhaité|pré)\b", re.I)


def language_needs(job, profile: dict) -> tuple[list[str], list[str]]:
    """(languages the posting requires that the profile doesn't list, ones it only welcomes). Read sentence by
    sentence from the title, the posting and its original text when it was translated."""
    spoken = " ".join(profile.get("languages") or []).lower()
    have = {name for name, words in LANGUAGES.items() if re.search(rf"\b({words})\b", spoken)} | {"English"}
    text = "\n".join([job.title or "", job.description or "", getattr(job, "description_original", "") or ""])
    need, nice = [], []
    for sentence in re.split(r"(?<=[.!?;•\n])\s+|\n|\s[-–]\s", text):
        for name, words in LANGUAGES.items():
            if name in have or name in need or not re.search(rf"\b({words})\b", sentence, re.I):
                continue
            if re.search(rf"\(({words})[- ]speaking\)", sentence, re.I):  # "Odoo Consultant (German Speaking)"
                need.append(name)
            elif PLUS.search(sentence):  # "German is a plus", "Arabic speaker preferred"
                nice += [] if name in nice else [name]
            elif re.search(rf"\b({words})[- ]speak(ing|er)\b", sentence, re.I) or MUST.search(sentence):
                need.append(name)
    return need, [n for n in nice if n not in need]


def posting_language(title: str, description: str) -> str:
    """A non-English posting usually needs that language. Read from the title (and the start of the description)."""
    text = f"{title}\n{description[:400]}".lower()
    return next((name for name, pattern in LANGUAGE_MARKERS if re.search(pattern, text)), "")


def classify_region(location: str, arrangement: str) -> str:
    loc = (location or "").lower()
    has = lambda places: any(re.search(rf"\b{re.escape(p)}\b", loc) for p in places)
    if has(CHENNAI_AREAS):
        return "chennai"
    if has(INDIA_PLACES):
        return "remote_india" if arrangement == "remote" else "india_other"
    if has(["dubai", "uae", "united arab emirates", "abu dhabi", "sharjah"]):
        return "uae"
    if has(["singapore"]):
        return "singapore"
    if has(UK_PLACES):
        return "uk"
    if has(EUROPE_PLACES):
        return "europe"
    if has(US_PLACES + ["us", "canada"]) or us_state_code(location):
        return "us"
    country = detect_country(loc)
    if country:
        return "abroad_other"
    if arrangement == "remote" or "remote" in loc:
        return "remote_unknown"
    return "unknown"


# Words in a person's preferred locations that mean a whole region ("Europe", "USA"), matched by region, not by text.
REGION_WORDS = {"uae": ["uae", "dubai", "abu dhabi", "united arab emirates", "gulf"], "singapore": ["singapore"],
                "uk": ["uk", "united kingdom", "england", "britain", "london"], "europe": ["europe", "eu"],
                "us": ["usa", "us", "united states", "america"]}
REGION_NAMES = {"uae": "The UAE", "singapore": "Singapore", "uk": "The UK", "europe": "Europe", "us": "The US"}


def preferred_regions(profile: dict) -> set[str]:
    """Regions the person said they'd move to, from their preferred locations and location priority."""
    places = {p.lower() for p in preferred_places(profile)}
    return {region for region, words in REGION_WORDS.items() if places & set(words)}


def preferred_places(profile: dict) -> list[str]:
    """Cities and countries the person listed as preferred ("Remote …" entries are handled by the remote rules)."""
    raw = list((profile.get("locations") or {}).get("preferred") or []) + list((profile.get("preferences") or {}).get("location_priority") or [])
    out = []
    for entry in raw:
        for part in re.split(r"[/,]", re.sub(r"\(.*?\)", "", entry)):
            part = part.strip()
            if part and "remote" not in part.lower() and len(part) > 2 and part.lower() not in {x.lower() for x in out}:
                out.append(part)
    return out


def score_job(job, ex: Extracted, profile: dict) -> ScoreResult:
    """`job` needs: title, location, work_arrangement, description, salary_* fields,
    experience_min_years, sponsorship, relocation (stored values win over `ex`)."""
    tech = {s.lower() for s in profile["skills"].get("technical", [])}
    func = {s.lower() for s in profile["skills"].get("functional", [])}
    partial = {s.lower() for s in profile["skills"].get("partial", [])}
    tools = {s.lower() for s in profile["skills"].get("tools", [])}
    have = tech | func | tools  # a tool you use (Jira, Postman) counts when a job asks for it
    cand_years = experience_years(profile)
    title = (job.title or "").lower()
    desc = (job.description or "").lower()
    blockers, concerns = [], []
    odoo = is_odoo(profile)

    # 1. Technical skill match (30)
    required = list(ex.required_skills)
    preferred = list(ex.preferred_skills)
    weight = lambda s: 1.0 if s in have else (0.5 if s in partial else 0.0)
    total_w = len(required) + 0.5 * len(preferred)
    got_w = sum(weight(s) for s in required) + 0.5 * sum(weight(s) for s in preferred)
    matching = sorted(s for s in required + preferred if s in have or s in partial)
    missing_req = sorted(s for s in required if s not in have and s not in partial)
    missing_pref = sorted(s for s in preferred if s not in have and s not in partial)
    c_tech = Criterion("Technical skill match" if odoo else "Skill match", 0, 30)
    # Few skills named say little: every job counts as also naming SKILL_PRIOR skills you half-match, so 1 of 1
    # isn't a perfect match (20/30) while 9 of 9 still is close to one (27/30). No skills at all: the middle, 15/30.
    c_tech.points = round(30 * (got_w + SKILL_PRIOR / 2) / (total_w + SKILL_PRIOR), 1)
    if total_w == 0:
        c_tech.reasons.append("No recognisable skills in the description; scored neutral (15/30).")
    else:
        c_tech.reasons.append(f"You match {got_w:g} of {total_w:g} weighted skills (preferred skills count half)"
                              + ("; few are named, so this stays near the middle." if total_w < 4 else "."))
        if missing_req:
            c_tech.reasons.append("Missing required: " + ", ".join(missing_req) + ".")
        if missing_pref:
            c_tech.reasons.append("Missing preferred (optional): " + ", ".join(missing_pref) + ".")
        partial_hits = sorted(s for s in required + preferred if s in partial)
        if partial_hits:
            c_tech.reasons.append("Basic exposure only (half credit): " + ", ".join(partial_hits) + ".")

    # A title with a line or two (alert emails, a partner page that didn't load) can't show a skill match:
    # neutral until the full posting is added, so it never outranks a job that was actually read.
    if len((job.description or "").strip()) < SHORT_DESCRIPTION and c_tech.points > 15:
        c_tech.points = 15
        c_tech.reasons[:] = ["Only a short description: skills scored neutral (15/30) until the full posting is added."]
        concerns.append("Provisional score: paste the full job description for an accurate match.")

    # 2. Field (25) and 3. Role (15): Odoo profiles keep the original detailed rules; every other field uses
    # general rules from the person's own fields and target roles.
    if odoo:
        c_odoo, c_role = _odoo_fit(ex, profile, required, preferred, have, title, desc, cand_years)
    else:
        c_odoo, c_role = _field_fit(job, profile, cand_years)
        if c_odoo.points == 0 and total_w == 0:  # another profession: no neutral credit for skills it doesn't name
            c_tech.points = 0
            c_tech.reasons[:] = ["None of the skills of your field are named in this posting."]

    # 4. Salary (10), against the pay the person wants in their own currency (app/pay.py)
    c_sal = Criterion("Salary compatibility", 0, 10)
    region = classify_region(job.location, job.work_arrangement)
    if not odoo and region == "chennai":
        region = "india_other"  # Chennai is special only for the profile it was written for; others use their own cities
    auth = decide_for(job, profile)
    country_home = authorized(profile)[0]
    want_cur, want_min, want_target = pay.wanted(profile)
    at_home = region in ("chennai", "remote_india", "india_other") if country_home == "India" else auth.scope == "home"
    cur = (job.salary_currency or (pay.home_currency(profile) if at_home else "")).upper()
    smax = job.salary_max_annual
    if smax:
        top = pay.convert(smax, cur, want_cur)
        if top is not None:
            approx = "" if cur == want_cur else f" (≈ {pay.show(top, want_cur)}, approximate conversion)"
            if top >= want_target:
                c_sal.points = 10
                c_sal.reasons.append(f"Advertised top {cur} {smax:,.0f}/yr{approx} meets your target.")
            elif top >= want_min:
                c_sal.points = 7
                c_sal.reasons.append(f"Advertised top {cur} {smax:,.0f}/yr{approx} is above your minimum but under target.")
            else:
                c_sal.points = 2
                c_sal.reasons.append(f"Advertised top {cur} {smax:,.0f}/yr{approx} is below your {pay.show(want_min, want_cur)} minimum.")
                concerns.append("Pay is below your minimum.")
        else:
            c_sal.points = 5
            c_sal.reasons.append(f"Salary stated in {cur or 'an unknown currency'}; could not compare.")
    else:
        c_sal.points = 5
        c_sal.reasons.append("Salary not stated; scored neutral (5/10). Ask early.")

    # 5. Location (10) and 7. Sponsorship (5)
    loc_points = {"chennai": 10, "remote_india": 10, "home_remote": 10, "uae": 7, "singapore": 6, "uk": 5, "europe": 5, "abroad_other": 3,
                  "remote_unknown": 5, "unknown": 5}
    c_loc = Criterion("Location / work arrangement", 0, 10)
    home = current_city(profile)
    there = "India" if country_home == "India" else place_name(country_home)
    if country_home != "India":  # the regions below speak of India; for someone elsewhere, their own country takes its place
        if auth.scope == "home":
            region = "home_remote" if job.work_arrangement == "remote" else "home_other"
        elif region in ("chennai", "remote_india", "india_other"):
            region = "abroad_other"
    regions = preferred_regions(profile)
    region_words = {w for words in REGION_WORDS.values() for w in words}
    # Preferred cities ("Chennai", "Madurai"); whole regions ("Europe", "USA") are scored by region below.
    liked = [c for c in preferred_places(profile) if c.lower() not in region_words]
    liked_hit = next((c for c in liked if re.search(rf"\b{re.escape(c.lower())}\b", (job.location or "").lower())), None)
    if home and (home.lower() in (job.location or "").lower() or (region == "chennai" and home.lower() == "chennai")):
        c_loc.points = 10
        c_loc.reasons.append(f"{home}: your current city, no relocation needed.")
    elif liked_hit and region not in REGION_WORDS:
        c_loc.points = 10
        c_loc.reasons.append(f"{liked_hit}: one of your preferred locations.")
    elif region in ("india_other", "home_other"):
        if job.work_arrangement == "remote":
            c_loc.points = 10
            c_loc.reasons.append(f"Elsewhere in {there}, remote.")
        elif liked:  # the person listed the places they want; this city isn't one of them
            c_loc.points = 4
            c_loc.reasons.append(f"Elsewhere in {there} and not one of your preferred places: needs relocation from {home or 'your city'}.")
        else:
            c_loc.points = 6
            c_loc.reasons.append(f"Elsewhere in {there}: needs relocation from {home or 'your city'}.")
    elif auth.scope == "intl_remote" and auth.remote_from_home:
        c_loc.points = 8
        c_loc.reasons.append(f"International remote role that can be done from {there}.")
    elif region in regions and job.work_arrangement != "remote":
        c_loc.points = 8
        c_loc.reasons.append(f"{REGION_NAMES[region]}: one of the places you'd move to (with a work visa).")
    elif region == "us":
        c_loc.points = 4 if job.work_arrangement == "remote" else 2
        c_loc.reasons.append(f"US role: only workable if people living in {there} are explicitly eligible.")
    else:
        c_loc.points = loc_points[region]
        c_loc.reasons.append({
            "chennai": "Chennai: your first choice.", "remote_india": "Remote within India: top priority.",
            "home_remote": f"Remote within {there}: no move needed.",
            "uae": "Dubai/UAE: on your list; needs an employment visa.", "singapore": "Singapore: on your list; needs an employment pass.",
            "europe": "Europe: on your list; needs a work permit.", "uk": "The UK: needs a work visa.", "remote_unknown": "Remote, but the posting doesn't say which countries can apply.",
            "abroad_other": f"{detect_country(job.location or '')}: not one of your preferred locations; needs a work visa.",
            "unknown": "Location unclear.",
        }[region])

    # How the person wants to work (the first-run questions): "Remote only" or "Remote or hybrid" said plainly. A
    # sentence of their own ("Prefers on-site, also open to remote") leaves the location score as it is.
    mode = str((profile.get("locations") or {}).get("remote_preference") or "").strip().lower()
    arrangement = job.work_arrangement or "unknown"
    if mode == "remote only" and arrangement in ("onsite", "hybrid"):
        c_loc.points = min(c_loc.points, 2)
        c_loc.reasons.append(f"{arrangement.title()}: you asked for remote jobs only.")
        concerns.append("Not remote, and you asked for remote jobs only.")
    elif mode == "remote or hybrid" and arrangement == "onsite":
        c_loc.points = min(c_loc.points, 4)
        c_loc.reasons.append("Fully on-site: you asked for remote or hybrid.")
        concerns.append("Fully on-site, and you asked for remote or hybrid.")

    # Sponsorship follows the work-authorization decision (eligibility.py), so scoring and
    # application answers can never disagree about whether a visa is needed.
    c_spon = Criterion("Sponsorship / relocation", 0, 5)
    employer = sponsors.evidence(job, auth)  # the UK and Dutch registers, the Gulf's employer-sponsored visas
    if auth.scope == "home":
        c_spon.points = 5
        c_spon.reasons.append(f"{place_name(auth.country)}: no visa needed.")
    elif auth.sponsorship_required == "no":
        c_spon.points = 5
        c_spon.reasons.append(f"Remote work from {there} is allowed: no foreign visa needed.")
    elif auth.sponsorship_required == "review" and job.sponsorship == "offered" and job.work_arrangement != "remote":
        c_spon.points = 5
        c_spon.reasons.append("Visa sponsorship offered (the job's country wasn't clear: check where it is).")
    elif auth.sponsorship_required == "review":
        c_spon.points = 2
        c_spon.reasons.append(auth.reason)
        concerns.append(f"Check whether people working from {there} can take this role.")
        if job.sponsorship == "not_offered":
            concerns.append("The posting also says it won't sponsor visas.")
    elif job.sponsorship == "not_offered":
        c_spon.reasons.append("Needs a visa or local work rights, and the posting says it won't sponsor.")
        blockers.append("The posting won't sponsor a visa or needs existing work rights, which you don't have.")
    elif employer and employer["kind"] in ("listed", "gulf"):
        c_spon.points = 5
        c_spon.reasons.append(employer["reason"])
    elif job.sponsorship == "offered":
        c_spon.points = 5
        c_spon.reasons.append("Visa sponsorship offered.")
    elif job.relocation == "offered":
        c_spon.points = 4
        c_spon.reasons.append("Relocation support offered; sponsorship not stated.")
    elif auth.scope == "intl_remote":
        c_spon.points = 1
        c_spon.reasons.append(auth.reason)
        concerns.append("Remote, but it needs local work authorization: you'd need visa sponsorship.")
    else:
        c_spon.points = 2
        c_spon.reasons.append("Visa sponsorship needed and not stated: confirm before applying.")
        concerns.append(f"Job is in {auth.country or 'another country'}: you'd need visa sponsorship, and the posting doesn't mention it.")
    if employer and employer["kind"] in ("not_listed", "unsure", "gulf_own_visa") and job.sponsorship != "not_offered":
        c_spon.reasons.append(employer["reason"])
        if employer["concern"]:
            concerns.append(employer["concern"])
        if employer["kind"] == "gulf_own_visa":
            c_spon.points = min(c_spon.points, 1)
    blue = sponsors.blue_card(job, auth)
    if blue:
        c_spon.reasons.append(blue)

    # 6. Experience eligibility (5)
    c_exp = Criterion("Experience eligibility", 0, 5)
    need = job.experience_min_years
    if need is None:
        c_exp.points = 3
        c_exp.reasons.append("Experience requirement not stated.")
    else:
        gap = need - cand_years
        c_exp.points = 5 if gap <= 0 else 3 if gap <= 1 else 1 if gap <= 2 else 0
        c_exp.reasons.append(f"Asks for {need:g}+ years; you have {experience_phrase(profile)} (internship included).")
        if gap > 2:
            concerns.append(f"Asks for {need:g}+ years, well above your {cand_years}.")
        elif gap > 0:
            concerns.append(f"Asks for {need:g}+ years; you're {gap:.1f} short. Lead with delivered work.")

    need, nice = language_needs(job, profile)
    for name in need:
        blockers.append(f"Needs {name}, which isn't among the languages in your profile.")
    for name in nice:
        concerns.append(f"{name} is welcome but not required.")
    lang = posting_language(job.title or "", getattr(job, "description_original", "") or job.description or "")
    if lang and lang not in need + nice:
        concerns.append(f"The posting looks {lang}: check whether {lang} is required.")

    criteria = [c_tech, c_odoo, c_role, c_sal, c_loc, c_exp, c_spon]
    total = int(round(sum(c.points for c in criteria)))
    # A move to a place the person didn't choose is never a "Strong apply", however good the rest is.
    unwanted_move = c_loc.points <= 4 and job.work_arrangement != "remote"
    if unwanted_move:
        concerns.append("Needs a move to a place that isn't on your list.")
    # Nor is a job whose place to work from isn't clear yet: worth applying, but "Strong" waits until that's checked.
    unclear_where = auth.sponsorship_required == "review" and c_spon.points <= 2
    if blockers:
        rec = "Skip (blocked)"
    elif total >= 75 and not unwanted_move and not unclear_where:
        rec = "Strong apply"
    elif total >= 60:
        rec = "Apply"
    elif total >= 45:
        rec = "Consider"
    else:
        rec = "Skip"

    best = sorted(criteria, key=lambda c: c.points / c.max_points, reverse=True)
    strengths = [c.name.lower() for c in best[:2] if c.points / c.max_points >= 0.7]
    weaknesses = [c.name.lower() for c in best[::-1][:2] if c.points / c.max_points < 0.5]
    summary = f"{rec}: {total}/100."
    if strengths:
        summary += " Strongest on " + " and ".join(strengths) + "."
    if weaknesses:
        summary += " Weakest on " + " and ".join(weaknesses) + "."
    if blockers:
        summary += " Blocked: " + blockers[0]
    return ScoreResult(total, rec, criteria, matching, missing_req, missing_pref, blockers, concerns, summary)


def _odoo_fit(ex: Extracted, profile: dict, required: list, preferred: list, have: set, title: str, desc: str,
              cand_years: float) -> tuple[Criterion, Criterion]:
    """The original Odoo / ERP rules: Odoo versions, modules, techno-functional and ERP roles."""
    # 2. Odoo experience (25)
    c_odoo = Criterion("Odoo experience match", 0, 25)
    if ex.mentions_odoo:
        pts = 17
        c_odoo.reasons.append("The role is Odoo work; you build on Odoo 16 Enterprise and Community daily.")
        if ex.odoo_versions:
            if "16" in ex.odoo_versions:
                pts += 4
                c_odoo.reasons.append(f"Versions named: {', '.join(ex.odoo_versions)}; 16 is yours.")
            else:
                pts += 2
                c_odoo.reasons.append(f"Versions named: {', '.join(ex.odoo_versions)}; you have 16, so expect questions on newer changes.")
        else:
            pts += 3
            c_odoo.reasons.append("No specific Odoo version required.")
        modules = {s for s in required + preferred if s in {"sales", "purchase", "inventory", "manufacturing", "invoicing",
                                                            "accounting", "crm", "hr", "pos", "ecommerce", "quality", "bom", "project"}}
        overlap = sorted(modules & have)
        if len(overlap) >= 2:
            pts += 4
        elif len(overlap) == 1:
            pts += 2
        if modules:
            c_odoo.reasons.append(f"Modules in the JD you've worked in: {', '.join(overlap) or 'none'}"
                                  + (f"; not yet: {', '.join(sorted(modules - have))}." if modules - have else "."))
        c_odoo.points = min(25, pts)
    elif ex.other_erp:
        c_odoo.points = 5
        c_odoo.reasons.append(f"ERP role on another platform ({', '.join(ex.other_erp)}); your Odoo work transfers only partly.")
    elif "erp" in desc or "erp" in title:
        c_odoo.points = 8
        c_odoo.reasons.append("ERP role with no platform named; your ERP workflow experience is relevant.")
    else:
        c_odoo.reasons.append("No Odoo or ERP work in this role.")

    # 3. Role compatibility (15)
    c_role = Criterion("Role compatibility", 0, 15)
    is_senior = re.search(r"\b(senior|sr\.?|lead|principal|architect|manager|head|director)\b", title) and "junior" not in title
    tech_signals = any(s in required for s in ("python", "xml", "qweb", "odoo orm", "javascript"))
    if is_senior:
        c_role.points = 4
        c_role.reasons.append("Senior/lead title: above your current level (about %.1f years)." % cand_years)
    elif re.search(r"techno[- ]?functional", title) and (ex.mentions_odoo or not ex.other_erp):
        c_role.points = 15
        c_role.reasons.append("Techno-functional role: an exact target.")
    elif re.search(r"techno[- ]?functional", title):
        c_role.points = 5
        c_role.reasons.append(f"Techno-functional, but on {', '.join(ex.other_erp)}, not Odoo.")
    elif ex.mentions_odoo and re.search(r"develop|technical|engineer|programmer|python", title):
        c_role.points = 15
        c_role.reasons.append("Odoo developer/technical role: an exact target.")
    elif re.search(r"\bai\b", title) and "erp" in f"{title} {desc}":
        c_role.points = 12
        c_role.reasons.append("AI + ERP role: a target, though AI work is not on your profile yet.")
    elif ex.mentions_odoo and re.search(r"functional|consultant|analyst|implement", title):
        c_role.points = 13 if tech_signals else 10
        c_role.reasons.append("Odoo consultant role, a target for your techno-functional profile" + (", with technical scope." if tech_signals else
                              "; mostly functional, so your development side is used less."))
    elif re.search(r"erp", title) and re.search(r"develop|technical|engineer", title):
        c_role.points = 11
        c_role.reasons.append("ERP developer role (not Odoo-specific).")
    elif re.search(r"erp|implementation|application specialist|support", title):
        c_role.points = 10
        c_role.reasons.append("ERP implementation/support role: an acceptable target.")
    elif "python" in title or "backend" in title:
        c_role.points = 6 if ex.mentions_odoo else 4
        c_role.reasons.append("General Python/backend role; not one of your Odoo/ERP targets.")
    else:
        c_role.reasons.append("Title does not match any of your target roles.")
    return c_odoo, c_role


def _field_fit(job, profile: dict, cand_years: float) -> tuple[Criterion, Criterion]:
    """General rules for any profession: is the job in the person's field, and is the title one they're aiming for?"""
    mine = field_ids(profile)
    fid, _ = job_field(job.title or "", job.description or "")
    c_field = Criterion("Field match", 0, 25)
    if fid and fid in mine:
        c_field.points = 25 if job_field(job.title or "", "")[0] in mine else 19
        c_field.reasons.append(f"{FIELDS[fid]['label']}: your field." + ("" if c_field.points == 25 else " (read from the description; the title is less clear)"))
    elif fid and any(related(fid, m) for m in mine):
        c_field.points = 10
        c_field.reasons.append(f"{FIELDS[fid]['label']}: close to your field, so part of your experience carries over.")
    elif fid:
        c_field.reasons.append(f"{FIELDS[fid]['label']}: a different field from yours"
                               + (f" ({', '.join(FIELDS[m]['label'] for m in mine)})." if mine else ". Choose your field in your profile."))
    else:
        c_field.points = 12
        c_field.reasons.append("Couldn't tell the field from the posting; scored neutral.")

    c_role = Criterion("Role compatibility", 0, 15)
    title = (job.title or "").lower()
    if re.search(SENIOR, title) and cand_years < 5 and "junior" not in title:
        c_role.points = 4
        c_role.reasons.append(f"Senior/lead title: above your current level (about {cand_years:.1f} years).")
    else:
        c_role.points, why = role_match(job.title or "", profile)
        c_role.reasons.append(why)
    return c_field, c_role
