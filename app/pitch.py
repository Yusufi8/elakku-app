"""A pitch: writing to a company that has no opening for you yet (an open application).

A pitch is a job in your list like any other (source "pitch", the role you'd do, the company), so it goes the same
way: a CV tailored to the role, approved by you, then sent by email from Elakku or from your own email app, and
tracked with follow-ups and replies. Its email and LinkedIn note say plainly that there's no advertised opening.
Everything in them comes from your profile and your own one line on why this company; nothing about the company is
made up.

Companies worth pitching, suggested on the Pitch page: ones in your list that advertised your kind of role a while
ago (a role they hire for, the posting probably filled or closed), and ones where people you know work (LinkedIn's
Connections.csv, app/network.py). Never the companies you said No to for the company, ones you already applied to
or pitched, or ones with a role open in your list.
"""
import re
from datetime import date, timedelta

from .letters import LINKEDIN_LIMIT, _a, _join, _signature, _who
from .profile import current_city, experience_claim

SOURCE = "pitch"
OLD = timedelta(days=30)  # a posting this old is probably filled or closed: the company hires for the role, though
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$", re.I)
BAR = 55  # a fit at least this good makes the company worth a pitch
OPEN = ("Discovered", "Verified", "Shortlisted", "CV Generated", "Awaiting Review", "Approved")


def is_pitch(job) -> bool:
    return (getattr(job, "source", "") or "") == SOURCE


def default_role(profile: dict) -> str:
    return profile.get("current_designation") or (profile.get("employment") or [{}])[0].get("title") or ""


def _description(role: str, company: str, why: str, email: str, contact: str) -> str:
    lines = [f"Open application to {company}: there's no advertised opening. The role: {role}.",
             f"Why {company} (in your words): {why}"]
    if email:
        lines.append(f"Send the CV to {email}" + (f" ({contact})." if contact else "."))
    return "\n\n".join(lines)


def create(db, profile: dict, company: str, why: str, role: str = "", email: str = "", contact: str = "",
           location: str = "", website: str = ""):
    """The pitch as a job in your list, at Saved. Returns (job, created); raises ValueError with what's missing."""
    from .db import Job
    from .services import add_job
    company, why, email = company.strip(), " ".join(why.split()), email.strip()
    role = role.strip() or default_role(profile)
    if not company:
        raise ValueError("Type the company's name.")
    if len(why) < 15:
        raise ValueError(f"Write one sentence on why {company}: it's the one line only you can write.")
    if email and not EMAIL.match(email):
        raise ValueError(f"{email} doesn't look like an email address.")
    if website and not website.startswith(("http://", "https://")):
        website = "https://" + website
    job = Job(title=role, company=company, location=location.strip() or current_city(profile) or "",
              job_url=website.strip(), description=_description(role, company, why, email, contact.strip()),
              source=SOURCE, status="Shortlisted", recruiter_contact=contact.strip(), notes=why)
    return add_job(db, job)


def _first(profile: dict) -> str:
    return (profile.get("name") or "").split(" ")[0]


def _proof(profile: dict) -> str:
    """The first highlight of the current role, in the profile's own words: the one line of proof."""
    jobs = profile.get("employment") or []
    for h in (jobs[0].get("highlights") or []) if jobs else []:
        text = h.get("short") or h.get("text") if isinstance(h, dict) else h
        if text:
            return text.strip().rstrip(".") + "."
    return ""


def email(profile: dict, job) -> dict[str, str]:
    """The pitch email: who you are, that there's no opening, why them (your line), one line of proof, an ask."""
    claim = experience_claim(profile) if profile.get("employment") else ""
    proof = _proof(profile)
    hello = f"Hello {job.recruiter_contact}," if job.recruiter_contact else "Hello,"
    body = f"""{hello}

I'm {_who(profile)}{f" with {claim} of experience" if claim else ""}. I couldn't find an open {job.title} role at {job.company}, but I'd like to be considered for the next one, or for a conversation before it's advertised.

{job.notes or f"[ADD: in one sentence, why {job.company}.]"}
{f"{chr(10)}Recent work: {proof}{chr(10)}" if proof else ""}
My CV is attached. Would a 15-minute call in the next few weeks suit you?

Kind regards,
{_signature(profile)}
"""
    return {"subject": f"{job.title}: open application from {profile.get('name', '')}", "body": body}


def linkedin_note(profile: dict, job) -> str:
    """A connection note under LinkedIn's 300 characters, to someone at the company."""
    city = current_city(profile)
    note = (f"Hi [ADD: name], I'm {_a(profile.get('current_designation') or 'professional')}"
            f"{f' in {city}' if city else ''}. I'd like to work at {job.company} as {_a(job.title)}; no role is open "
            f"now, so I'm introducing myself early. Could we have a short chat? Thanks, {_first(profile)}")
    if len(note) > LINKEDIN_LIMIT:
        note = (f"Hi [ADD: name], I'd like to work at {job.company} as {_a(job.title)}; no role is open now. "
                f"Could we have a short chat? Thanks, {_first(profile)}")
    return note[:LINKEDIN_LIMIT]


def _seen_on(job) -> date | None:
    """When the posting went up, or else when Elakku found it."""
    return job.posted_date or (job.created_at.date() if getattr(job, "created_at", None) else None)


def suggestions(jobs, profile: dict, people: list[dict] | None = None, today: date | None = None,
                said_no: dict | None = None, limit: int = 8) -> list[dict]:
    """Companies worth a pitch: [{"company", "why", "role"}], best first. `said_no` is {job id: your No reason}."""
    from .network import load, norm
    from .swipe import company_key
    from .tracking import AFTER_APPLY
    today, said_no = today or date.today(), said_no or {}
    people = load() if people is None else people
    role = default_role(profile)
    skipped = {company_key(e.get("company", "")) for e in profile.get("employment") or []}  # never your own employers
    busy, seen, out, senior = set(), set(), [], []
    for j in jobs:
        key, when = company_key(j.company), _seen_on(j)
        if is_pitch(j) or j.status in AFTER_APPLY or j.status == "Rejected":
            busy.add(key)
        elif j.status == "Not Interested":
            if (said_no.get(j.id) or "").lower() == "too senior":
                senior.append(j)  # they hire your kind of role, one level up
            else:
                skipped.add(key)
        elif j.status in OPEN and (j.verify_state == "active" or not (when and today - when > OLD)):
            busy.add(key)  # a role there is open: apply to that instead
    for j in sorted(senior, key=lambda j: -(j.score or 0)):
        key = company_key(j.company)
        if key and key not in skipped | busy | seen:
            seen.add(key)
            out.append({"company": j.company, "role": role,
                        "why": f"Their “{j.title}” was too senior for you: they hire your kind of role, so pitch "
                               "yourself at your level."})
    for j in sorted(jobs, key=lambda j: -(j.score or 0)):
        key = company_key(j.company)
        if not key or key in skipped | busy | seen or (j.score or 0) < BAR or j.status not in OPEN:
            continue
        seen.add(key)
        out.append({"company": j.company, "role": role,
                    "why": f"Advertised “{j.title}” on {_seen_on(j):%d %b}, probably filled or closed by now: they "
                           "hire your kind of role."})
    counts: dict = {}
    for p in people:
        if p.get("company"):
            counts.setdefault(norm(p["company"]), []).append(p)
    for key, group in sorted(counts.items(), key=lambda kv: -len(kv[1])):
        name = group[0]["company"]
        if not key or len(group) < 2 or company_key(name) in skipped | busy | seen:  # one contact is often a stranger
            continue
        seen.add(company_key(name))
        out.append({"company": name, "role": role,
                    "why": f"You know {len(group)} people there: ask one of them to pass it on."})
    return out[:limit]


GRADES = {"Gold": 3, "Silver": 2, "Ready": 1}


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z]{4,}", (text or "").lower()))


def odoo_partners(profile: dict, jobs, limit: int = 10) -> dict | None:
    """For an Odoo profile: the Odoo partners in your country worth a pitch, from the directory the daily search
    reads (app/sources/odoo_partners.py). {"country", "read" (date or ""), "list": [{"company", "role", "why",
    "website", "profile"}]}. Partners whose client industries share words with your skills come first, then by level
    and clients; ones already in your list, or your own employers, aren't shown. None for other professions."""
    from datetime import datetime
    from .fields import is_odoo
    from .sources import odoo_partners as directory
    from .swipe import company_key
    if not is_odoo(profile):
        return None
    country = directory.countries_for(profile)[0]
    entry = directory._read_cache().get(country) or {}
    taken = {company_key(j.company) for j in jobs} | {company_key(e.get("company", "")) for e in profile.get("employment") or []}
    yours = _words(" ".join(s for g in ("technical", "functional") for s in (profile.get("skills") or {}).get(g, [])))
    ranked = []
    for i, p in enumerate(entry.get("partners") or []):
        if company_key(p["name"]) in taken:
            continue
        match = [name for _, name in p.get("industries") or [] if yours & _words(name)]
        ranked.append(((len(match), GRADES.get(p.get("grade", ""), 0), p.get("references", 0), -i), p, match))
    ranked.sort(key=lambda t: t[0], reverse=True)
    out = []
    for _, p, match in ranked[:limit]:
        bits = [f"{p['grade']} Odoo partner" if p.get("grade") else "Odoo partner"]
        if p.get("references"):
            bits.append(f"{p['references']} client{'s' if p['references'] != 1 else ''}")
        if p.get("experts"):
            bits.append(f"{p['experts']} certified expert{'s' if p['experts'] != 1 else ''}")
        why = ", ".join(bits) + (f"; clients in {' and '.join(match[:2])}, like your work" if match else "") + "."
        out.append({"company": p["name"], "role": default_role(profile), "why": why, "website": p.get("site", ""),
                    "profile": p.get("profile", "")})
    read = datetime.fromtimestamp(entry["fetched"]).strftime("%d %b %Y") if entry.get("fetched") else ""
    return {"country": country.rsplit("-", 1)[0].replace("-", " ").title(), "read": read, "list": out}
