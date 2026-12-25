"""Your CV as pictures, so a phone shows it right in the chat: no download, no PDF app. Each page of the PDF becomes a
JPEG (pypdfium2: the PDF engine Chrome uses, free, a small wheel for Windows, macOS and Linux). Made once per PDF and
kept next to it ("…-cv-2page.p1.jpg"), so a second look costs nothing.

The name a recruiter sees on the file is yours and the job's: "Asha Rao - Senior Odoo Developer.pdf" (send_name).
"""
import re
from pathlib import Path

from .config import log

LONG_SIDE = 1600  # pixels: sharp enough to read when zoomed; Telegram keeps photos up to 2560 on the long side
MAX_PAGES = 3


def pages(pdf: Path) -> list[Path]:
    """The PDF's pages as JPEGs (made the first time), or [] when they can't be made (no pypdfium2, a damaged file)."""
    pdf = Path(pdf)
    if not pdf.is_file():
        return []
    made = sorted(pdf.parent.glob(f"{pdf.stem}.p*.jpg"))
    if made and all(p.stat().st_mtime >= pdf.stat().st_mtime for p in made):
        return made[:MAX_PAGES]
    try:
        import pypdfium2 as pdfium
    except ImportError:
        return []
    for old in made:
        old.unlink(missing_ok=True)
    out = []
    try:
        doc = pdfium.PdfDocument(str(pdf))
        try:
            for i in range(min(len(doc), MAX_PAGES)):
                page = doc[i]
                w, h = page.get_size()
                image = page.render(scale=LONG_SIDE / max(w, h)).to_pil().convert("RGB")
                path = pdf.parent / f"{pdf.stem}.p{i + 1}.jpg"
                image.save(path, "JPEG", quality=85, optimize=True)
                out.append(path)
        finally:
            doc.close()
    except Exception as e:  # a damaged PDF: the chat falls back to sending the file
        log.warning("CV pictures for %s failed: %s", pdf.name, e)
        return []
    return out


def send_name(person: str, job_title: str, ext: str = ".pdf", what: str = "") -> str:
    """The file name an employer sees: your name and the job's title as the post writes it ("Asha Rao - Senior Odoo
    Techno-Functional Consultant.pdf"; a cover letter adds " - Cover letter"). Only "(M/F)", "[Remote]" and a trailing
    " - Chennai" are left out. Only letters, digits, spaces and a few safe marks, so it works in every email app, form
    and file system."""
    from .resume import NOISE
    role = re.sub(r"\s+", " ", NOISE.sub("", job_title or "")).strip() or (job_title or "")
    parts = [_safe(person), _safe(role)[:80], what]
    return " - ".join(p for p in parts if p) + ext


def _safe(text: str) -> str:
    text = re.sub(r"[^\w .&+()-]", " ", text or "", flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip(" .-")


class Named:
    """A file sent under another name: an email attachment or a form upload called "Asha Rao - Odoo Developer -
    CV.pdf" while the file on disk keeps its own name. Has what the senders use: .name, .read_bytes(), .path."""

    def __init__(self, path, name: str):
        self.path, self.name = Path(path), name

    def read_bytes(self) -> bytes:
        return self.path.read_bytes()

    def is_file(self) -> bool:
        return self.path.is_file()

    def __repr__(self):
        return f"Named({self.path.name!r} as {self.name!r})"


def named_cv(path, profile: dict, job) -> "Named | None":
    return Named(path, send_name(profile.get("name") or "", job.title)) if path else None
