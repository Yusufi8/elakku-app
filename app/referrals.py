"""Getting referred: where to look for people at the company, and a message to ask them.

Elakku never logs in to LinkedIn or reads it for you (its terms forbid that). It gives you search links
to open yourself, a polite message built from true facts, and a place to note who you asked.
"""
import re
from datetime import date, timedelta
from urllib.parse import quote_plus

from .letters import _a, _join, _matching

FOLLOW_UP_AFTER = 5  # days after asking with no reply


def _role_words(title: str) -> str:
    words = [w for w in re.findall(r"[A-Za-z+#.]+", title) if w.lower() not in {"senior", "junior", "sr", "jr", "lead", "-"}]
    return " ".join(words[:3])


def search_links(profile: dict, job) -> list[dict]:
    """Searches you open in your own browser, signed in as yourself."""
    people = "https://www.linkedin.com/search/results/people/?keywords="
    company, role = job.company, _role_words(job.title or "")
    links = [{"label": f"People at {company} in this kind of role", "url": people + quote_plus(f"{company} {role}"),
              "why": "They know the team; one of them may be the hiring manager."},
             {"label": f"Recruiters at {company}", "url": people + quote_plus(f"{company} recruiter OR talent acquisition"),
              "why": "Recruiters can tell you if the role is still open and move your CV forward."}]
    for edu in (profile.get("education") or [])[:2]:
        school = (edu.get("institution") or "").split(",")[0].strip()
        if school:
            links.append({"label": f"{school} alumni at {company}", "url": people + quote_plus(f"{company} {school}"),
                          "why": "People from your college are the most likely to say yes."})
    for job_ in (profile.get("employment") or [])[1:3]:
        if job_.get("company"):
            links.append({"label": f"Ex-{job_['company']} people at {company}", "url": people + quote_plus(f"{company} {job_['company']}"),
                          "why": "Former colleagues of your old company who moved there."})
    links.append({"label": "Search Google instead", "url": "https://www.google.com/search?q=" +
                  quote_plus(f'site:linkedin.com/in "{company}" "{role}"'), "why": "Finds public profiles without signing in."})
    return links


def message(profile: dict, job, short: bool = False) -> str:
    """A referral request. The personal line (how you know them) is left for you."""
    first = (profile.get("name") or "").split()[0] if profile.get("name") else ""
    role = profile.get("current_designation") or "professional"
    skills = _matching(profile, job)[:3]
    link = job.job_url or job.apply_url or ""
    if short:  # LinkedIn connection notes allow 300 characters
        text = (f"Hi [ADD: name], I'm {_a(role)} applying for the {job.title} role at {job.company}. "
                f"[ADD: how you know them, e.g. same college]. Would you be open to a quick word about the team? Thanks, {first}")
        return text[:300]
    return (f"Hi [ADD: name],\n\nI came across the {job.title} role at {job.company}{f' ({link})' if link else ''} and I'd love to apply. "
            f"I'm {_a(role)}" + (f" working with {_join(skills)}" if skills else "") + ". "
            "[ADD: how you know them, e.g. we were both at the same college.]\n\n"
            "Would you be open to referring me, or pointing me to the right person? I can send my CV and a two-line summary "
            "so it takes you a minute. No worries at all if not.\n\n"
            f"Thank you,\n{profile.get('name', '')}")


def due(contacts, today: date | None = None) -> list:
    """People you asked a while ago who haven't replied yet."""
    today = today or date.today()
    return [c for c in contacts if c.status == "Asked" and c.asked_on and c.asked_on <= today - timedelta(days=FOLLOW_UP_AFTER)]
