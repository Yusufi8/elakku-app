"""How well a CV matches its job, the way recruiters' keyword scans count it, and adding what's missing truthfully.

match():      the share of the job's skills the CV shows, which missing ones your profile has (they may be added)
              and which it doesn't (never added: the CV only says what's true)
add_skills(): puts the ones your profile has into the CV's skills, in the group they belong to, and remakes the
              files. An approved CV is never changed: the edit becomes a new version to approve (app/packages.py).
"""
import copy
import json

from .base_cvs import DISPLAY


def _name(skill: str) -> str:
    return DISPLAY.get(skill.lower()) or (skill.upper() if len(skill) <= 3 else skill[:1].upper() + skill[1:])


def match(v, job, profile: dict) -> dict | None:
    from .cvdoc import keyword_match
    if not v or not v.doc_json or not (job.description or "").strip():
        return None
    m = keyword_match(json.loads(v.doc_json), 2, job.description, profile)
    if m["score"] is None:
        return None
    # Skills your profile's own rules say not to present (e.g. "Tally integration is incomplete") are never offered
    rules = " ".join(profile.get("exclusions") or []).lower()
    careful = [k for k in m["add"] if k.lower() in rules]
    m["add"] = [k for k in m["add"] if k not in careful]
    m["lack"] = m["lack"] + careful
    return {**m, "found_names": [_name(k) for k in m["found"]], "add_names": [_name(k) for k in m["add"]],
            "lack_names": [_name(k) for k in m["lack"]], "total": len(m["found"]) + len(m["add"]) + len(m["lack"])}


def _group_for(skill: str, groups: list[dict], profile: dict) -> dict:
    """The skills group a skill belongs in: technical ones with development and tools, the rest with modules."""
    tech = {s.lower() for s in (profile.get("skills") or {}).get("technical", [])}
    words = ("backend", "development", "technical", "integration", "tools") if skill.lower() in tech else \
            ("functional", "erp", "module", "delivery")
    for w in words:
        for g in groups:
            if w in g["name"].lower():
                return g
    return groups[-1] if skill.lower() in tech else groups[0]


def add_skills(db, v, profile: dict, skills: list[str]):
    """Add these skills (only ones your profile has) to the CV; returns the version that now holds them."""
    from .packages import save_edits
    m = match(v, v.job, profile)
    allowed = set(m["add"]) if m else set()
    chosen = [s for s in skills if s in allowed]
    if not chosen:
        raise ValueError("Nothing to add: every skill this job asks for that your profile has is on the CV already.")
    doc = copy.deepcopy(json.loads(v.doc_json))
    section = next((s for s in doc["sections"] if s["key"] == "skills"), None)
    if not section or not section.get("groups"):
        raise ValueError("This CV has no skills section to add to. Add them in the CV editor.")
    for s in chosen:
        g = _group_for(s, section["groups"], profile)
        if _name(s).lower() not in {i["text"].lower() for i in g["items"]}:
            g["items"].append({"text": _name(s), "onepage": True})
    return save_edits(db, v, doc)
