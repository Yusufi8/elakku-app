"""Generate, list and review application packages."""
import json
import re
import shutil
from dataclasses import asdict
from pathlib import Path

from sqlalchemy.orm import Session

from .base_cvs import BASE_CVS, bases_for, choose_base
from .fields import vocabulary
from .config import OUTPUT_DIR, ROOT, log
from .db import CVVersion, Job
from . import cvdoc
from .docgen import render_doc_docx, render_letter_docx, to_pdf
from .letters import _why_line, application_answers, cover_letter, outreach
from .profile import load_profile
from .resume import build_cv, keywords_added

from .services import change_status

OUTPUT = OUTPUT_DIR


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40] or "job"


def generate_base_cvs() -> list[dict]:
    """Untailored A/B/C CVs in both formats, in output/base/."""
    profile = load_profile()
    folder = OUTPUT / "base"
    folder.mkdir(parents=True, exist_ok=True)
    made = []
    style = profile.get("cv_style", {})
    for key, base in bases_for(profile).items():
        doc = cvdoc.from_content(build_cv(profile, key, 2)[0], build_cv(profile, key, 1)[0], style.get("style", "modern"))
        if style.get("accent"):
            doc["accent"] = style["accent"]
        cvdoc.fit_one_page(doc)
        files = {}
        pages_out = render_cv_files(doc, folder, f"{_slug(profile['name'])}-{key}", files)
        for pages in (1, 2):
            made.append({"base": base["label"], "pages": pages, "docx": files[f"cv_{pages}page_docx"],
                         "pdf": files[f"cv_{pages}page_pdf"], "actual_pages": pages_out[pages]})
    log.info("Generated %d base CVs", len(made))
    return made


def generate_package(db: Session, job: Job, base_key: str | None = None) -> CVVersion:
    profile = load_profile()
    auto_key, reason = choose_base(job.title, job.location, job.work_arrangement, job.description, profile)
    if not base_key or base_key == "auto":
        base_key = auto_key
    else:
        reason = "Chosen by you."
    version = (job.cv_versions[0].version + 1) if job.cv_versions else 1
    folder = OUTPUT / "jobs" / f"{job.id}-{_slug(job.company)}" / f"v{version}"
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{_slug(profile['name'])}-{_slug(job.company)}"

    files, formats, contents = {}, {}, {}
    for pages in (2, 1):
        cv, meta = build_cv(profile, base_key, pages, job.title, job.description, job.location)
        base_cv, _ = build_cv(profile, base_key, pages)
        meta.base_reason = reason
        meta.keywords_added = keywords_added(cv, base_cv, meta.jd_keywords, vocabulary(profile))
        contents[pages] = cv
        formats[pages] = {"meta": asdict(meta), "tailored": asdict(cv), "base": asdict(base_cv)}
    letter_cv = contents[2]
    doc = cvdoc.from_content(contents[2], contents[1], profile.get("cv_style", {}).get("style", "modern"))
    if profile.get("cv_style", {}).get("accent"):
        doc["accent"] = profile["cv_style"]["accent"]
    removed = cvdoc.fit_one_page(doc)
    formats[1]["meta"]["omitted"] += [{"item": r, "why": "one-page fit"} for r in removed]
    pages_out = render_cv_files(doc, folder, stem, files)
    for n in (1, 2):
        formats[n]["actual_pages"] = pages_out.get(n)

    letter = cover_letter(profile, job, letter_cv)
    render_letter_docx(profile["name"], letter_cv.contact_line, letter, folder / f"{stem}-cover-letter.docx")
    files["cover_docx"] = str((folder / f"{stem}-cover-letter.docx").relative_to(OUTPUT))
    pdf = to_pdf(folder / f"{stem}-cover-letter.docx")
    if pdf:
        files["cover_pdf"] = str(pdf.relative_to(OUTPUT))
    qa = application_answers(profile, job)
    answers, if_asked, auth = qa["answers"], qa["if_asked"], qa["authorization"]
    messages = outreach(profile, job)

    files["application_md"] = str((folder / "application.md").relative_to(OUTPUT))
    package = {"base_key": base_key, "base_reason": reason, "formats": formats, "cover_letter": letter,
               "answers": answers, "if_asked": if_asked, "authorization": auth, "outreach": messages,
               "readback": readback(files, profile)}
    write_notes(folder, job, version, package)
    v = CVVersion(job=job, version=version, base_key=base_key, folder=str(folder.relative_to(OUTPUT)),
                  files_json=json.dumps(files), package_json=json.dumps(package, ensure_ascii=False),
                  doc_json=json.dumps(doc, ensure_ascii=False))
    db.add(v)
    db.flush()
    supersede_older(job.cv_versions, v)
    if job.status in ("Discovered", "Verified", "Shortlisted", "CV Generated", "Awaiting Review", "Approved"):
        change_status(db, job, "CV Generated", f"v{version} generated")
        change_status(db, job, "Awaiting Review", f"v{version} ready for your review")
    db.commit()
    log.info("Generated package v%s for job #%s (%s)", version, job.id, base_key)
    return v


def write_notes(folder: Path, job: Job, version: int, pkg: dict) -> None:
    """application.md (the letter, answers and drafts to copy from) and package.json, as the package is now."""
    if not folder.is_dir():  # its files were cleared away
        return
    auth = pkg.get("authorization") or {}
    base = BASE_CVS.get(pkg.get("base_key"), {}).get("label", pkg.get("base_key", ""))
    md = [f"# Application package: {job.title} at {job.company} (v{version})", "",
          f"Base CV: {base} ({pkg.get('base_reason', '')})", ""]
    if auth:
        md += [f"Work authorization: visa sponsorship {auth.get('sponsorship_required')} ({auth.get('reason')})", ""]
    md += ["## Cover letter", "", pkg.get("cover_letter", ""), "## Application answers", ""]
    md += [f"**{q}**\n{a}\n" for q, a in (pkg.get("answers") or {}).items()]
    md += ["## Only if the form asks", ""] + [f"**{q}**\n{a}\n" for q, a in (pkg.get("if_asked") or {}).items()]
    md += ["## Outreach drafts (never sent automatically)", ""] + [f"**{k}**\n\n{v}\n" for k, v in (pkg.get("outreach") or {}).items()]
    (folder / "application.md").write_text("\n".join(md), encoding="utf-8")
    (folder / "package.json").write_text(json.dumps(pkg, indent=2, ensure_ascii=False), encoding="utf-8")


def render_cv_files(doc: dict, folder: Path, stem: str, files: dict) -> dict:
    """Write the 1-page and 2-page CV as PDF (same HTML as the preview) and editable DOCX.
    Fills `files` with relative paths; returns the real page count of each PDF."""
    pages_out = {}
    for pages in (2, 1):
        pdf = folder / f"{stem}-cv-{pages}page.pdf"
        docx = folder / f"{stem}-cv-{pages}page.docx"
        pages_out[pages] = cvdoc.write_pdf(doc, pages, pdf)
        render_doc_docx(cvdoc.view(doc, pages), docx, compact=pages == 1)
        files[f"cv_{pages}page_pdf"] = str(pdf.relative_to(OUTPUT))
        files[f"cv_{pages}page_docx"] = str(docx.relative_to(OUTPUT))
    return pages_out


def readback(files: dict, profile: dict) -> list[str]:
    """The CV PDFs read back the way a hiring system does (cvcheck.read_back): what wouldn't come out. [] when fine."""
    from .cvcheck import pdf_text, read_back
    problems = []
    for key in ("cv_1page_pdf", "cv_2page_pdf"):
        if files.get(key) and output_path(files[key]).exists():
            problems += [f"{'1' if '1page' in key else '2'}-page CV: {x}" for x in read_back(pdf_text(output_path(files[key])), profile)]
    return problems


def refresh_letter(v: CVVersion, profile: dict | None = None) -> bool:
    """Rebuild the cover letter from the CV as it is now (its edited bullets), unless you wrote the letter yourself.
    Re-renders the letter files. Returns True when the letter changed."""
    pkg = json.loads(v.package_json)
    if pkg.get("letter_edited") or not v.doc_json:
        return False
    profile = profile or load_profile()
    old = pkg.get("cover_letter") or ""
    if "[ADD:" not in old and _why_line(profile, v.job) not in old:  # that line was rewritten: it's your letter now
        return False
    source = cvdoc.letter_source(json.loads(v.doc_json))
    letter = cover_letter(profile, v.job, source)
    if letter == pkg.get("cover_letter"):
        return False
    pkg["cover_letter"] = letter
    _write_letter(v, pkg, profile, source.contact_line)
    return True


def save_letter(v: CVVersion, text: str, profile: dict | None = None) -> None:
    """Your own wording of the cover letter. It's kept from then on (no longer rebuilt from the CV)."""
    if v.status == "Approved":
        raise ValueError("This version is approved. Edit the CV to make a new version, then change its letter.")
    profile = profile or load_profile()
    pkg = json.loads(v.package_json)
    pkg["cover_letter"], pkg["letter_edited"] = text.strip() + "\n", True
    contact = cvdoc.letter_source(json.loads(v.doc_json)).contact_line if v.doc_json else ""
    _write_letter(v, pkg, profile, contact)
    write_notes(output_path(v.folder), v.job, v.version, pkg)


def _write_letter(v: CVVersion, pkg: dict, profile: dict, contact_line: str) -> None:
    folder = output_path(v.folder)
    files = json.loads(v.files_json)
    docx = output_path(files["cover_docx"]) if files.get("cover_docx") else folder / "cover-letter.docx"
    render_letter_docx(profile["name"], contact_line, pkg["cover_letter"], docx)
    files["cover_docx"] = str(docx.relative_to(OUTPUT))
    pdf = to_pdf(docx)
    if pdf:
        files["cover_pdf"] = str(pdf.relative_to(OUTPUT))
    v.files_json = json.dumps(files)
    v.package_json = json.dumps(pkg, ensure_ascii=False)


def save_edits(db: Session, v: CVVersion, doc: dict) -> CVVersion:
    """Save an edited CV. Approved versions are never changed: editing one creates a new version."""
    if v.status == "Approved":
        folder_old = output_path(v.folder)
        new_version = max(x.version for x in v.job.cv_versions) + 1
        folder = folder_old.parent / f"v{new_version}"
        folder.mkdir(parents=True, exist_ok=True)
        for f in folder_old.iterdir():  # carry over the cover letter and answers
            if "-cv-" not in f.name:
                shutil.copy2(f, folder / f.name)
        files = {k: val.replace(f"/v{v.version}/", f"/v{new_version}/") for k, val in json.loads(v.files_json).items()}
        nv = CVVersion(job=v.job, version=new_version, base_key=v.base_key, folder=str(folder.relative_to(OUTPUT)),
                       files_json=json.dumps(files), package_json=v.package_json, status="Awaiting Review",
                       review_note=f"edited from v{v.version}")
        db.add(nv)
        db.flush()
        v = nv
    folder = output_path(v.folder)
    files = json.loads(v.files_json)
    stem = Path(files.get("cv_2page_pdf") or files.get("cv_2page_docx")).name.split("-cv-")[0]
    pkg = json.loads(v.package_json)
    pages_out = render_cv_files(doc, folder, stem, files)
    for n in (1, 2):
        if str(n) in pkg.get("formats", {}):
            pkg["formats"][str(n)]["actual_pages"] = pages_out[n]
    pkg["readback"] = readback(files, load_profile())
    v.doc_json = json.dumps(doc, ensure_ascii=False)
    v.files_json = json.dumps(files)
    v.package_json = json.dumps(pkg, ensure_ascii=False)
    refresh_letter(v)  # the letter quotes the CV's bullets: keep it in step with the edits
    write_notes(folder, v.job, v.version, json.loads(v.package_json))
    if v.status == "Rejected":
        v.status = "Awaiting Review"
    supersede_older(v.job.cv_versions, v)
    db.commit()
    return v


def supersede_older(versions, latest) -> list:
    """A new package replaces drafts still awaiting review. Approved and rejected
    versions keep their status: an approved document is never silently changed.
    Returns the versions that were superseded."""
    changed = []
    for old in versions:
        if old is not latest and old.version < latest.version and old.status == "Awaiting Review":
            old.status = "Superseded"
            old.review_note = (old.review_note + "; " if old.review_note else "") + f"superseded by v{latest.version}"
            changed.append(old)
    return changed


def latest_version(versions):
    return max(versions, key=lambda v: v.version) if versions else None


def review(db: Session, v: CVVersion, approve: bool, note: str = "") -> None:
    if v.status == "Superseded":
        raise ValueError(f"v{v.version} is superseded; review the latest version instead.")
    if approve and v.doc_json:  # every line must be backed by the profile (app/evidence.py)
        from .evidence import check_cv, check_letter
        profile = load_profile()
        problems = check_cv(json.loads(v.doc_json), profile)["problems"]
        if problems:
            raise ValueError(f"{problems} line(s) on this CV aren't backed by your profile. Make it again from your profile "
                             "(Today → Make them again, or /remake in Telegram), fix them in the editor, "
                             "or add the fact to your profile if it's true, then approve.")
        refresh_letter(v, profile)
        letter_problems = check_letter(json.loads(v.package_json).get("cover_letter", ""), profile, v.job)
        if letter_problems:
            raise ValueError("The cover letter says something your profile doesn't: " + "; ".join(letter_problems[:3]))
    v.status = "Approved" if approve else "Rejected"
    v.review_note = note
    job = v.job
    if approve:
        job.cv_version = f"v{v.version} ({BASE_CVS[v.base_key]['label']})"
        if job.status in ("CV Generated", "Awaiting Review", "Shortlisted", "Verified", "Discovered"):
            change_status(db, job, "Approved", f"v{v.version} approved")
    elif job.status in ("Awaiting Review", "CV Generated"):
        change_status(db, job, "Shortlisted", f"v{v.version} rejected" + (f": {note}" if note else ""))
    db.commit()


def output_path(rel: str) -> Path:
    """Resolve a stored relative path inside output/ (refuses anything outside it). Every path read from the database
    goes through here: online, a database can come from an upload (Account → Bring in my data), so a stored
    "../.." must never reach another account's files or the server's."""
    p = (OUTPUT / rel).resolve()
    if OUTPUT.resolve() not in p.parents:
        raise ValueError("Path outside output folder")
    return p
