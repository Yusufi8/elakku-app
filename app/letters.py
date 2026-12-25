"""Cover letter, application answers and outreach drafts.

Built from master-profile facts and the job's own wording. Anything only the
candidate can know (an international salary, how they know someone) is left as a
visible [ADD: ...] placeholder instead of being made up. Why this company gets a
plain line from the job itself, so a letter is ready to send; yours to edit.
"""
from .base_cvs import DISPLAY
from .eligibility import AuthDecision, authorized, decide_for, place_name
from .extract import extract
from .fields import display, is_odoo, vocabulary
from .profile import current_city, current_location, experience_claim, experience_phrase
from .resume import CVContent, techno_functional, training_word

LINKEDIN_LIMIT = 300


def _join(items):
    items = list(items)
    if not items:
        return ""
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _matching(profile: dict, job) -> list[str]:
    ex = extract(job.description or "", job.title or "", job.location or "", vocab=vocabulary(profile))
    owned = {s.lower() for g in ("technical", "functional") for s in profile["skills"].get(g, [])}
    show = (lambda s: DISPLAY.get(s, s)) if is_odoo(profile) else (lambda s: display(s, profile))
    return [show(s) for s in ex.required_skills + ex.preferred_skills if s in owned and s != "odoo"]


def _a(title: str) -> str:
    return ("an " if title[:1].lower() in "aeiou" else "a ") + title


def _who(profile: dict) -> str:
    """'a Staff Nurse at Apollo Hospitals' or, with no job yet, 'a B.Sc Nursing graduate'."""
    role = profile.get("current_designation") or "professional"
    jobs = profile.get("employment") or []
    if jobs and jobs[0].get("company") and not jobs[0].get("end"):
        return f"{_a(role)} at {jobs[0]['company']}"
    return _a(role)


def _experience(profile: dict) -> str:
    claim = experience_claim(profile)
    return "" if not profile.get("employment") else f" with {claim} of professional experience"


def _why_line(profile: dict, job) -> str:
    """Why this job, only from what the job and the profile say: no claims about the company."""
    skills = _matching(profile, job)[:2]
    work = f", with {_join(skills)}" if skills else ""
    return f"The {job.title} role is close to the work I do every day{work}, and I would like to bring that experience to {job.company}."


def _generic_cover_letter(profile: dict, job, cv: CVContent) -> str:
    skills = _matching(profile, job)[:5]
    jobs = profile.get("employment") or []
    before = f" Before that I worked as {_a(jobs[1]['title'])} at {jobs[1]['company']}." if len(jobs) > 1 else ""
    proof = cv.experience[0]["bullets"][:2] if cv.experience else []
    asks = f"Your posting asks for {_join(skills)}, which I use in my work." if skills else ""
    shown = ("From my current role:\n" + "\n".join("- " + b for b in proof)) if proof else ""
    link = next((profile["contact"].get(k) for k in ("portfolio", "linkedin", "github") if profile["contact"].get(k)), "")
    body = "\n\n".join(x for x in [
        f"Dear Hiring Team at {job.company},",
        f"I am applying for the {job.title} role. I am {_who(profile)}{_experience(profile)}.{before}",
        "\n".join(x for x in [asks, shown] if x),
        _why_line(profile, job),
        "I would welcome the chance to discuss how I can contribute. My CV is attached" + (f", and more of my work is at {link}." if link else "."),
        f"Kind regards,\n{profile['name']}\n{profile['contact'].get('phone', '')} | {profile['contact'].get('email', '')}",
    ] if x)
    return body + "\n"


def cover_letter(profile: dict, job, cv: CVContent) -> str:
    """The same profile-driven letter for every profession: only facts from the profile and skills the job asks for
    that the person has. (The older Odoo letter added fixed claims such as Odoo 16 Enterprise and an internship.)"""
    return _generic_cover_letter(profile, job, cv)


def salary_answer(profile: dict, job, auth: AuthDecision) -> str:
    comp = profile.get("compensation", {})
    from .pay import home_currency
    cur = home_currency(profile)
    home_pay = auth.scope == "home" or (auth.remote_from_home and (job.salary_currency or cur).upper() == cur)
    if home_pay:
        expected = comp.get("expected_india_answer") or "[ADD: your expected salary]"
        return f"I am looking for {expected}, and I am open to discussing it based on the full role and package."
    intl = comp.get("expected_international")
    if isinstance(intl, dict):
        intl = intl.get(auth.country) or intl.get("default")
    if intl:
        return intl
    currency = job.salary_currency or "the local currency"
    return (f"[ADD: your expected salary for this role, in {currency}. Elakku does not convert your home "
            f"expectation into a foreign salary; add an approved range under compensation.expected_international.]")


def relocation_answer(profile: dict, job, auth: AuthDecision) -> str:
    city = current_city(profile) or "my current city"
    location = (job.location or "").lower()
    if auth.scope == "home":
        if job.work_arrangement == "remote":
            return f"No relocation is needed: the role is remote and I am based in {city}."
        if city.lower() in location:
            return f"No relocation is needed: I am based in {city}."
        target = (job.location or "the job location").split(",")[0].strip()
        return f"Yes, I am open to relocating to {target}."
    if auth.sponsorship_required == "no" and auth.remote_from_home:
        return f"No relocation is needed: I would work remotely from {city}, {place_name(authorized(profile)[0])}."
    if auth.sponsorship_required == "review":
        return "[CHECK: whether this role needs you to move before answering.]"
    return f"Yes, I am open to relocating to {place_name(auth.country)} with employment visa sponsorship."


def application_answers(profile: dict, job) -> dict:
    """Returns {"answers": standard questions, "if_asked": answers to use only when the form asks,
    "authorization": the visa decision}."""
    auth = decide_for(job, profile)
    comp = profile.get("compensation", {})
    facts = profile.get("application_facts", {})
    skills = _matching(profile, job)[:4]  # only skills the job asks for that the person has
    notice = facts.get("notice_period")
    why = ((f"The role asks for {_join(skills)}, which I use in my work as {_who(profile)}. " if skills
            else f"It builds on my work as {_who(profile)}. ") + f"[ADD: what attracts you to {job.company}.]")
    answers = {
        "Why are you interested in this role?": why,
        "Tell us about a relevant project.": _project_answer(profile),
        "Expected salary": salary_answer(profile, job, auth),
        "Current salary (CTC)": comp.get("current_ctc_answer") or "[ADD: how you want to answer questions about current CTC]",
        "Notice period": (f"I am an immediate joiner." if notice and notice.lower().startswith("immediate")
                          else notice or "[ADD: your notice period]"),
        "Are you willing to relocate?": relocation_answer(profile, job, auth),
    }
    if auth.ask_by_default:
        answers["Do you need visa sponsorship?"] = auth.answer
    if_asked = {"Do you need visa sponsorship?": auth.answer} if not auth.ask_by_default else {}
    if_asked[f"Are you authorized to work in {place_name(auth.country) if auth.country else 'this country'}?"] = auth.work_auth_answer
    return {"answers": answers, "if_asked": if_asked, "authorization": auth.to_dict()}


def application_email(profile: dict, job, cv: CVContent) -> dict[str, str]:
    """Subject and text for applying by email. The candidate sends it from their own email app."""
    from . import pitch
    return pitch.email(profile, job) if pitch.is_pitch(job) else _generic_email(profile, job, cv)


def _generic_email(profile: dict, job, cv: CVContent) -> dict[str, str]:
    """A short note: the role and the CV. The CV says the rest."""
    c = profile["contact"]
    body = f"""Dear Hiring Team,

I am interested in the {job.title} role at {job.company}. Please find my CV attached.

Kind regards,
{profile['name']}
{" | ".join(x for x in (c.get('phone'), c.get('email'), c.get('linkedin')) if x)}
"""
    return {"subject": f"Application for {job.title} - {profile['name']}", "body": body}


def _display(skill: str) -> str:
    return DISPLAY.get(skill.lower(), skill)


def portal_kit(profile: dict) -> dict:
    """Profile text for Naukri and LinkedIn, built only from the master profile.
    Recruiters search these portals by keywords, so the headline and key skills matter."""
    if not is_odoo(profile):
        own = [s for g in ("technical", "functional") for s in profile["skills"].get(g, [])]
        names = list(dict.fromkeys(display(s.lower(), profile) for s in own))
        years = experience_months_label(profile) if profile.get("employment") else ""
        notice = profile.get("application_facts", {}).get("notice_period", "")
        role = profile.get("current_designation") or ""
        naukri = " | ".join(x for x in [role, f"{years} experience" if years else "", ", ".join(names[:6]), notice] if x)
        linkedin = " | ".join(x for x in [role, ", ".join(names[:4])] if x)
        return {"naukri_headline": naukri[:250], "naukri_key_skills": names[:25], "linkedin_headline": linkedin[:220]}
    tech = [s.lower() for s in profile["skills"].get("technical", [])]
    func = [s.lower() for s in profile["skills"].get("functional", [])]
    years = experience_months_label(profile)
    notice = profile.get("application_facts", {}).get("notice_period", "")
    core = [s for s in ["odoo 16", "python", "odoo orm", "xml", "qweb", "postgresql", "rest api"] if s in tech]
    mods = [s for s in ["purchase", "inventory", "manufacturing", "sales", "invoicing"] if s in func]
    tf = "Techno-Functional" if techno_functional(profile) else ""
    role = profile.get("current_designation") or ""
    naukri = " | ".join(x for x in [role, tf, f"{years} Odoo experience" if profile.get("employment") else "",
                                     ", ".join(_display(s) for s in core),
                                     f"{', '.join(_display(s) for s in mods)} workflows" if mods else "", notice] if x)
    linkedin = " | ".join(x for x in [role, tf, ", ".join(_display(s) for s in core[:4]),
                                       ", ".join(_display(s) for s in mods[:3])] if x)
    skip = {"odoo enterprise", "odoo community", "custom modules", "access rights", "github", "html", "css"}
    key_skills = list(dict.fromkeys(["Odoo"] + [_display(s) for s in tech + func if s not in skip and s != "odoo"]))
    return {"naukri_headline": naukri[:250], "naukri_key_skills": key_skills[:25], "linkedin_headline": linkedin[:220]}


def experience_months_label(profile: dict) -> str:
    """'1+ year' style label for portal headlines: whole years only, never rounded up."""
    claim = experience_claim(profile)
    if claim.startswith("more than "):
        n = claim.split()[2]
        return f"{n}+ year" + ("s" if n != "1" else "")
    return claim


def quick_copy(profile: dict) -> list[tuple[str, str]]:
    """The details application forms ask for, ready to copy."""
    c = profile.get("contact", {})
    comp = profile.get("compensation", {})
    facts = profile.get("application_facts", {})
    current = (profile.get("employment") or [{}])[0]
    edu = (profile.get("education") or [{}])[0]
    countries = facts.get("authorized_to_work_in") or ["India"]
    rows = [
        ("Full name", profile["name"]), ("Email", c.get("email", "")), ("Phone", c.get("phone", "")),
        ("Current location", current_location(profile)), ("LinkedIn", c.get("linkedin", "")),
        ("GitHub", c.get("github", "")), ("Portfolio", c.get("portfolio", "")),
        ("Current company", current.get("company", "")), ("Current job title", current.get("title", "")),
        ("Total experience", experience_phrase(profile) + (f" ({training_word(profile)} included)" if training_word(profile) else "")),
        ("Notice period", facts.get("notice_period", "")),
        ("Current CTC", comp.get("current_ctc_answer", "")),
        ("Expected CTC (India)", comp.get("expected_india_answer", "")),
        ("Highest education", ", ".join(x for x in (edu.get("degree"), edu.get("institution"), edu.get("years")) if x)),
        ("Work authorization", "Authorized to work in " + ", ".join(countries)),
    ]
    return [(k, v) for k, v in rows if v]


def site_answers(profile: dict, job) -> list[tuple[str, str]]:
    """The short answers job sites ask for (notice, salary, experience, location, visa), from the same places as the
    approve page's ready-to-copy list; the salary and visa ones for this job's country. Answers still to be written
    ([ADD: …] or [CHECK: …]) are left out."""
    quick = dict(quick_copy(profile))
    qa = application_answers(profile, job)
    visa = qa["answers"].get("Do you need visa sponsorship?") or qa["if_asked"].get("Do you need visa sponsorship?") \
        or next(iter(qa["if_asked"].values()), "")
    rows = [("Notice period", quick.get("Notice period", "")), ("Expected salary", qa["answers"]["Expected salary"]),
            ("Experience", quick.get("Total experience", "")), ("Current location", quick.get("Current location", "")),
            ("Visa", visa)]
    return [(k, v) for k, v in rows if v and "[ADD:" not in v and "[CHECK:" not in v]


def _project_answer(profile: dict) -> str:
    """The first project in the profile, in the profile's own words."""
    projects = profile.get("projects", [])
    if not projects:
        return "[ADD: a project you are proud of]"
    p = projects[0]
    return f"{p['name']} ({p['where']}): {p['summary']}"


def _generic_outreach(profile: dict, job) -> dict[str, str]:
    skills = _matching(profile, job)[:3]
    city = current_city(profile)
    first = profile["name"].split()[0]
    with_skills = f" ({_join(skills)})" if skills else ""
    where = f" based in {city}" if city else ""
    linkedin = (f"Hi [ADD: name], I saw the {job.title} opening at {job.company}. I'm {_a(profile.get('current_designation') or 'professional')}"
                f"{with_skills}{where} and have applied. Would you be open to a short chat? Thanks, {first}")
    if len(linkedin) > LINKEDIN_LIMIT:
        linkedin = f"Hi [ADD: name], I've applied for the {job.title} role at {job.company}.{where.replace(' based', ' I am based')}. Happy to share more. {first}"
    email = f"""Subject: Application for {job.title}, {profile['name']}

Hello [ADD: recruiter name],

I have applied for the {job.title} position at {job.company} and wanted to introduce myself. I am {_who(profile)}{f", working with {_join(skills)}" if skills else ""}. My tailored CV is attached.

I would be glad to talk whenever suits you.

Best regards,
{profile['name']}
{" | ".join(x for x in (profile['contact'].get('phone'), profile['contact'].get('linkedin')) if x)}
"""
    return {"LinkedIn message (under 300 characters)": linkedin[:LINKEDIN_LIMIT], "Recruiter email": email}


def outreach(profile: dict, job) -> dict[str, str]:
    from . import pitch
    if pitch.is_pitch(job):
        return {"LinkedIn message (under 300 characters)": pitch.linkedin_note(profile, job),
                "Email": "Subject: {subject}\n\n{body}".format(**pitch.email(profile, job))}
    return _generic_outreach(profile, job)


def _signature(profile: dict) -> str:
    return f"{profile['name']}\n{profile['contact'].get('phone', '')} | {profile['contact'].get('email', '')}"


def follow_up_email(profile: dict, job) -> dict[str, str]:
    """A short, polite check-in after applying. Nothing in it that isn't already true."""
    when = f" on {job.applied_date.strftime('%d %B')}" if job.applied_date else ""
    skills = _matching(profile, job)[:2]
    fit = f" My work with {_join(skills)} matches what the role asks for." if skills else ""
    body = f"""Hello [ADD: name, or Hiring Team],

I applied for the {job.title} role at {job.company}{when} and wanted to check on the next steps.{fit} I'm still very interested and happy to share anything else you need.

Thank you for your time.

Regards,
{_signature(profile)}
"""
    return {"subject": f"Following up: {job.title} application, {profile['name']}", "body": body}


def thank_you_email(profile: dict, job) -> dict[str, str]:
    """Sent the same day as an interview. The one personal line is left for you to fill in."""
    body = f"""Hello [ADD: interviewer's name],

Thank you for speaking with me today about the {job.title} role. I enjoyed learning about [ADD: something specific you discussed], and it made me more keen to join {job.company}.

If anything else would help your decision, I'm happy to send it.

Regards,
{_signature(profile)}
"""
    return {"subject": f"Thank you: {job.title} interview", "body": body}
