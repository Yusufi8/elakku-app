"""The profile editor form: turns the submitted fields back into the master profile.

Only fields present in the form are changed, so anything the form doesn't show (or a field added by hand
to the JSON) is kept. Checkboxes are absent when unticked, so each one is read only when a text field of
the same block was submitted.
"""
import copy
import re

# Tags on experience lines and projects: which base CV each one leads on.
TAGS = [("dev", "Developer"), ("tf", "Techno-functional"), ("intl", "International")]
SKILL_GROUPS = [("technical", "Technical skills"), ("functional", "Functional / ERP modules"),
                ("partial", "Basic knowledge (counts half)"), ("tools", "Tools")]


def lines(text: str) -> list[str]:
    return [x.strip() for x in (text or "").splitlines() if x.strip()]


def items(text: str) -> list[str]:
    """Comma- or line-separated list."""
    return [x.strip() for x in re.split(r"[,\n]", text or "") if x.strip()]


def money(text: str) -> int | None:
    """'500000', '5,00,000', '5 LPA' or '5' (lakhs) -> rupees per year; blank -> None."""
    t = (text or "").strip().lower().replace(",", "").replace("₹", "")
    if not t:
        return None
    m = re.search(r"\d+(\.\d+)?", t)
    if not m:
        raise ValueError(f"'{text}' is not an amount")
    n = float(m.group())
    if "lpa" in t or "lakh" in t or "l" == t[-1:] or n < 1000:
        n *= 100000
    return int(round(n))


def is_new_profile(profile: dict) -> bool:
    """True for the starter template a new install gets."""
    return profile.get("name", "").strip() in ("", "Your Name")


def _set(target: dict, key: str, form, name: str, convert=lambda v: v.strip()):
    """Copy a submitted field; a blank one doesn't add a key the profile didn't have."""
    if name in form and (key in target or form[name].strip()):
        target[key] = convert(form[name])


def _tags(form, prefix: str) -> list[str]:
    return [k for k, _ in TAGS if f"{prefix}.tag.{k}" in form]


def apply_profile_form(profile: dict, form) -> dict:
    p = copy.deepcopy(profile)
    _set(p, "name", form, "name")
    _set(p, "current_designation", form, "current_designation")
    _set(p, "summary", form, "summary")
    _set(p, "summary_functional", form, "summary_functional")

    contact = p.setdefault("contact", {})
    for k in ("email", "phone", "location", "linkedin", "github", "portfolio"):
        _set(contact, k, form, f"contact.{k}")

    loc = p.setdefault("locations", {})
    _set(loc, "current_working", form, "locations.current_working")
    _set(loc, "preferred", form, "locations.preferred", lines)
    _set(loc, "willing_to_relocate", form, "locations.willing_to_relocate")
    _set(loc, "remote_preference", form, "locations.remote_preference")

    # Experience
    jobs = []
    for i, job in enumerate(p.get("employment", [])):
        pre = f"emp.{i}"
        if f"{pre}.company" not in form:
            jobs.append(job)
            continue
        if f"{pre}.delete" in form:
            continue
        for k in ("company", "title", "location", "start", "start_exact"):
            _set(job, k, form, f"{pre}.{k}")
        if not job.get("start_exact"):
            job.pop("start_exact", None)
        job["end"] = None if f"{pre}.current" in form else (form.get(f"{pre}.end", "").strip() or None)
        hs = []
        for j, h in enumerate(job.get("highlights", [])):
            hp = f"{pre}.h.{j}"
            h = dict(h) if isinstance(h, dict) else {"text": h, "tags": []}
            if f"{hp}.text" in form:
                if f"{hp}.delete" in form or not form[f"{hp}.text"].strip():
                    continue
                h["text"] = form[f"{hp}.text"].strip()
                short = form.get(f"{hp}.short", "").strip()
                if short:
                    h["short"] = short
                else:
                    h.pop("short", None)
                h["tags"] = _tags(form, hp)
            hs.append(h)
        hs += [{"text": t, "tags": []} for t in lines(form.get(f"{pre}.new", ""))]
        job["highlights"] = hs
        jobs.append(job)
    if form.get("new_emp.company", "").strip():
        jobs.insert(0, {"company": form["new_emp.company"].strip(), "title": form.get("new_emp.title", "").strip(),
                        "location": form.get("new_emp.location", "").strip(), "start": form.get("new_emp.start", "").strip(),
                        "end": form.get("new_emp.end", "").strip() or None,
                        "highlights": [{"text": t, "tags": []} for t in lines(form.get("new_emp.highlights", ""))]})
    p["employment"] = jobs

    # Projects
    projects = []
    for i, pr in enumerate(p.get("projects", [])):
        pre = f"proj.{i}"
        if f"{pre}.name" not in form:
            projects.append(pr)
            continue
        if f"{pre}.delete" in form or not form[f"{pre}.name"].strip():
            continue
        for k in ("name", "where", "summary"):
            _set(pr, k, form, f"{pre}.{k}")
        short = form.get(f"{pre}.short", "").strip()
        if short:
            pr["short"] = short
        else:
            pr.pop("short", None)
        pr["tags"] = _tags(form, pre)
        projects.append(pr)
    if form.get("new_proj.name", "").strip():
        projects.append({"name": form["new_proj.name"].strip(), "where": form.get("new_proj.where", "").strip(),
                         "summary": form.get("new_proj.summary", "").strip(), "tags": []})
    p["projects"] = projects

    # Education
    edu = []
    for i, e in enumerate(p.get("education", [])):
        pre = f"edu.{i}"
        if f"{pre}.degree" not in form:
            edu.append(e)
            continue
        if f"{pre}.delete" in form or not form[f"{pre}.degree"].strip():
            continue
        for k in ("degree", "institution", "years"):
            _set(e, k, form, f"{pre}.{k}")
        edu.append(e)
    if form.get("new_edu.degree", "").strip():
        edu.append({k: form.get(f"new_edu.{k}", "").strip() for k in ("degree", "institution", "years")})
    p["education"] = edu

    skills = p.setdefault("skills", {})
    for k, _ in SKILL_GROUPS:
        _set(skills, k, form, f"skills.{k}", items)
    for k in ("certifications", "languages", "exclusions"):
        _set(p, k, form, k, lines)

    facts = p.setdefault("application_facts", {})
    if "facts.notice_period" in form:
        facts["notice_period"] = form["facts.notice_period"].strip()
        facts["authorized_to_work_in"] = items(form.get("facts.authorized_to_work_in", ""))
        facts["needs_sponsorship_outside_india"] = "facts.needs_sponsorship_outside_india" in form

    comp = p.setdefault("compensation", {})
    _set(comp, "current_monthly_take_home", form, "comp.current_monthly_take_home",
         lambda v: int(v.replace(",", "")) if v.strip() else None)
    _set(comp, "current_annual_ctc", form, "comp.current_annual_ctc", money)
    _set(comp, "current_ctc_answer", form, "comp.current_ctc_answer")
    _set(comp, "expected_india_min_annual", form, "comp.expected_india_min_annual", money)
    _set(comp, "expected_india_answer", form, "comp.expected_india_answer")
    if "comp.expected_international" in form:
        comp["expected_international"] = international_from_text(form["comp.expected_international"])

    prefs = p.setdefault("preferences", {})
    if "prefs.salary_min_annual" in form or "prefs.salary_target_annual" in form:  # in your own currency (app/pay.py)
        from . import pay
        cur = (form.get("prefs.salary_currency") or "").strip().upper()
        cur = cur if re.fullmatch(r"[A-Z]{3}", cur) else pay.wanted(p)[0]
        low, aim = pay.read(form.get("prefs.salary_min_annual", ""), cur), pay.read(form.get("prefs.salary_target_annual", ""), cur)
        if low or aim or any(k.startswith("salary_") for k in prefs):
            pay.keep(prefs, cur, low, aim)
    _set(prefs, "target_roles", form, "prefs.target_roles", lines)
    if "prefs.fields_shown" in form:
        from .fields import FIELDS, field_ids
        ticked = [f for f in FIELDS if f"prefs.field.{f}" in form]  # none ticked: worked out automatically
        auto = field_ids({**p, "preferences": {k: v for k, v in prefs.items() if k != "fields"}})
        if prefs.get("fields") or ticked != auto:  # the ticks as shown for an automatic field change nothing
            prefs["fields"] = ticked
    return p


def international_from_text(text: str):
    """'UAE: AED 9,000-11,000 per month' per line; a line without a country is the default. None when empty."""
    out = {}
    for line in lines(text):
        country, sep, answer = line.partition(":")
        if sep and len(country) <= 30 and answer.strip():
            out[country.strip()] = answer.strip()
        else:
            out["default"] = line
    if not out:
        return None
    return out["default"] if list(out) == ["default"] else out


def international_to_text(value) -> str:
    if not value:
        return ""
    if isinstance(value, str):
        return value
    return "\n".join(v if k == "default" else f"{k}: {v}" for k, v in value.items())


def job_span(job: dict, today=None) -> str:
    """'1 yr 4 mos' from a job's start and end months (end empty = still there)."""
    from datetime import date
    today = today or date.today()
    try:
        y1, m1 = (int(x) for x in str(job.get("start", ""))[:7].split("-"))
        y2, m2 = (int(x) for x in str(job.get("end"))[:7].split("-")) if job.get("end") else (today.year, today.month)
    except ValueError:
        return ""
    months = max(0, (y2 - y1) * 12 + (m2 - m1) + 1)
    y, m = divmod(months, 12)
    return " ".join(x for x in (f"{y} yr{'s' if y > 1 else ''}" if y else "", f"{m} mo{'s' if m > 1 else ''}" if m else "") if x)


def profile_strength(profile: dict) -> tuple[int, list[dict]]:
    """How complete the profile is (0-100) and the most useful things to add next, each with its section."""
    c = profile.get("contact") or {}
    jobs = profile.get("employment") or []
    skills = sum(len(v) for k, v in (profile.get("skills") or {}).items() if k != "tools")
    prefs = profile.get("preferences") or {}
    checks = [
        (bool(profile.get("name")) and not is_new_profile(profile), "Add your name", "about"),
        (bool(c.get("email") and c.get("phone")), "Add your email and phone", "about"),
        (bool(c.get("linkedin")), "Add your LinkedIn link", "about"),
        (bool(jobs) or bool(profile.get("education")), "Add your work experience or education", "experience"),
        (all(len(j.get("highlights") or []) >= 2 for j in jobs) if jobs else True,
         "Write at least two lines for each job: what you did and the result", "experience"),
        (bool(profile.get("projects")), "Add a project you're proud of", "projects"),
        (skills >= 8, "List at least 8 skills (CVs only claim what's listed)", "skills"),
        (bool(prefs.get("target_roles")), "Add the job titles you want", "where"),
        (bool((profile.get("compensation") or {}).get("expected_india_answer")), "Add your expected salary answer", "answers"),
        (bool((profile.get("application_facts") or {}).get("notice_period")), "Add your notice period", "answers"),
        (bool(profile.get("education")), "Add your education", "education"),
    ]
    done = sum(ok for ok, _, _ in checks)
    todo = [{"text": t, "section": s} for ok, t, s in checks if not ok]
    todo += [{"text": f"Check: {f}", "section": "about"} for f in profile.get("review_flags") or []]
    return round(100 * done / len(checks)), todo
