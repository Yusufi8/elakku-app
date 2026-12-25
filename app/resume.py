"""Build CV content from the master profile, optionally tailored to one job description.

Tailoring only selects, orders and emphasises facts that are already in the
master profile. Bullet text is copied verbatim; a check at the end proves it.
"""
import json
import re
from dataclasses import dataclass, field

from .base_cvs import BASE_CVS, DISPLAY, GROUP_OF
from .extract import NOT_REQUIRED, SKILLS as ODOO_VOCAB, Extracted, _find_skills, extract
from .fields import FIELDS, display, is_odoo, vocabulary
from .profile import (all_skills, current_city, current_location, experience_claim, experience_phrase, experience_years,
                      highlights)

LIMITS = {1: {"current": 5, "past": 3, "projects": 2, "skills_per_group": 8},
          2: {"current": 99, "past": 99, "projects": 99, "skills_per_group": 99}}
MODULES = {"sales", "purchase", "inventory", "manufacturing", "invoicing", "crm", "quality", "bom", "accounting", "hr"}
DEFAULT_TECH = ["python", "odoo orm", "xml", "qweb", "postgresql", "rest api"]
DEFAULT_MODULES = ["sales", "purchase", "inventory", "manufacturing", "invoicing"]


@dataclass
class CVContent:
    name: str
    headline: str
    contact_line: str
    links_line: str
    summary: str
    skills: list[tuple[str, list[str]]]
    experience: list[dict]
    projects: list[dict]
    education: list[dict]
    certifications: list[str]
    languages: list[str]

    def plain_text(self) -> str:
        parts = [self.name, self.headline, self.summary]
        parts += [f"{g}: {', '.join(items)}" for g, items in self.skills]
        for job in self.experience:
            parts += [job["title"], job["company"], *job["bullets"]]
        parts += [f"{p['name']} {p['summary']}" for p in self.projects]
        parts += [f"{e['degree']} {e['institution']}" for e in self.education]
        return "\n".join(parts)


@dataclass
class TailorMeta:
    base: str
    pages: int
    base_reason: str = ""
    jd_keywords: list[str] = field(default_factory=list)
    keywords_in_cv: list[str] = field(default_factory=list)
    keywords_added: list[str] = field(default_factory=list)
    keywords_not_claimed: list[str] = field(default_factory=list)
    omitted: list[dict] = field(default_factory=list)  # {"item", "why"}
    reordered: list[str] = field(default_factory=list)
    concerns: list[str] = field(default_factory=list)


def _month(value: str) -> str:
    y, m = value.split("-")[:2]
    return ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"][int(m) - 1] + " " + y


def _join(items: list[str]) -> str:
    if not items:
        return ""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def techno_functional(profile: dict) -> bool:
    """The profile itself marks techno-functional work (highlights tagged "tf")."""
    return any("tf" in h.get("tags", []) for job in profile.get("employment", []) for h in highlights(job))


def had_internship(profile: dict) -> bool:
    """An internship or traineeship among the jobs (counted in the experience, so the CV says so)."""
    return bool(training_word(profile))


def training_word(profile: dict) -> str:
    """"traineeship" or "internship" when the profile has one, else ""."""
    titles = [(job.get("title") or "").lower() for job in profile.get("employment", [])]
    return "traineeship" if any("trainee" in t for t in titles) else "internship" if any("intern" in t for t in titles) else ""


SENIORITY = re.compile(r"\b(senior|sr|junior|jr|lead|principal|head|chief|staff|associate|trainee|intern)\b\.?", re.I)
NOISE = re.compile(r"\s*(\([^)]*\)|\[[^\]]*\]|\s[-–|]\s.*$)")  # "(M/F)", "[Remote]", " - 1 year exp", " | Chennai"
BUILDS = {"developer", "programmer", "engineer", "technical"}   # roles that lead with your developer title
RUNS = {"support", "administrator", "admin", "functional"}       # roles that lead with your consultant title


def _title_words(text: str) -> set[str]:
    """A job title's role words: "Senior Python Odoo Developer" -> {"developer"}."""
    return {w for w in re.findall(r"[a-z]+", text.lower())
            if w not in ("odoo", "erp", "openerp", "python", "and", "senior", "junior", "sr", "jr")}


def clean_title(job_title: str) -> str:
    """The job's title without seniority and noise: "Sr. Odoo Developer (M/F) - Chennai" -> "Odoo Developer"."""
    t = re.sub(r"\s*/\s*", "/", SENIORITY.sub("", NOISE.sub("", job_title or "")))
    return re.sub(r"\s{2,}", " ", t).strip(" -–|,/")[:60]


ROLE_NOUNS = {"developer", "engineer", "consultant", "administrator", "admin", "analyst", "programmer", "architect",
              "manager", "specialist", "executive", "implementer", "implementor", "tester", "designer", "officer",
              "coordinator", "associate", "expert", "trainer", "accountant", "advisor", "scientist", "technician"}


def post_headline(job_title: str) -> str:
    """The CV headline for one job: the role the post hires for, in its own words, with seniority and noise left out
    (seniority is a claim about you, not the role): "Sr. Odoo Techno-Functional Consultant (Remote)" -> "Odoo
    Techno-Functional Consultant". "" when what's left isn't a role ("Odoo Team Lead" -> "Odoo Team")."""
    t = clean_title(job_title)
    words = re.findall(r"[a-z]+", t.split("/")[0].lower())
    if len(words) < 2 or words[-1] not in ROLE_NOUNS:  # a bare "Developer" says less than your own title
        return ""
    if t.isupper():  # "ODOO TECHNICAL EXPERT" -> "Odoo Technical Expert"; ERP, CRM, HR stay capitals
        t = " ".join(w if len(w) <= 3 and w.isalpha() else w.capitalize() for w in t.split(" "))
        t = re.sub(r"\bOdoo\b", "Odoo", t, flags=re.I)
    return t


def job_headline(job_title: str, profile: dict) -> str:
    """The CV headline for one job: one title, the job's own, when it is a role you've chosen (a target role or your
    own title). "" when it isn't. Seniority is a claim about you, not the role, so "Senior" and the like are left out.

    "Senior ERP Developer (Remote)" -> "ERP Developer"; "Odoo Functional Consultant/Implementor" -> "Odoo Functional
    Consultant"; "Odoo Team Lead" -> "" (main_title decides)."""
    own = (profile.get("current_designation") or "").strip()
    targets = [t for t in (profile.get("preferences") or {}).get("target_roles") or [] if t.strip()] + ([own] if own else [])
    full = clean_title(job_title)
    # "Odoo Functional Consultant/Implementor": the whole title, else the first part that is a role you chose. A bare
    # "Engineer" or "Consultant" counts only with Odoo or ERP in the title ("ERP Consultant", not "Python Engineer").
    chosen = lambda t: _title_words(t) and any(_title_words(t) <= _title_words(x) for x in targets) and (
        len(_title_words(t)) > 1 or re.search(r"\b(odoo|erp|openerp)\b", t, re.I))
    return next((t for t in [full] + full.split("/") if chosen(t)), "")


def main_title(profile: dict, job_title: str = "", base: dict | None = None) -> str:
    """Your own title for this kind of role, one only: your developer title (a target role that is just "Developer",
    such as Odoo Developer) for building roles, else your current title (e.g. Odoo Techno-Functional Consultant).
    Without a job, the base CV's kind decides."""
    own = (profile.get("current_designation") or "").strip()
    targets = [t for t in (profile.get("preferences") or {}).get("target_roles") or [] if t.strip()]
    developer = next((t for t in targets if _title_words(t) == {"developer"}), "")
    words = _title_words(clean_title(job_title)) if job_title else set()
    if words:
        builds = bool(words & BUILDS) and not words & RUNS
    else:
        builds = "developer" in ((base or {}).get("headline") or "").split("|")[0].lower()
    return (developer if builds and developer else own) or developer


def mobility_closing(profile: dict, city: str) -> str:
    """'Based in Chennai, India; open to remote work and to relocation …', only as far as the profile says."""
    loc = profile.get("locations") or {}
    relocate = str(loc.get("willing_to_relocate") or "").strip().lower()
    remote = str(loc.get("remote_preference") or "").strip().lower()
    country = current_location(profile).split(",")[-1].strip() if "," in current_location(profile) else ""
    where = f"Based in {city}" + (f", {country}" if country and country.lower() != city.lower() else "")
    open_to = []
    if "remote" in remote and not remote.startswith("no"):
        open_to.append("remote work")
    if relocate.startswith("yes"):
        open_to.append("relocation with employment visa sponsorship")
    return where + (f"; open to {' and to '.join(open_to)}." if open_to else ".")


def functional_role(job_title: str, description: str) -> bool:
    """A role that is functional only: the title says Functional (not techno-functional, not technical too), the
    posting calls itself a functional role, or it says coding is not required."""
    if re.search(r"\b(technical|developer|engineer|programmer)\b", job_title or "", re.I):  # "Functional and Technical"
        return False
    if re.search(r"(?<!techno[- ])(?<!techno)\bfunctional\b", job_title or "", re.I):
        return True
    if re.search(r"(?<!techno[- ])(?<!techno)\bfunctional (?:role|position|profile|job)\b", description or "", re.I):
        return True
    return any(NOT_REQUIRED.search(s) and re.search(r"\b(python|coding|code|programming|development|developer)\b", s, re.I)
               for s in re.split(r"(?<=[.!?;])\s+|\n", description or ""))


def _relevance(text: str, jd_skills: set[str], tags: list[str], base_tag: str, vocab: dict | None = None,
               functional: bool = False) -> float:
    # Every Odoo line says Odoo and names a few modules: those count little, the skill or activity a line shows counts most.
    hits = (_find_skills(text, vocab) & jd_skills) - {"odoo"}
    score = 3 * len(hits - MODULES) + 1.5 * min(len(hits & MODULES), 2) + (2 if base_tag in tags else 0)
    if functional and tags:  # what you did with users first, code-only work last
        score += (2 + (2 if "dev" not in tags else 0)) if "tf" in tags else -2
    return score


def languages_for(profile: dict, description: str) -> list[str]:
    """Your languages, the ones the posting names first, English after the others it names (it's assumed anyway):
    "spoken Tamil and English" puts Tamil first."""
    from .scoring import LANGUAGES
    mine = list(profile.get("languages") or [])
    first = {}
    for lang in mine:
        for name, words in LANGUAGES.items():
            if re.search(rf"\b({words})\b", lang, re.I) and (m := re.search(rf"\b({words})\b", description or "", re.I)):
                first[lang] = m.start()
    return sorted(mine, key=lambda lang: (lang not in first, lang in first and bool(re.match(r"english", lang, re.I)),
                                          first.get(lang, 0)))


def build_cv(profile: dict, base_key: str, pages: int, job_title: str = "", description: str = "",
             location: str = "") -> tuple[CVContent, TailorMeta]:
    base = BASE_CVS[base_key]
    limits = LIMITS[pages]
    meta = TailorMeta(base=base_key, pages=pages)
    vocab = vocabulary(profile)
    odoo = is_odoo(profile)
    ex: Extracted | None = extract(description, job_title, location, vocab=vocab) if description else None
    jd_skills = set(ex.required_skills + ex.preferred_skills) if ex else set()
    functional = bool(description) and functional_role(job_title, description)
    tech = [s.lower() for s in profile["skills"].get("technical", [])]
    func = [s.lower() for s in profile["skills"].get("functional", [])]
    partial = [s.lower() for s in profile["skills"].get("partial", [])]
    owned = set(tech) | set(func) | set(partial)

    # Summary: assembled only from profile facts; the JD decides which facts lead.
    years = experience_years(profile)
    # Only skills the person has: the job's first, then the usual order, then the rest of the profile.
    top_tech = [s for s in (ex.required_skills + ex.preferred_skills if ex else []) if s in tech and s != "odoo"]
    top_tech += [s for s in DEFAULT_TECH if s not in top_tech and s in tech]
    top_tech += [s for s in tech if s not in top_tech and s != "odoo"]
    top_mods = [s for s in (ex.required_skills + ex.preferred_skills if ex else []) if s in MODULES and s in func]
    top_mods += [s for s in DEFAULT_MODULES if s not in top_mods and s in func]
    top_mods += [s for s in func if s in MODULES and s not in top_mods]
    city = current_city(profile) or "India"
    # Specific, not generic: name what was delivered (the projects' own short descriptions), then the stack.
    delivered = [p["short"] for p in sorted(profile.get("projects", []),
                                            key=lambda p: -_relevance(f"{p['name']} {p['summary']}", jd_skills, p.get("tags", []), base["tag"], vocab))
                 if p.get("short")][:3]
    if not odoo:
        summary = _own_summary(profile, base_key, city) or _general_summary(profile, base, ex, delivered, city)
    else:
        summary = (_own_summary(profile, base_key, city, functional)
                   or _odoo_summary(profile, base_key, delivered, top_tech, top_mods, city))
    # The job's own title first when it's a role you chose (no AI needed), else your title and target roles.
    # The role the post hires for, in its words (owner's choice, 24 Dec); else your title for that kind of role.
    headline = post_headline(job_title) or ((job_headline(job_title, profile) or main_title(profile, job_title, base))
                                            if odoo else "") or base["headline"] or _general_headline(profile)

    # Skills, grouped and ordered by the base CV; JD-matching skills first in each group.
    skills = []
    for group in base["skill_groups"]:
        if group == "Tools":  # tools not already named in another group ("Postman" once)
            shown = {i.lower() for _, group_items in skills for i in group_items}
            items = [t for t in profile["skills"].get("tools", []) if t.lower() not in shown]
        elif not odoo:
            items = _general_group(profile, group, jd_skills)
        else:
            items = [s for s in GROUP_OF[group] if s in owned]
            items.sort(key=lambda s: (s not in jd_skills, GROUP_OF[group].index(s)))
            items = [DISPLAY.get(s, s) for s in items]
        if not items:
            continue
        if pages == 1 and group == "Tools":
            meta.omitted.append({"item": "Tools: " + ", ".join(items), "why": "one-page limit; tools add little for ATS"})
            continue
        if len(items) > limits["skills_per_group"]:
            meta.omitted.append({"item": f"{group}: " + ", ".join(items[limits['skills_per_group']:]),
                                 "why": "one-page limit; not asked for in this job" if ex else "one-page limit"})
            items = items[:limits["skills_per_group"]]
        skills.append((group, items))

    # Experience: jobs stay in date order; bullets inside each job are reordered by relevance.
    experience = []
    for i, job in enumerate(profile["employment"]):
        hs = highlights(job)
        ranked = sorted(range(len(hs)), key=lambda k: (-_relevance(hs[k]["text"], jd_skills, hs[k]["tags"], base["tag"], vocab,
                                                                    functional), k))
        cap = limits["current"] if i == 0 else limits["past"]
        keep = ranked[:cap]
        if keep != sorted(keep):
            meta.reordered.append(f"{job['company']}: bullets reordered so the most relevant come first")
        for k in ranked[cap:]:
            meta.omitted.append({"item": hs[k].get("short") or hs[k]["text"], "why": f"one-page limit; less relevant to this {'job' if ex else 'CV'}"})
        dates = f"{_month(job['start'])} – {_month(job['end']) if job.get('end') else 'Present'}"
        experience.append({"company": job["company"], "title": job["title"], "location": job.get("location", ""),
                           "dates": dates, "bullets": [hs[k].get("short") or hs[k]["text"] for k in keep]})

    projects = sorted(profile.get("projects", []),
                      key=lambda p: -_relevance(f"{p['name']} {p['summary']}", jd_skills, p.get("tags", []), base["tag"], vocab,
                                                functional))
    # A project the experience bullets already describe would only repeat them (personal projects always stay).
    bullets_text = " ".join(b for job in experience for b in job["bullets"]).lower()
    covered = [p for p in projects if re.sub(r"^ti\s+", "", p["name"].lower()).split(" ")[0] in bullets_text
               and "personal" not in p.get("where", "")]
    for p in covered:
        meta.omitted.append({"item": f"Project: {p['name']}", "why": "already described in the experience bullets"})
    projects = [p for p in projects if p not in covered]
    for p in projects[limits["projects"]:]:
        meta.omitted.append({"item": f"Project: {p['name']}", "why": "one-page limit"})
    projects = projects[:limits["projects"]]

    c = profile.get("contact", {})
    strip = lambda u: re.sub(r"^https?://(www\.)?", "", u or "").rstrip("/")
    content = CVContent(
        name=profile["name"], headline=headline,
        contact_line=" | ".join(x for x in (current_location(profile), c.get("phone"), c.get("email")) if x),
        links_line=" | ".join(strip(c[k]) for k in ("linkedin", "github", "portfolio") if c.get(k)),
        summary=summary, skills=skills, experience=experience, projects=projects,
        education=profile.get("education", []),
        certifications=profile.get("certifications", []) if pages == 2 else [],
        languages=languages_for(profile, description),
    )
    if pages == 1 and profile.get("certifications"):
        meta.omitted.append({"item": "Certifications", "why": "one-page limit"})

    if ex:
        text = content.plain_text()
        in_cv = _find_skills(text, vocab)
        meta.jd_keywords = sorted(jd_skills)
        meta.keywords_in_cv = sorted(jd_skills & in_cv)
        meta.keywords_not_claimed = sorted(jd_skills - owned)
        need = ex.experience_min_years
        if need is not None and need > years:
            meta.concerns.append(f"The job asks for {need:g}+ years; you have {experience_phrase(profile)}{f' ({training_word(profile)} included)' if had_internship(profile) else ''}. "
                                 "Dates are shown as they are.")
        if re.search(r"\b(senior|lead|principal|architect|manager)\b", job_title.lower()):
            meta.concerns.append(f"Senior/lead title: the CV keeps your real title, {profile.get('current_designation') or 'as in your profile'}.")
    meta.concerns += [f"Unresolved profile note: {f}" for f in profile.get("review_flags", [])]
    _assert_truthful(content, profile)
    return content, meta


def _own_summary(profile: dict, base_key: str, city: str, functional: bool = False) -> str:
    """The summary the person wrote in their profile, when there is one: their summary for functional roles when the
    job is one and they wrote it (the international CV adds where they can work). Still checked like any other
    text: it may name only skills the profile has."""
    own = ((functional and profile.get("summary_functional")) or profile.get("summary") or "").strip()
    if own and base_key in ("international", "general_international"):
        own += " " + mobility_closing(profile, city)
    return own


def _odoo_summary(profile: dict, base_key: str, delivered: list[str], top_tech: list[str], top_mods: list[str],
                  city: str) -> str:
    """Assembled only from profile facts: title, experience, delivered work, then owned skills and modules."""
    role = profile.get("current_designation") or "Odoo professional"
    out = role + (" (techno-functional)" if techno_functional(profile) and "techno" not in role.lower() else "")
    if profile.get("employment"):
        kind = "Odoo development" if "develop" in role.lower() else "Odoo"
        out += f" with {experience_claim(profile)} of professional {kind} experience"
        out += "."  # who you are and what you do; the training period shows in the work history
    else:
        out += "."
    if delivered:
        out += f" Delivered {'; '.join(delivered[:-1]) + '; and ' + delivered[-1] if len(delivered) > 1 else delivered[0]}."
    stack, mods = _join([DISPLAY.get(s, s) for s in top_tech[:4]]), _join([DISPLAY.get(s, s) for s in top_mods[:4]])
    if stack and mods:
        out += f" Strong in {stack} across {mods} workflows."
    elif stack:
        out += f" Strong in {stack}."
    elif mods:
        out += f" Experienced across {mods} workflows."
    if base_key == "international":
        out += " " + mobility_closing(profile, city)
    return out


def _general_headline(profile: dict) -> str:
    """The person's own title, plus the first target role when it's a different one."""
    role = profile.get("current_designation") or ""
    targets = [t for t in (profile.get("preferences") or {}).get("target_roles") or [] if t.strip()]
    extra = next((t for t in targets if t.lower() != role.lower()), "")
    return " | ".join(x for x in (role, extra) if x)


def _general_group(profile: dict, group: str, jd_skills: set[str]) -> list[str]:
    """Skill groups for any profession, straight from the profile: core skills (basic ones marked), domain knowledge."""
    sk = profile.get("skills") or {}
    if group == "Core skills":
        items = [(s, False) for s in sk.get("technical", [])] + [(s, True) for s in sk.get("partial", [])]
    else:
        items = [(s, False) for s in sk.get("functional", [])]
    items.sort(key=lambda x: (x[0].lower() not in jd_skills, x[1]))  # skills this job asks for first, basic ones last
    return [display(s.lower(), profile) + (" (basic)" if basic else "") for s, basic in items]


def _general_summary(profile: dict, base: dict, ex: Extracted | None, delivered: list[str], city: str) -> str:
    """Assembled only from profile facts; the job decides which skills lead."""
    role = profile.get("current_designation") or "Professional"
    own = [s.lower() for s in profile["skills"].get("technical", []) + profile["skills"].get("functional", [])]
    asked = [s for s in (ex.required_skills + ex.preferred_skills if ex else []) if s in own]
    top = list(dict.fromkeys(asked + own))[:4]
    years = f" with {experience_claim(profile)} of professional experience" if profile.get("employment") else ""
    out = f"{role}{years}."
    if delivered:
        out += f" Delivered {'; '.join(delivered[:-1]) + '; and ' + delivered[-1] if len(delivered) > 1 else delivered[0]}."
    if top:
        out += f" Skilled in {_join([display(s, profile) for s in top])}."
    if base.get("closing"):  # the international base: say only what the profile says about moving
        out += " " + mobility_closing(profile, city)
    return out


_vocab_cache: dict[str, dict] = {}


def every_skill_vocabulary(profile: dict) -> dict[str, list[str]]:
    """Skills of every profession Elakku knows, plus the person's own: used to spot a skill the CV names. The same
    list object for the same profile (so the skill searches on it are remembered); treat it as read-only."""
    key = json.dumps([profile.get("skills"), profile.get("current_designation"), profile.get("preferences"),
                      [j.get("title") for j in profile.get("employment") or []]], sort_keys=True, default=str)
    if key not in _vocab_cache:
        vocab = dict(ODOO_VOCAB)
        for f in FIELDS.values():
            for name, s in f["skills"].items():
                vocab.setdefault(name, s["patterns"])
        for name, pats in vocabulary(profile).items():
            vocab.setdefault(name, pats)
        if len(_vocab_cache) > 16:
            _vocab_cache.clear()
        _vocab_cache[key] = vocab
    return _vocab_cache[key]


_owned_cache: dict[str, set[str]] = {}


def _owned(profile: dict, vocab: dict) -> set[str]:
    """Skills the profile lists or mentions in its own facts. A CV check asks once per line, so it's worked out once
    per version of the profile."""
    key = json.dumps(profile, sort_keys=True, ensure_ascii=False, default=str)
    if key not in _owned_cache:
        facts = [profile.get("current_designation") or ""] + sorted(all_skills(profile))  # "patient documentation" covers "documentation"
        facts += list((profile.get("preferences") or {}).get("target_roles") or [])
        for job in profile.get("employment", []):
            facts += [job.get("title") or ""] + [t for h in highlights(job) for t in (h["text"], h.get("short")) if t]
        for p in profile.get("projects", []):
            facts += [p.get("name") or "", p.get("summary") or "", p.get("short") or ""]
        if len(_owned_cache) > 16:
            _owned_cache.clear()
        _owned_cache[key] = all_skills(profile) | _find_skills("\n".join(facts), vocab)
    return _owned_cache[key]


def unsupported_skills(text: str, profile: dict) -> list[str]:
    """Skills named in `text` that the profile neither lists nor mentions in its own facts."""
    vocab = every_skill_vocabulary(profile)
    return sorted(_find_skills(text, vocab) - _owned(profile, vocab))


def never_claim_hits(text: str, profile: dict) -> list[str]:
    """Topics from the profile's "never claim" rules (the part before "is/was/:") that `text` mentions."""
    low = text.lower()
    hits = []
    for rule in profile.get("exclusions", []):
        topic = re.split(r"\s+(?:is|was|are|were)\s+|:", rule, maxsplit=1)[0].strip().lower()
        if len(topic) >= 3 and re.search(r"(?<!\w)" + re.escape(topic) + r"(?!\w)", low):
            hits.append(topic)
    return hits


def _assert_truthful(content: CVContent, profile: dict) -> None:
    """Every bullet, title, company and date on the CV must come from the profile, and the headline, summary
    and skills may name only skills the profile has."""
    source = {t for job in profile["employment"] for h in highlights(job) for t in (h["text"], h.get("short")) if t}
    titles = {(j["company"], j["title"]) for j in profile["employment"]}
    for job in content.experience:
        if (job["company"], job["title"]) not in titles:
            raise ValueError(f"CV shows a title not in the profile: {job['title']} at {job['company']}")
        for b in job["bullets"]:
            if b not in source:
                raise ValueError(f"CV bullet not found in the profile: {b[:80]}")
    written = "\n".join([content.headline, content.summary] + [", ".join(items) for _, items in content.skills])
    extra = unsupported_skills(written, profile)
    if extra:
        raise ValueError("CV names skills that aren't in the profile: " + ", ".join(extra))
    excluded = " ".join(profile.get("exclusions", [])).lower()
    if "tally" in excluded and "tally" in content.plain_text().lower():
        raise ValueError("CV mentions Tally, which the profile marks as never to be claimed")
    for topic in never_claim_hits(content.plain_text(), profile):
        raise ValueError(f"CV mentions {topic}, which the profile marks as never to be claimed")


def keywords_added(tailored: CVContent, base: CVContent, jd_keywords: list[str], vocab: dict | None = None) -> list[str]:
    """JD keywords that the tailored CV surfaces and the base CV (same format) did not."""
    t, b = _find_skills(tailored.plain_text(), vocab), _find_skills(base.plain_text(), vocab)
    return sorted(k for k in jd_keywords if k in t and k not in b)
