"""Two checks on a finished CV.

What the ATS sees: hiring systems read the PDF as plain text. We read it the same way (pdftotext, reading
order) and check that your name, email, phone and the usual section headings come through.

Overused phrases: words recruiters skim past. The checker only points them out; it never rewrites, since
the fix is a fact from your own work, which only you can supply.
"""
import json
import re
import subprocess
from pathlib import Path

HEADINGS = {"Experience": r"\b(experience|employment|work history)\b", "Education": r"\beducation\b",
            "Skills": r"\b(skills|technical skills|core competencies)\b"}
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
PHONE = re.compile(r"(\+?\d[\d\s-]{8,}\d)")
ODD = re.compile(r"[ﬀ-ﬆ�●]")  # ligatures, replacement marks, private-use bullets

CLICHES = [
    (r"results[- ]driven|results[- ]oriented", "Show a result instead: what changed because of your work."),
    (r"hard[- ]working|hardworking", "Everyone says it. A delivered project shows it."),
    (r"team player", "Name who you worked with and what you built together."),
    (r"detail[- ]oriented", "Point to work where accuracy mattered."),
    (r"self[- ]starter|self[- ]motivated|go[- ]getter", "Mention something you started without being asked."),
    (r"passionate about", "Show it with a project or what you learned on your own."),
    (r"dynamic|synergy|think outside the box|go the extra mile", "Empty buzzword; cut it."),
    (r"proven track record", "Let the lines below prove it; drop the phrase."),
    (r"responsible for", "Start with what you did: Built, Fixed, Set up, Migrated…"),
    (r"worked on", "Say what you did on it: built, fixed, configured, tested…"),
    (r"excellent communication skills|good communication skills", "Show it: clients you supported, demos or training you gave."),
    (r"seeking a challenging|looking for a challenging", "Old-style objective; a short summary of what you do works better."),
    (r"\betc\.?(?=\W|$)", "List the important items and stop; 'etc.' reads as filler."),
    (r"\bvarious\b", "Name them, or cut the word."),
]


def pdf_text(path: Path) -> str:
    try:
        out = subprocess.run(["pdftotext", "-enc", "UTF-8", str(path), "-"], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.stdout if out.returncode == 0 else ""


def ats_check(text: str, profile: dict) -> dict:
    """Checks on the text a hiring system would read: [{ok, text}], plus the text itself."""
    checks = []
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    if len(text.split()) < 80:
        return {"text": text, "checks": [{"ok": False, "text": "Almost no text could be read. The PDF may be an image; "
                                                               "hiring systems would see an empty CV."}]}
    name = profile.get("name", "")
    checks.append({"ok": bool(name) and any(name.lower() in l.lower() for l in lines[:3]),
                   "text": "Your name is at the top." if name else "Add your name to your profile."})
    want_email = (profile.get("contact") or {}).get("email", "").lower()
    found = [m.group(0).lower() for m in EMAIL.finditer(text)]
    ok = want_email in found if want_email else bool(found)
    if not found:
        msg = "No email address could be read."
    elif ok:
        msg = f"Email reads as {want_email or found[0]}."
    else:
        msg = f"Email reads as {found[0]}, not the one in your profile ({want_email})."
    checks.append({"ok": ok, "text": msg})
    phone = PHONE.search(text)
    checks.append({"ok": bool(phone), "text": f"Phone reads as {phone.group(0).strip()}." if phone else "No phone number could be read."})
    for label, rx in HEADINGS.items():
        ok = any(re.fullmatch(rf"\W*{rx}\W*", l, re.I) or (len(l) < 40 and re.search(rx, l, re.I)) for l in lines)
        checks.append({"ok": ok, "text": f"'{label}' section found." if ok else f"No '{label}' heading found; systems file text under headings."})
    problems = read_back(text, profile)
    checks.append({"ok": not problems, "text": "Read back the way a hiring system does: every job, its title, company and "
                   "dates, the skills and the education come back out." if not problems else
                   "Read back the way a hiring system does: " + " ".join(problems)})
    odd = ODD.findall(text)
    shown = " ".join(dict.fromkeys(f"U+{ord(c):04X}" for c in odd))
    checks.append({"ok": not odd, "text": "No unreadable characters." if not odd else
                   f"{len(odd)} character(s) come out garbled ({shown}): fancy bullets or joined letters. "
                   "Recreate the CV in Elakku to fix it."})
    return {"text": text, "checks": checks}


def read_back(text: str, profile: dict) -> list[str]:
    """What a hiring system would get wrong when it reads this CV text into fields, the way Elakku reads an uploaded
    CV: each job's title, company and start date, the skills and the education must come back out. [] when all do."""
    from .cvimport import rule_fields
    from .dedup import norm_company
    got, _ = rule_fields(text)
    problems = []
    for job in profile.get("employment") or []:
        company = norm_company(job.get("company") or "")
        match = next((j for j in got["employment"] if company and (company in norm_company(j["company"])
                                                                    or norm_company(j["company"]) in company)), None)
        if not match:
            problems.append(f"{job.get('company')}: the job doesn't come back as a job (title, company and dates together).")
        elif job.get("start") and match["start"] != job["start"]:
            problems.append(f"{job.get('company')}: its start date doesn't come back as {job['start']}.")
        elif (job.get("title") or "").lower() not in (match["title"] or "").lower():
            problems.append(f"{job.get('company')}: the title comes back as '{match['title'] or 'nothing'}'.")
    if (profile.get("skills") or {}).get("technical") and len(got["skills"]) < 3:
        problems.append("The skills don't come back as a list under a Skills heading.")
    if profile.get("education") and not got["education"]:
        problems.append("The education doesn't come back under an Education heading.")
    return problems


def cliches(text: str) -> list[dict]:
    """Overused phrases found, each with the line it's in and a tip."""
    found = []
    for rx, tip in CLICHES:
        for line in text.splitlines():
            m = re.search(rx, line, re.I)
            if m:
                found.append({"phrase": m.group(0), "line": line.strip()[:160], "tip": tip})
                break
    return found


LONG_LINE = 28      # words: a line past this wraps to a third line and gets skimmed past
LONG_SUMMARY = 75   # words: about five lines; recruiters read three or four


def recruiter(v, profile: dict) -> dict | None:
    """A recruiter's quick read of one CV, on the review screens and in Telegram: {"items": [{ok, text, fix}],
    "passed", "total", "numbers": (with, of), "ask": lines still to ask a number for}. fix: (label, link) or None.
    None for an old CV without an editable document."""
    if not getattr(v, "doc_json", None):
        return None
    from . import cvdoc, sharpen
    from .packages import output_path
    doc = json.loads(v.doc_json)
    full = cvdoc.view(doc, 2)
    files = json.loads(v.files_json or "{}")
    pkg = json.loads(v.package_json or "{}")
    edit = ("Change it", f"/cv/{v.id}/edit")
    items = []
    pdf = files.get("cv_1page_pdf")
    path = output_path(pdf) if pdf else None
    if path and path.is_file():
        bad = [c["text"] for c in ats_check(pdf_text(path), profile)["checks"] if not c["ok"]]
        items.append({"ok": not bad, "fix": None if not bad else ("Line-by-line check", f"/cv/{v.id}"),
                      "text": "Hiring systems read your name, contact details, headings and every job correctly." if not bad
                      else f"Hiring systems would misread {len(bad)} thing{'s' if len(bad) > 1 else ''}: {bad[0]}"})
    one = ((pkg.get("formats") or {}).get("1") or {}).get("actual_pages")
    if one:
        items.append({"ok": one <= 1, "fix": None if one <= 1 else ("Fit it to one page", f"/cv/{v.id}/edit?pages=1"),
                      "text": "The 1-page CV fits on one page (job sites show recruiters the first page)." if one <= 1
                      else f"The 1-page CV runs to {one} pages: job sites show recruiters only the first."})
    bullets = [b for s in full["sections"] if s["key"] == "experience" for job in s["items"] for b in job["bullets"]]
    have = sum(1 for b in bullets if sharpen.measured(b))
    ask = len(sharpen.lacking(profile))
    if bullets:
        ok = have * 2 >= len(bullets)
        items.append({"ok": ok, "fix": ("Add your numbers", "/profile/numbers") if ask and not ok else None,
                      "text": f"{have} of {len(bullets)} lines show a number (people, records, time saved)."
                      + ("" if ok else " Recruiters look for numbers first." if ask else " You skipped the rest: fine if there's none.")})
    long = [b for b in bullets if len(b.split()) > LONG_LINE]
    items.append({"ok": not long, "fix": edit if long else None,
                  "text": "Every line is short enough to take in at a glance." if not long else
                  f"{len(long)} line{'s run' if len(long) > 1 else ' runs'} past {LONG_LINE} words: “{long[0][:70]}…”"})
    summary = next((s.get("text", "") for s in full["sections"] if s["key"] == "summary"), "")
    words = len(summary.split())
    if words:
        items.append({"ok": words <= LONG_SUMMARY, "fix": None if words <= LONG_SUMMARY else edit,
                      "text": f"The summary is {words} words: quick to read." if words <= LONG_SUMMARY
                      else f"The summary is {words} words; recruiters read three or four lines (about 60 words)."})
    found = cliches(cvdoc.plain_text_view(full))
    items.append({"ok": not found, "fix": edit if found else None,
                  "text": "No overused phrases." if not found else f"Overused phrase “{found[0]['phrase']}”: {found[0]['tip']}"})
    return {"items": items, "passed": sum(1 for i in items if i["ok"]), "total": len(items), "numbers": (have, len(bullets)),
            "ask": ask}
