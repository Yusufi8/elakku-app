"""Render CV and letter content to ATS-friendly DOCX, then PDF via LibreOffice.

ATS rules followed: one column, no tables or text boxes, standard section
headings, real text (no images), a common font.
"""
import re
import shutil
import subprocess
from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

from .config import DATA_DIR, log
from .resume import CVContent, TailorMeta

FONT = "Calibri"
ACCENT = RGBColor(0x1F, 0x3A, 0x68)
LO_PROFILE = DATA_DIR / "lo-profile"


def _base_doc(size: float) -> Document:
    doc = Document()
    sec = doc.sections[0]
    sec.page_height, sec.page_width = Cm(29.7), Cm(21.0)  # A4
    sec.top_margin = sec.bottom_margin = Cm(1.4)
    sec.left_margin = sec.right_margin = Cm(1.6)
    style = doc.styles["Normal"]
    style.font.name = FONT
    style.font.size = Pt(size)
    style.element.rPr.rFonts.set(qn("w:eastAsia"), FONT)
    pf = style.paragraph_format
    pf.space_before, pf.space_after, pf.line_spacing = Pt(0), Pt(2), 1.05
    return doc


def _rule(paragraph) -> None:
    """Thin line under a section heading (a paragraph border, not a table)."""
    p_pr = paragraph._p.get_or_add_pPr()
    borders = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    for k, v in (("w:val", "single"), ("w:sz", "6"), ("w:space", "1"), ("w:color", "1F3A68")):
        bottom.set(qn(k), v)
    borders.append(bottom)
    p_pr.append(borders)


def _heading(doc, text: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(7)
    p.paragraph_format.space_after = Pt(3)
    r = p.add_run(text.upper())
    r.bold, r.font.size, r.font.color.rgb = True, Pt(11), ACCENT
    _rule(p)


def _bullet(doc, text: str, bold_lead: str = "") -> None:
    p = doc.add_paragraph(style="List Bullet")
    p.paragraph_format.space_after = Pt(1)
    if bold_lead:
        p.add_run(bold_lead).bold = True
    p.add_run(text)


def render_cv_docx(cv: CVContent, path: Path, compact: bool) -> None:
    doc = _base_doc(9.8 if compact else 10.5)
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(cv.name.upper())
    r.bold, r.font.size, r.font.color.rgb = True, Pt(18), ACCENT
    for line, bold in ((cv.headline.upper(), True), (cv.contact_line, False), (cv.links_line, False)):
        if line:
            q = doc.add_paragraph()
            q.alignment = WD_ALIGN_PARAGRAPH.CENTER
            q.add_run(line).bold = bold

    _heading(doc, "Professional Summary")
    doc.add_paragraph(cv.summary)

    _heading(doc, "Skills")
    for group, items in cv.skills:
        q = doc.add_paragraph()
        q.add_run(f"{group}: ").bold = True
        q.add_run(", ".join(items))

    _heading(doc, "Professional Experience")
    for job in cv.experience:
        q = doc.add_paragraph()
        q.paragraph_format.space_before = Pt(4)
        q.add_run(job["title"]).bold = True
        q.add_run(f" | {job['company']}" + (f" | {job['location']}" if job["location"] else "") + f" | {job['dates']}")
        for b in job["bullets"]:
            _bullet(doc, b)

    if cv.projects:
        _heading(doc, "Selected Projects")
        for pr in cv.projects:
            _bullet(doc, (f" ({pr['where']})" if pr.get("where") else "") + f": {pr['summary']}", bold_lead=pr["name"])

    _heading(doc, "Education")
    for e in cv.education:
        q = doc.add_paragraph()
        q.add_run(e["degree"]).bold = True
        q.add_run(f", {e['institution']} | {e['years']}")

    if cv.certifications:
        _heading(doc, "Certifications")
        doc.add_paragraph(" | ".join(cv.certifications))
    if cv.languages:
        _heading(doc, "Languages")
        doc.add_paragraph(" | ".join(cv.languages))
    doc.save(path)


def render_doc_docx(view: dict, path: Path, compact: bool) -> None:
    """Editable Word copy of an edited CV document (cvdoc.view output). Same text and order as the PDF."""
    doc = _base_doc(9.8 if compact else 10.5)
    h = view["header"]
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r = p.add_run(h["name"].upper())
    r.bold, r.font.size, r.font.color.rgb = True, Pt(18), ACCENT
    for line, bold in ((h.get("headline", "").upper(), True), (h.get("contact", ""), False), (h.get("links", ""), False)):
        if line:
            q = doc.add_paragraph()
            q.alignment = WD_ALIGN_PARAGRAPH.CENTER
            q.add_run(line).bold = bold
    for s in view["sections"]:
        _heading(doc, s["title"])
        if s["key"] == "summary":
            doc.add_paragraph(s["text"])
        elif s["key"] == "skills":
            for g in s["groups"]:
                q = doc.add_paragraph()
                q.add_run(f"{g['name']}: ").bold = True
                q.add_run(", ".join(g["items"]))
        elif s["key"] == "experience":
            for j in s["items"]:
                q = doc.add_paragraph()
                q.paragraph_format.space_before = Pt(4)
                q.add_run(j["title"]).bold = True
                q.add_run(f" | {j['company']}" + (f" | {j['location']}" if j["location"] else "") + f" | {j['dates']}")
                for b in j["bullets"]:
                    _bullet(doc, b)
        elif s["key"] == "projects":
            for pr in s["items"]:
                _bullet(doc, (f" ({pr['where']})" if pr.get("where") else "") + f": {pr['summary']}", bold_lead=pr["name"])
        elif s["key"] == "education":
            for e in s["items"]:
                q = doc.add_paragraph()
                q.add_run(e["degree"]).bold = True
                q.add_run(f", {e['institution']} | {e['years']}")
        else:
            doc.add_paragraph(" | ".join(s.get("items", [])))
    doc.save(path)


def render_letter_docx(name: str, contact_line: str, body: str, path: Path) -> None:
    doc = _base_doc(11)
    p = doc.add_paragraph()
    r = p.add_run(name)
    r.bold, r.font.size, r.font.color.rgb = True, Pt(16), ACCENT
    doc.add_paragraph(contact_line)
    doc.add_paragraph()
    for para in body.strip().split("\n\n"):
        q = doc.add_paragraph(para.strip())
        q.paragraph_format.space_after = Pt(8)
    doc.save(path)


def to_pdf(docx_path: Path) -> Path | None:
    """Convert with headless LibreOffice. Returns the PDF path, or None when LibreOffice is missing/failed."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        log.warning("LibreOffice not found; PDF skipped for %s", docx_path)
        return None
    LO_PROFILE.mkdir(parents=True, exist_ok=True)
    cmd = [soffice, f"-env:UserInstallation=file://{LO_PROFILE}", "--headless", "--convert-to", "pdf",
           "--outdir", str(docx_path.parent), str(docx_path)]
    try:
        subprocess.run(cmd, check=True, capture_output=True, timeout=120)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
        log.error("PDF conversion failed for %s: %s", docx_path, e)
        return None
    pdf = docx_path.with_suffix(".pdf")
    return pdf if pdf.exists() else None


def page_count(pdf: Path) -> int | None:
    try:
        out = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True, timeout=30).stdout
        m = re.search(r"^Pages:\s+(\d+)", out, re.M)
        return int(m.group(1)) if m else None
    except (OSError, subprocess.TimeoutExpired):
        return None


def _trim_one(cv: CVContent, meta: TailorMeta) -> bool:
    """Remove the least important remaining item. False when nothing sensible is left to cut."""
    longest = max(cv.experience, key=lambda j: len(j["bullets"]))
    if len(longest["bullets"]) > 2:
        meta.omitted.append({"item": longest["bullets"].pop(), "why": "one-page fit"})
        return True
    if cv.projects:
        meta.omitted.append({"item": f"Project: {cv.projects.pop()['name']}", "why": "one-page fit"})
        return True
    if cv.languages:
        meta.omitted.append({"item": "Languages", "why": "one-page fit"})
        cv.languages = []
        return True
    return False


def render_cv(cv: CVContent, meta: TailorMeta, docx_path: Path) -> tuple[Path | None, int | None]:
    """Write DOCX + PDF. For one-page CVs, trims and re-renders until it fits."""
    for _ in range(8):
        render_cv_docx(cv, docx_path, compact=meta.pages == 1)
        pdf = to_pdf(docx_path)
        pages = page_count(pdf) if pdf else None
        if meta.pages == 2 or pages is None or pages <= 1:
            if meta.pages == 2 and pages and pages > 2:
                meta.concerns.append(f"The two-page CV runs to {pages} pages.")
            return pdf, pages
        if not _trim_one(cv, meta):
            meta.concerns.append(f"Could not fit on one page ({pages} pages).")
            return pdf, pages
    return pdf, pages
