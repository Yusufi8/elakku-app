"""Line-by-line check of a CV: every line it prints, and the profile fact behind it.

Generated lines are copied or assembled from the master profile; edits in the CV editor (by you or the local AI)
can drift. Each line is matched to the profile: unchanged copies are fine, edited lines are compared with the profile
line they came from, and anything the profile doesn't support is a problem that blocks approval."""
import json
import re
from difflib import SequenceMatcher

from .ai import invented
from .cvdoc import view
from .profile import all_skills, experience_claim, experience_phrase, highlights
from .resume import every_skill_vocabulary, never_claim_hits, unsupported_skills

PLACEHOLDER = re.compile(r"\[(?:ADD|CHECK):[^\]]*\]")
# The letter template's own words ("Dear Hiring Team", "My CV is attached") are not claims about the person.
LETTER_WORDS = "Dear Hiring Team, I am applying for the role. My CV is attached. Kind regards. Recent work. From my current role."


def _closest(text: str, candidates: list[tuple[str, str]]) -> tuple[str, str, float]:
    """(source text, where, similarity) of the profile line most like `text`."""
    best = ("", "", 0.0)
    for cand, where in candidates:
        r = SequenceMatcher(None, text.lower(), cand.lower()).ratio()
        if r > best[2]:
            best = (cand, where, r)
    return best


def check_cv(doc: dict, profile: dict) -> dict:
    """{"rows": [{section, text, status, source, warnings}], "problems": n, "edited": n, "ok": n}.
    status: "same" (copied from the profile), "edited" (reworded; compared with its source), "problem"."""
    v = view(doc, 2)
    profile_text = json.dumps(profile, ensure_ascii=False)
    owned = all_skills(profile)
    vocab = every_skill_vocabulary(profile)
    rows = []

    def add(section, text, status, source, warnings=()):
        warnings = list(warnings) + [f"the profile says never to claim {t}" for t in never_claim_hits(text, profile)]
        rows.append({"section": section, "text": text, "status": "problem" if warnings else status,
                     "source": source, "warnings": warnings})

    headline = v["header"].get("headline", "")
    if headline:
        extra = unsupported_skills(headline, profile)
        add("Headline", headline, "same", "your title and target roles",
            [f"names skill(s) your profile doesn't list: {', '.join(extra)}"] if extra else [])

    facts = []  # (line, where) for every highlight in the profile
    for job in profile.get("employment", []):
        for h in highlights(job):
            for t in (h["text"], h.get("short")):
                if t:
                    facts.append((t, f"{job['company']} · {job['title']}"))
    titles = {(j["company"], j["title"]) for j in profile.get("employment", [])}

    for s in v["sections"]:
        if s["key"] == "summary" and s.get("text", "").strip():
            for sentence in (x for x in re.split(r"(?<=[.!?])\s+", s["text"].strip()) if x):
                allowed = f"{profile_text}\n{experience_claim(profile)}\n{experience_phrase(profile)}"
                warnings = invented(sentence, allowed, profile_text, owned, vocab)
                extra = unsupported_skills(sentence, profile)
                if extra:
                    warnings.append(f"names skill(s) your profile doesn't list: {', '.join(extra)}")
                add("Summary", sentence, "same", "built from your title, experience, projects and skills",
                    list(dict.fromkeys(warnings)))
        elif s["key"] == "skills":
            for g in s["groups"]:
                for item in g["items"]:
                    extra = unsupported_skills(item, profile)
                    add(f"Skills · {g['name']}", item, "same", "your profile's skills",
                        [f"not in your profile's skills: {', '.join(extra)}"] if extra else [])
        elif s["key"] == "experience":
            for job in s["items"]:
                where = f"{job['company']} · {job['title']}"
                if (job["company"], job["title"]) not in titles:
                    add("Experience", where, "problem", "", ["this job title and company aren't in your profile"])
                for b in job["bullets"]:
                    if any(b == f for f, _ in facts):
                        add(f"Experience · {job['company']}", b, "same", "copied from your profile")
                        continue
                    src, src_where, sim = _closest(b, facts)
                    if sim < 0.45:
                        add(f"Experience · {job['company']}", b, "problem", "",
                            ["no line in your profile is like this one: add it to your profile first if it's true"])
                    else:
                        add(f"Experience · {job['company']}", b, "edited", f"{src_where}: “{src}”",
                            invented(b, src, profile_text, owned, vocab))
        elif s["key"] == "projects":
            known = {p.get("name", ""): p for p in profile.get("projects", [])}
            for p in s["items"]:
                line = f"{p['name']}: {p.get('summary', '')}".strip(": ")
                src = known.get(p["name"])
                if src and p.get("summary", "") == src.get("summary", ""):
                    add("Projects", line, "same", "copied from your profile")
                elif src:
                    add("Projects", line, "edited", f"your project “{src['name']}”: “{src.get('summary', '')}”",
                        invented(p.get("summary", ""), src.get("summary", ""), profile_text, owned, vocab))
                else:
                    add("Projects", line, "problem", "", ["this project isn't in your profile"])
        elif s["key"] == "education":
            degrees = {(e.get("degree", ""), e.get("institution", "")) for e in profile.get("education", [])}
            for e in s["items"]:
                ok = (e["degree"], e["institution"]) in degrees
                add("Education", f"{e['degree']}, {e['institution']}", "same" if ok else "problem",
                    "copied from your profile" if ok else "", [] if ok else ["not in your profile's education"])
        elif s["key"] == "certifications":
            listed = set(profile.get("certifications", []))
            for c in s.get("items", []):
                add("Certifications", c, "same" if c in listed else "problem", "copied from your profile" if c in listed else "",
                    [] if c in listed else ["not in your profile's certifications"])

    count = lambda st: sum(r["status"] == st for r in rows)
    return {"rows": rows, "problems": count("problem"), "edited": count("edited"), "same": count("same")}


def check_letter(text: str, profile: dict, job=None) -> list[str]:
    """What a cover letter claims that the profile doesn't support. [ADD: …] notes are left alone (yours to fill in)."""
    body = PLACEHOLDER.sub(" ", text or "")
    job_text = " ".join(str(getattr(job, k, "") or "") for k in ("title", "company", "location", "description")) if job else ""
    profile_text = json.dumps(profile, ensure_ascii=False)
    allowed = f"{profile_text}\n{job_text}\n{experience_claim(profile)}\n{experience_phrase(profile)}\n{LETTER_WORDS}"
    warnings = invented(body, allowed, allowed, all_skills(profile), every_skill_vocabulary(profile))
    extra = unsupported_skills(body, profile)
    if extra:
        warnings.append(f"names skill(s) your profile doesn't list: {', '.join(extra)}")
    warnings += [f"the profile says never to claim {t}" for t in never_claim_hits(body, profile)]
    return list(dict.fromkeys(warnings))


def placeholders(pkg: dict) -> list[str]:
    """[ADD: …] and [CHECK: …] notes left in the cover letter and answers: yours to fill in before sending."""
    texts = [pkg.get("cover_letter") or ""] + list((pkg.get("answers") or {}).values())
    return list(dict.fromkeys(m.group(0) for t in texts for m in PLACEHOLDER.finditer(t)))
