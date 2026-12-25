"""Start a profile from an existing CV (first run, or a friend setting Elakku up).

The result is a *draft*: shown in the profile form for the person to check and save. Nothing in it is
trusted. Contact details come from simple patterns; the rest comes from the local AI when it is running,
and every line it returns must be found in the CV text itself, so it can't invent experience or skills.
"""
import copy
import json
import re
import subprocess
from pathlib import Path

from . import ai
from .config import PROFILE_PATH, log
from .extract import _find_skills

DRAFT_PATH = PROFILE_PATH.with_name("profile_draft.json")

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
PHONE = re.compile(r"(?:\+\d{1,3}[\s-]?)?(?:\d[\s-]?){9,11}\d")
LINKEDIN = re.compile(r"(?:https?://)?(?:[a-z]{2,3}\.)?linkedin\.com/in/[\w%-]+/?", re.I)
GITHUB = re.compile(r"(?:https?://)?github\.com/[\w-]+/?", re.I)
PORTFOLIO = re.compile(r"(?:portfolio|website)\s*:\s*(\S+)|(\b[\w-]+\.(?:netlify\.app|vercel\.app|github\.io)\S*)", re.I)
MONTH = re.compile(r"^\d{4}-\d{2}$")
MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_MON = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+\d{4}"
DATE_RANGE = re.compile(rf"({_MON}|\d{{1,2}}/\d{{4}})\s*(?:–|-|—|to)\s*(present|current|now|till date|{_MON}|\d{{1,2}}/\d{{4}})", re.I)

SYSTEM = """You copy facts from a CV into JSON. Use only what the CV text says, copying wording exactly.
Never add, guess, improve or summarise. Leave a field empty if the CV doesn't state it.
Dates as "YYYY-MM" (use "YYYY-01" if only a year is given); "end" is null for a current job.
Reply with JSON only:
{"name": "", "current_designation": "", "location": "",
 "employment": [{"company": "", "title": "", "location": "", "start": "", "end": null, "highlights": ["exact bullet text"]}],
 "projects": [{"name": "", "summary": ""}],
 "education": [{"degree": "", "institution": "", "years": ""}],
 "skills": ["skill"], "certifications": [""], "languages": [""]}"""


def extract_text(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        out = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, timeout=60)
        return out.stdout
    if suffix == ".docx":
        from docx import Document
        d = Document(str(path))
        parts = [p.text for p in d.paragraphs]
        for table in d.tables:
            for row in table.rows:
                parts.append(" | ".join(c.text for c in row.cells))
        return "\n".join(parts)
    return path.read_text(encoding="utf-8", errors="replace")


def to_month(text: str) -> str:
    """'Apr 2026', 'April 2026', '04/2026' -> '2026-04'; anything else -> ''."""
    t = (text or "").strip().lower()
    if MONTH.match(t):
        return t
    m = re.match(r"([a-z]{3})[a-z]*\.?\s+(\d{4})$", t)
    if m and m.group(1) in MONTHS:
        return f"{m.group(2)}-{MONTHS.index(m.group(1)) + 1:02d}"
    m = re.match(r"(\d{1,2})/(\d{4})$", t)
    if m and 1 <= int(m.group(1)) <= 12:
        return f"{m.group(2)}-{int(m.group(1)):02d}"
    return ""


def dates_near(text: str, company: str) -> tuple[str, str | None] | None:
    """The date range printed within two lines of the company name, as (start, end or None)."""
    lines = text.splitlines()
    key = _norm(company)[:25]
    for i, line in enumerate(lines):
        if key and key in _norm(line):
            for near in lines[max(0, i - 2): i + 3]:
                m = DATE_RANGE.search(near)
                if m:
                    end = to_month(m.group(2))
                    return to_month(m.group(1)), (end or None)
    return None


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def found_in(text: str, source_norm: str, share: float = 0.8) -> bool:
    """Is (nearly) every word of `text` in the CV? Line breaks and bullets in the PDF make exact matching too strict,
    but every number must be there exactly: "Reconciled 30 accounts" is not the CV's "Reconciled 3 accounts"."""
    words = _norm(text).split()
    if not words:
        return False
    if " ".join(words) in source_norm:
        return True
    have = set(source_norm.split())
    if any(w not in have for w in words if w.isdigit()):
        return False
    return sum(w in have for w in words) / len(words) >= share


def years_near(text: str, company: str) -> set[str]:
    """Four-digit years printed within two lines of the company name."""
    lines = text.splitlines()
    key = _norm(company)[:25]
    out = set()
    for i, line in enumerate(lines):
        if key and key in _norm(line):
            for near in lines[max(0, i - 2): i + 3]:
                out |= set(re.findall(r"\b(?:19|20)\d{2}\b", near))
    return out


def basic_fields(text: str) -> dict:
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    name = next((l for l in lines[:5] if len(l) < 40 and not re.search(r"[@\d|/:]", l)), "")
    phone = PHONE.search(text)
    link = lambda rx: (m.group().rstrip("/") if (m := rx.search(text)) else "")
    li, gh = link(LINKEDIN), link(GITHUB)
    pm = PORTFOLIO.search(text)
    site = (pm.group(1) or pm.group(2)).rstrip("/|,") if pm else ""
    return {"name": re.sub(r"\s{2,}", " ", name).title() if name.isupper() else re.sub(r"\s{2,}", " ", name),
            "email": (m.group() if (m := EMAIL.search(text)) else ""),
            "phone": phone.group().strip() if phone else "",
            "linkedin": ("https://" + li) if li and not li.startswith("http") else li,
            "github": ("https://" + gh) if gh and not gh.startswith("http") else gh,
            "portfolio": ("https://" + site) if site and not site.startswith("http") else site}


# --- reading a CV without AI: its sections, then each job's title, company, dates and lines -------------------
HEADINGS = [
    ("summary", r"(professional\s+)?summary|profile|about( me)?|career objective|objective"),
    ("experience", r"(work(ing)?\s+|professional\s+|relevant\s+)?experience|employment( history)?|work history|career history"),
    ("education", r"education(al)?( background| qualifications?)?|academic( background| qualifications?)?|qualifications?"),
    ("skills", r"(technical\s+|key\s+|core\s+|professional\s+)?skills( summary)?|core competencies|competencies|technologies|tech stack"),
    ("projects", r"(selected\s+|personal\s+|academic\s+|key\s+)?projects"),
    ("certifications", r"certifications?|certificates|courses|licen[cs]es( & certifications)?"),
    ("languages", r"languages( known)?"),
]
HEADING = [(key, re.compile(rf"^\s*({rx})\s*:?\s*$", re.I)) for key, rx in HEADINGS]
INLINE = re.compile(rf"^\s*(?P<head>{'|'.join(rx for _, rx in HEADINGS)})\s*:\s*(?P<rest>\S.*)$", re.I)
BULLET = re.compile(r"^\s*([-•*·▪●◦‣–]|\d+[.)])\s+")
ROLE = re.compile(r"\b(developer|engineer|consultant|manager|analyst|intern|trainee|nurse|teacher|lecturer|executive|"
                  r"specialist|designer|accountant|officer|assistant|lead|administrator|associate|architect|scientist|"
                  r"programmer|technician|coordinator|supervisor|representative|advisor|head|director|tester|"
                  r"implementer|support|operator|agent|clerk|pharmacist|doctor|physician)\b", re.I)
SEPARATORS = re.compile(r"\s+[|·•—–@]\s+|\s+-\s+|\s{3,}|\s+at\s+")


def _sections(text: str) -> dict[str, list[str]]:
    """The CV's lines under each heading it uses; lines before the first heading go under "top"."""
    out, current = {"top": []}, "top"
    for line in text.splitlines():
        key = next((k for k, rx in HEADING if len(line.strip()) <= 45 and rx.match(line)), None)
        inline = INLINE.match(line)  # "SKILLS: Python, PostgreSQL" on one line
        if key:
            current = key
            out.setdefault(key, [])
        elif inline:
            current = next(k for k, rx in HEADING if rx.match(inline.group("head")))
            out.setdefault(current, []).append(inline.group("rest"))
        else:
            out.setdefault(current, []).append(line.rstrip())
    return out


def _blocks(lines: list[str]) -> list[tuple[list[str], list[str]]]:
    """(heading lines, bullet lines) per job: a new job starts at a plain line after its predecessor's bullets.
    A wrapped bullet (the next line starting in lower case, or the bullet not yet finished) stays one line."""
    blocks, head, lines_ = [], [], []
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if BULLET.match(line):
            lines_.append(BULLET.sub("", line).strip())
        elif lines_ and not DATE_RANGE.search(line) and (line[0].islower() or not re.search(r"[.;!?:)]$", lines_[-1])):
            lines_[-1] += " " + line
        elif lines_:
            blocks.append((head, lines_))
            head, lines_ = [line], []
        else:
            head.append(line)
    if head or lines_:
        blocks.append((head, lines_))
    return blocks


def _tidy(piece: str) -> str:
    """A heading piece without stray separators, and without a bracket that has lost its partner (the dates' "(")."""
    piece = piece.strip(" ,|–-")
    while piece and ((piece.endswith(")") and piece.count("(") < piece.count(")")) or
                     (piece.startswith("(") and piece.count("(") > piece.count(")"))):
        piece = piece[:-1] if piece.endswith(")") else piece[1:]
        piece = piece.strip(" ,|–-")
    return piece


def _job(head: list[str], bullets: list[str]) -> dict | None:
    """One job from its heading lines: the dates, the part that names a role (the title) and the rest (company, place)."""
    joined = " | ".join(head)
    m = DATE_RANGE.search(joined)
    if not m:
        return None
    start, end = to_month(m.group(1)), to_month(m.group(2)) or None
    pieces = []
    for x in SEPARATORS.split(joined.replace(m.group(0), " | ")):
        # "Odoo Developer, Acme Ltd, Chennai": a title with the company and place after commas
        parts = x.split(",") if "," in x and ROLE.search(x.split(",")[0]) else [x]
        pieces += [_tidy(y) for y in parts if _tidy(y)]
    title = next((x for x in pieces if ROLE.search(x) and len(x) <= 70), "")
    rest = [x for x in pieces if x != title]
    company, location = (rest[0] if rest else ""), ""
    if "," in company:  # "Acme Analytics Pvt Ltd, Bengaluru"
        company, location = [x.strip() for x in company.split(",", 1)]
    elif len(rest) > 1 and len(rest[1]) <= 40:
        location = rest[1]
    if not company:
        return None
    return {"company": company[:120], "title": title[:120], "location": location[:80], "start": start, "end": end,
            "highlights": [{"text": b, "tags": []} for b in bullets if len(b) > 3]}


def _items(lines: list[str]) -> list[str]:
    """A skills list, however it's written: "Python, SQL", "Languages: Python | Java", one per line."""
    out = []
    for line in lines:
        line = BULLET.sub("", line.strip())
        line = re.sub(r"^[A-Za-z &/]{2,30}:\s*", "", line)  # "Backend & integration: Python …"
        parts = re.split(r"\s{3,}", line, 1)  # "Odoo development      Odoo 16 · QWeb …": a group label, then its skills
        if len(parts) == 2 and not re.search(r"[,·|•;]", parts[0]) and re.search(r"[,·|•;]", parts[1]):
            line = parts[1]
        out += [x.strip(" .") for x in re.split(r"\s*[,|;•·]\s*|\s{3,}", line) if x.strip(" .")]
    return [x for x in dict.fromkeys(out) if 1 < len(x) <= 40]


def rule_fields(text: str) -> tuple[dict, list[str]]:
    """What can be read from the CV without AI: its sections, copied word for word. Returns (fields, notes)."""
    sec = _sections(text)
    top = [l.strip() for l in sec.get("top", []) if l.strip()]
    out: dict = {}
    if len(top) > 1 and len(top[1]) <= 60 and not re.search(r"[@\d|]", top[1]):
        out["current_designation"] = top[1]
    place = next((x.strip() for l in top[1:4] for x in re.split(r"\s*\|\s*", l)
                  if "," in x and not re.search(r"[@\d]", x) and len(x) <= 60), "")
    if place:
        out["location"] = place
    out["employment"] = [j for j in (_job(h, b) for h, b in _blocks(sec.get("experience", []))) if j]
    out["education"] = []
    for line in (l.strip() for l in sec.get("education", []) if l.strip() and not BULLET.match(l)):
        years = re.search(r"((?:19|20)\d{2})\s*(?:–|-|—|to)\s*((?:19|20)\d{2}|present|\(in progress\))|\b((?:19|20)\d{2})\b", line, re.I)
        parts = [x.strip() for x in re.split(r",|\s{3,}|\s+[|–—]\s+", (line.replace(years.group(0), "") if years else line)) if x.strip(" ,")]
        if not parts:
            continue
        inst = next((x for x in parts[1:] if re.search(r"universit|college|institut|school|academy|\biit\b|\bnit\b", x, re.I)), "")
        out["education"].append({"degree": parts[0], "institution": inst, "years": years.group(0).strip() if years else ""})
    out["skills"] = _items(sec.get("skills", []))
    out["projects"] = []
    for line in (BULLET.sub("", l.strip()) for l in sec.get("projects", []) if l.strip()):
        name, summary = (re.split(r"\s*[:–—]\s+", line, 1) + [""])[:2]
        if summary and len(name) <= 70:
            out["projects"].append({"name": name, "where": "", "summary": summary, "tags": []})
        elif out["projects"]:
            out["projects"][-1]["summary"] = (out["projects"][-1]["summary"] + " " + line).strip()
    out["certifications"] = _items(sec.get("certifications", []))
    out["languages"] = _items(sec.get("languages", []))
    summary = " ".join(l.strip() for l in sec.get("summary", []) if l.strip())
    if summary:
        out["summary"] = summary
    found = [k for k in ("employment", "education", "skills", "projects") if out.get(k)]
    notes = [("Read from your CV's own headings, without AI: " + ", ".join(
        {"employment": f"{len(out['employment'])} job(s)", "education": "education", "skills": f"{len(out['skills'])} skills",
         "projects": f"{len(out['projects'])} project(s)"}[k] for k in found)
              + ". Every line is copied from your CV; check titles, companies and dates before saving.")
             if found else "Only contact details could be read (the CV's headings weren't recognised): add the rest below."]
    listed = len(DATE_RANGE.findall("\n".join(sec.get("experience", []))))
    if listed > len(out["employment"]):
        notes.append(f"Your CV seems to list {listed} jobs but {len(out['employment'])} were read: add the missing one(s) "
                     "with \"+ Add a job\" under Experience.")
    return out, notes


def ai_fields(text: str) -> tuple[dict, list[str]]:
    """What the local AI reads from the CV, keeping only lines found in the CV. Returns (fields, notes)."""
    status = ai.ai_status()
    if not status["available"]:
        return rule_fields(text)
    try:
        raw = ai.chat_json(SYSTEM, text[:12000], status["model"], temperature=0)
    except Exception as e:
        log.warning("CV import AI failed: %s", e)
        fields, notes = rule_fields(text)
        return fields, ["The AI didn't answer properly, so the CV was read by its headings instead."] + notes
    src = _norm(text)
    dropped, unchecked = 0, []
    out = {k: (raw.get(k) or "").strip() for k in ("name", "current_designation", "location") if isinstance(raw.get(k), str)}
    out = {k: v for k, v in out.items() if v and found_in(v, src, 1.0 if k == "current_designation" else 0.8)}
    jobs = []
    for j in raw.get("employment") or []:
        if not isinstance(j, dict) or not found_in(j.get("company", ""), src):
            dropped += 1
            continue
        hs = [h.strip() for h in j.get("highlights") or [] if isinstance(h, str) and h.strip()]
        kept = [h for h in hs if found_in(h, src)]
        dropped += len(hs) - len(kept)
        start, end = to_month(str(j.get("start") or "")), to_month(str(j.get("end") or "")) or None
        printed = dates_near(text, j["company"])
        if printed and printed[0]:  # the CV's own dates win over the model's reading
            start, end = printed
        else:  # keep the model's dates only when the CV prints those years next to the company
            near = years_near(text, j["company"])
            if start and start[:4] not in near:
                start, end = "", None
                unchecked.append(f"dates at {j['company'].strip()}")
            elif end and end[:4] not in near:
                end = None
                unchecked.append(f"end date at {j['company'].strip()}")
        title = (j.get("title") or "").strip()
        if title and not found_in(title, src, 1.0):  # a title must be the CV's own words, not the model's upgrade
            unchecked.append(f"job title at {j['company'].strip()}")
            title = ""
        jobs.append({"company": j["company"].strip(), "title": title,
                     "location": (j.get("location") or "").strip(), "start": start, "end": end,
                     "highlights": [{"text": h, "tags": []} for h in kept]})
    out["employment"] = jobs
    out["projects"] = [{"name": p["name"].strip(), "where": "", "summary": (p.get("summary") or "").strip(), "tags": []}
                       for p in raw.get("projects") or []
                       if isinstance(p, dict) and p.get("name") and found_in(p["name"], src)
                       and found_in(p.get("summary") or p["name"], src, 0.7)]
    out["education"] = []
    for e in raw.get("education") or []:
        if not isinstance(e, dict) or not found_in(e.get("degree", ""), src):
            continue
        row = {k: (e.get(k) or "").strip() for k in ("degree", "institution", "years")}
        for k in ("institution", "years"):
            if row[k] and not found_in(row[k], src):
                unchecked.append(f"{k} for {row['degree']}")
                row[k] = ""
        out["education"].append(row)
    skills = [s.strip() for s in raw.get("skills") or [] if isinstance(s, str) and s.strip()]
    out["skills"] = [s for s in skills if found_in(s, src, 1.0)]
    for k in ("certifications", "languages"):
        out[k] = [s.strip() for s in raw.get(k) or [] if isinstance(s, str) and s.strip() and found_in(s, src)]
    notes = ["Experience lines were read by the local AI. Each kept line was found in your CV text, but check the wording, "
             "titles and dates before saving."]
    if unchecked:
        notes.append("Left blank because your CV doesn't show them as the AI read them: " + ", ".join(unchecked) + ".")
    if dropped:
        notes.append(f"{dropped} line(s) the AI returned weren't in your CV, so they were left out.")
    listed = len(DATE_RANGE.findall(text))
    if listed > len(jobs):
        notes.append(f"Your CV seems to list {listed} jobs but only {len(jobs)} {'was' if len(jobs) == 1 else 'were'} read: "
                     "add the missing one(s) with "
                     "\"+ Add a job\" under Experience.")
    if any(not j["start"] for j in jobs):
        notes.append("Some start dates couldn't be read: fill them in (YYYY-MM).")
    return out, notes


def build_draft(current: dict, text: str) -> tuple[dict, list[str]]:
    """A new profile from the CV text, keeping the current profile's preferences and answers."""
    extra, notes = ai_fields(text)
    if not extra.get("summary"):  # the AI reads jobs and skills; the CV's own summary is copied as written
        extra["summary"] = rule_fields(text)[0].get("summary", "")
    return merge_fields(current, basic_fields(text), extra), notes


def merge_fields(current: dict, basic: dict, extra: dict) -> dict:
    """The current profile with what was read (from a CV, or LinkedIn's export: app/linkedin_export.py)."""
    p = copy.deepcopy(current)
    name = extra.get("name") or basic["name"] or p.get("name", "")
    p["name"] = name.title() if name.isupper() else name
    if extra.get("current_designation"):
        p["current_designation"] = extra["current_designation"]
    elif extra.get("employment") and extra["employment"][0]["title"]:
        p["current_designation"] = extra["employment"][0]["title"]
    contact = p.setdefault("contact", {})
    for k in ("email", "phone", "linkedin", "github", "portfolio"):
        if basic[k]:
            contact[k] = basic[k]
    if extra.get("location"):
        contact["location"] = extra["location"]
    if extra.get("summary") and not (p.get("summary") or "").strip():
        p["summary"] = extra["summary"]  # the CV's own summary, word for word
    if extra.get("employment"):
        p["employment"] = extra["employment"]
    for k in ("projects", "education", "certifications", "languages"):
        if extra.get(k):
            p[k] = extra[k]
    if extra.get("skills"):
        known = _find_skills(" ".join(extra["skills"]))
        skills = p.setdefault("skills", {})
        skills["technical"] = [s for s in extra["skills"] if s.lower() in known] or extra["skills"]
        skills["functional"] = [s for s in extra["skills"] if s not in skills["technical"]]
        skills.setdefault("tools", [])
        skills.setdefault("partial", [])
    return p


def save_draft(profile: dict, notes: list[str]) -> None:
    DRAFT_PATH.write_text(json.dumps({"profile": profile, "notes": notes}, indent=2, ensure_ascii=False), encoding="utf-8")


def load_draft() -> dict | None:
    if not DRAFT_PATH.exists():
        return None
    try:
        return json.loads(DRAFT_PATH.read_text(encoding="utf-8"))
    except ValueError:
        return None


def discard_draft() -> None:
    DRAFT_PATH.unlink(missing_ok=True)
