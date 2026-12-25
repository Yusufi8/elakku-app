"""The editable CV document: one JSON per package version, rendered in three styles.

The document is built from the master profile (resume.build_cv), then belongs to
you: edit any text, reorder or hide sections, bullets and projects, choose the
style. Each bullet and project has "onepage": whether it appears on the 1-page CV.
The same HTML is the live preview in the app and the PDF (rendered with WeasyPrint),
so what you see is exactly what you send.
"""
import copy
import json
import re
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .config import ROOT
from .resume import CVContent

STYLES = {
    "modern": {"label": "Modern", "note": "Clean single column, accent colour, tidy skill rows"},
    "classic": {"label": "Classic", "note": "Centred header, serif type, traditional and formal"},
    "compact": {"label": "Compact", "note": "Denser layout that fits more on one page"},
}
ACCENTS = {"Navy": "#1f3a68", "Teal": "#0f6e6e", "Burgundy": "#7a2335", "Charcoal": "#333a44", "Green": "#2f6b3b"}
SECTION_TITLES = {"summary": "Professional Summary", "skills": "Skills", "experience": "Professional Experience",
                  "projects": "Selected Projects", "education": "Education", "certifications": "Certifications",
                  "languages": "Languages"}
FONT_DIR = ROOT / "app" / "static" / "fonts"

_env = Environment(loader=FileSystemLoader(ROOT / "app" / "templates" / "cv"), autoescape=select_autoescape(["html"]))


def from_content(two: CVContent, one: CVContent, style: str = "modern") -> dict:
    """Build the document from the 2-page CV, marking what the 1-page CV keeps."""
    one_bullets = {b for job in one.experience for b in job["bullets"]}
    one_projects = {p["name"] for p in one.projects}
    one_skills = {(g, i) for g, items in one.skills for i in items}
    return {
        "style": style if style in STYLES else "modern",
        "accent": ACCENTS["Navy"],
        "header": {"name": two.name, "headline": two.headline, "contact": two.contact_line, "links": two.links_line},
        "sections": [
            {"key": "summary", "title": SECTION_TITLES["summary"], "visible": True, "text": two.summary},
            {"key": "skills", "title": SECTION_TITLES["skills"], "visible": True,
             "groups": [{"name": g, "items": [{"text": i, "onepage": (g, i) in one_skills} for i in items]} for g, items in two.skills]},
            {"key": "experience", "title": SECTION_TITLES["experience"], "visible": True,
             "items": [{"title": j["title"], "company": j["company"], "location": j["location"], "dates": j["dates"],
                        "bullets": [{"text": b, "visible": True, "onepage": b in one_bullets} for b in j["bullets"]]}
                       for j in two.experience]},
            {"key": "projects", "title": SECTION_TITLES["projects"], "visible": True,
             "items": [{"name": p["name"], "where": p["where"], "summary": p["summary"], "visible": True,
                        "onepage": p["name"] in one_projects} for p in two.projects]},
            {"key": "education", "title": SECTION_TITLES["education"], "visible": True,
             "items": [{"degree": e["degree"], "institution": e["institution"], "years": e["years"]} for e in two.education]},
            {"key": "certifications", "title": SECTION_TITLES["certifications"], "visible": bool(two.certifications),
             "onepage": False, "items": list(two.certifications)},
            {"key": "languages", "title": SECTION_TITLES["languages"], "visible": bool(two.languages),
             "items": list(two.languages)},
        ],
    }


def view(doc: dict, pages: int) -> dict:
    """What actually prints for the 1-page or 2-page CV."""
    d = copy.deepcopy(doc)
    out = []
    for s in d["sections"]:
        if not s.get("visible", True) or (pages == 1 and s.get("onepage") is False):
            continue
        if s["key"] == "skills":
            s["groups"] = [{"name": g["name"], "items": [i["text"] for i in g["items"] if pages == 2 or i.get("onepage", True)]}
                           for g in s["groups"]]
            s["groups"] = [g for g in s["groups"] if g["items"]]
        elif s["key"] == "experience":
            for job in s["items"]:
                job["bullets"] = [b["text"] for b in job["bullets"]
                                  if b.get("visible", True) and (pages == 2 or b.get("onepage", True)) and b["text"].strip()]
        elif s["key"] == "projects":
            s["items"] = [p for p in s["items"] if p.get("visible", True) and (pages == 2 or p.get("onepage", True))]
            if not s["items"]:
                continue
        out.append(s)
    d["sections"] = out
    d["pages"] = pages
    return d


def render_html(doc: dict, pages: int, for_print: bool = False) -> str:
    style = doc.get("style", "modern") if doc.get("style") in STYLES else "modern"
    return _env.get_template(f"{style}.html").render(cv=view(doc, pages), accent=doc.get("accent", ACCENTS["Navy"]),
                                                     font_dir=FONT_DIR.as_uri(), for_print=for_print, pages=pages)


def _weasyprint():
    """WeasyPrint, or None where its system library (Pango) is missing: Windows and macOS out of the box."""
    try:
        from weasyprint import HTML
        return HTML
    except (OSError, ImportError):
        return None


def _chromium_pdf(html: str, path: Path) -> int:
    """The same page printed to PDF by the background browser (Playwright's Chromium; `python start.py forms`, which
    the double-click launchers add by themselves on Windows and macOS). Returns the number of pages."""
    import tempfile
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        raise RuntimeError("Making PDFs on this computer needs one more part: run `python start.py forms` once "
                           "(or start Elakku with the double-click launcher), then try again.")
    with tempfile.TemporaryDirectory() as tmp:
        page_file = Path(tmp) / "cv.html"
        page_file.write_text(html, encoding="utf-8")
        with sync_playwright() as p:
            browser = p.chromium.launch()
            try:
                page = browser.new_page()
                page.goto(page_file.as_uri(), wait_until="load")
                page.pdf(path=str(path), print_background=True, prefer_css_page_size=True, format="A4")
            finally:
                browser.close()
    import pypdfium2
    pdf = pypdfium2.PdfDocument(str(path))
    try:
        return len(pdf)
    finally:
        pdf.close()


def page_count(doc: dict, pages: int) -> int:
    HTML = _weasyprint()
    html = render_html(doc, pages, for_print=True)
    if HTML:
        return len(HTML(string=html, base_url=str(ROOT)).render().pages)
    import tempfile
    with tempfile.TemporaryDirectory() as tmp:
        return _chromium_pdf(html, Path(tmp) / "count.pdf")


def write_pdf(doc: dict, pages: int, path: Path) -> int:
    """Render to PDF; returns the number of pages."""
    HTML = _weasyprint()
    html = render_html(doc, pages, for_print=True)
    if not HTML:
        return _chromium_pdf(html, path)
    document = HTML(string=html, base_url=str(ROOT)).render()
    document.write_pdf(path)
    return len(document.pages)


def fit_one_page(doc: dict) -> list[str]:
    """Take the least important items off the 1-page CV until it fits. Returns what was removed."""
    removed = []
    for _ in range(20):
        if page_count(doc, 1) <= 1:
            break
        exp = next((s for s in doc["sections"] if s["key"] == "experience"), None)
        proj = next((s for s in doc["sections"] if s["key"] == "projects"), None)
        on = lambda bs: [b for b in bs if b.get("visible", True) and b.get("onepage", True)]
        longest = max(exp["items"], key=lambda j: len(on(j["bullets"]))) if exp and exp["items"] else None
        if longest and len(on(longest["bullets"])) > 2:
            b = on(longest["bullets"])[-1]
            b["onepage"] = False
            removed.append(b["text"])
        elif proj and any(p.get("onepage", True) for p in proj["items"]):
            p = [p for p in proj["items"] if p.get("onepage", True)][-1]
            p["onepage"] = False
            removed.append(f"Project: {p['name']}")
        else:
            break
    return removed


def letter_source(doc: dict):
    """What letters and emails quote from a CV document, as printed (so edits reach them): the jobs with their
    bullets, and the contact line."""
    from types import SimpleNamespace
    v = view(doc, 2)
    jobs = next((s["items"] for s in v["sections"] if s["key"] == "experience"), [])
    return SimpleNamespace(experience=[{"title": j["title"], "company": j["company"], "bullets": j["bullets"]} for j in jobs],
                           contact_line=v["header"].get("contact", ""))


def plain_text(doc: dict) -> str:
    return plain_text_view(view(doc, 2))


def plain_text_view(v: dict) -> str:
    parts = [v["header"]["name"], v["header"]["headline"]]
    for s in v["sections"]:
        if s["key"] == "summary":
            parts.append(s["text"])
        elif s["key"] == "skills":
            parts += [", ".join(g["items"]) for g in s["groups"]]
        elif s["key"] == "experience":
            for j in s["items"]:
                parts += [j["title"], j["company"], *j["bullets"]]
        elif s["key"] == "projects":
            parts += [f"{p['name']} {p['summary']}" for p in s["items"]]
        elif s["key"] == "education":
            parts += [f"{e['degree']} {e['institution']}" for e in s["items"]]
        else:
            parts += s.get("items", [])
    return "\n".join(parts)


def keyword_match(doc: dict, pages: int, job_text: str, profile: dict) -> dict:
    """How many of the job's skills this CV version mentions, as job portals' keyword scans count them.
    Missing ones are split: skills your profile has (add them truthfully) and skills it doesn't (never add)."""
    from .extract import _find_skills, _find_skills_ordered
    from .fields import vocabulary
    vocab = vocabulary(profile)
    wanted = _find_skills_ordered(job_text or "", vocab)
    if not wanted:
        return {"score": None, "found": [], "add": [], "lack": []}
    view_text = plain_text_view(view(doc, pages))
    on_cv = _find_skills(view_text, vocab)
    owned = _find_skills(json.dumps(profile, ensure_ascii=False), vocab)
    found = [k for k in wanted if k in on_cv]
    missing = [k for k in wanted if k not in on_cv]
    return {"score": round(100 * len(found) / len(wanted)), "found": found,
            "add": [k for k in missing if k in owned], "lack": [k for k in missing if k not in owned]}


def apply_form(doc: dict, form: dict) -> dict:
    """Update the document from the editor form (flat field names like 'exp.0.bullet.2.text')."""
    d = copy.deepcopy(doc)
    get = lambda k, default="": form.get(k, default)
    d["style"] = get("style", d["style"]) if get("style", d["style"]) in STYLES else d["style"]
    d["accent"] = get("accent", d.get("accent")) if re.match(r"^#[0-9a-fA-F]{6}$", get("accent", "")) else d.get("accent")
    for k in ("name", "headline", "contact", "links"):
        d["header"][k] = get(f"header.{k}", d["header"][k]).strip()
    for si, s in enumerate(d["sections"]):
        s["title"] = get(f"s.{si}.title", s["title"]).strip() or s["title"]
        s["visible"] = get(f"s.{si}.visible") == "on"
        if s["key"] == "summary":
            s["text"] = get(f"s.{si}.text", s["text"]).strip()
        elif s["key"] == "skills":
            for gi, g in enumerate(s["groups"]):
                g["name"] = get(f"s.{si}.g.{gi}.name", g["name"]).strip()
                raw = get(f"s.{si}.g.{gi}.items", ", ".join(i["text"] for i in g["items"]))
                keep_one = {i["text"]: i.get("onepage", True) for i in g["items"]}
                g["items"] = [{"text": t.strip(), "onepage": keep_one.get(t.strip(), True)} for t in raw.split(",") if t.strip()]
        elif s["key"] == "experience":
            for ji, job in enumerate(s["items"]):
                for f in ("title", "company", "location", "dates"):
                    job[f] = get(f"s.{si}.j.{ji}.{f}", job[f]).strip()
                bullets = []
                for bi, b in enumerate(job["bullets"]):
                    text = get(f"s.{si}.j.{ji}.b.{bi}.text", b["text"]).strip()
                    if get(f"s.{si}.j.{ji}.b.{bi}.delete") == "on" or not text:
                        continue
                    bullets.append({"text": text, "visible": get(f"s.{si}.j.{ji}.b.{bi}.visible") == "on",
                                    "onepage": get(f"s.{si}.j.{ji}.b.{bi}.onepage") == "on"})
                new = get(f"s.{si}.j.{ji}.new").strip()
                if new:
                    bullets.append({"text": new, "visible": True, "onepage": True})
                job["bullets"] = bullets
        elif s["key"] == "projects":
            items = []
            for pi, p in enumerate(s["items"]):
                if get(f"s.{si}.p.{pi}.delete") == "on":
                    continue
                items.append({"name": get(f"s.{si}.p.{pi}.name", p["name"]).strip(), "where": get(f"s.{si}.p.{pi}.where", p["where"]).strip(),
                              "summary": get(f"s.{si}.p.{pi}.summary", p["summary"]).strip(),
                              "visible": get(f"s.{si}.p.{pi}.visible") == "on", "onepage": get(f"s.{si}.p.{pi}.onepage") == "on"})
            s["items"] = items
        elif s["key"] == "education":
            for ei, e in enumerate(s["items"]):
                for f in ("degree", "institution", "years"):
                    e[f] = get(f"s.{si}.e.{ei}.{f}", e[f]).strip()
        else:
            raw = get(f"s.{si}.items", "\n".join(s.get("items", [])))
            s["items"] = [l.strip() for l in raw.splitlines() if l.strip()]
            if s["key"] == "certifications":
                s["onepage"] = get(f"s.{si}.onepage") == "on"
    order = [k for k in get("order", "").split(",") if k]
    if order and sorted(order) == sorted(s["key"] for s in d["sections"]):
        d["sections"].sort(key=lambda s: order.index(s["key"]))
    return d


def move_section(doc: dict, key: str, step: int) -> dict:
    d = copy.deepcopy(doc)
    keys = [s["key"] for s in d["sections"]]
    i = keys.index(key)
    j = max(0, min(len(keys) - 1, i + step))
    d["sections"][i], d["sections"][j] = d["sections"][j], d["sections"][i]
    return d


def move_bullet(doc: dict, job_index: int, bullet_index: int, step: int) -> dict:
    d = copy.deepcopy(doc)
    exp = next(s for s in d["sections"] if s["key"] == "experience")
    bs = exp["items"][job_index]["bullets"]
    j = max(0, min(len(bs) - 1, bullet_index + step))
    bs[bullet_index], bs[j] = bs[j], bs[bullet_index]
    return d
