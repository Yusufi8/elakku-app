"""A new person's first steps, the same from the web (/setup) and from Telegram (/setup there):

    their CV as a file   ─► a profile draft to check (app/cvimport.py), kept until they accept it
    a few questions      ─► which jobs, where, where they may work without a visa, how, pay and notice, saved to the
                            profile, and the first job search starts

The web pages are in app/main.py; Telegram asks the same questions one at a time (app/chat.py).
"""
import re
from datetime import datetime

CV_TYPES = (".pdf", ".docx", ".txt")


def lines(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"[\n;]+", text or "") if x.strip()][:30]


def import_cv(data: bytes, suffix: str) -> tuple[dict, list[str]]:
    """A CV file to a profile draft, as the web's /setup/import does: the file is kept under source_cvs, its text read,
    and the draft saved for checking. Raises ValueError with what to do when it can't be read."""
    from . import cvimport
    from .config import DATA_DIR
    from .profile import load_profile
    suffix = suffix.lower()
    if suffix not in CV_TYPES:
        raise ValueError("Upload a PDF, DOCX or TXT file, or LinkedIn's zip.")
    folder = DATA_DIR / "source_cvs"
    folder.mkdir(parents=True, exist_ok=True)
    dest = folder / f"imported-{datetime.now():%Y%m%d-%H%M%S}{suffix}"
    dest.write_bytes(data)
    text = cvimport.extract_text(dest)
    if len(text.strip()) < 100:
        raise ValueError("Couldn't read text from that file (a scanned image?). Try the DOCX or a text-based PDF.")
    profile, notes = cvimport.build_draft(load_profile(), text)
    cvimport.save_draft(profile, notes)
    return profile, notes


def accept_draft(db) -> dict | None:
    """The checked draft becomes the profile, and every job is scored against it (as Save on the web's draft page).
    None when there's no draft; ValueError when the profile can't be saved as it is."""
    from . import cvimport
    from . import main as web
    draft = cvimport.load_draft()
    if not draft:
        return None
    web._save_and_rescore(draft["profile"], db)
    cvimport.discard_draft()
    return draft["profile"]


def answer(profile: dict, roles: str = "", places: str = "", relocate: str = "", mode: str = "", pay_min: str = "",
           pay_target: str = "", notice: str = "", countries: str = "", currency: str = "") -> dict:
    """The first-run answers written into the profile (changed in place and returned). Raises ValueError with what
    to fix."""
    from . import main as web
    from . import pay
    if not lines(roles):
        raise ValueError("Add at least one job title you want.")
    if lines(countries.replace(",", "\n")):  # where you may work without a visa, home first (app/eligibility.py)
        profile.setdefault("application_facts", {})["authorized_to_work_in"] = [x[:60] for x in lines(countries.replace(",", "\n"))][:10]
    cur = currency.strip().upper()
    if not re.fullmatch(r"[A-Z]{3}", cur):  # left blank: the currency of the country you live in
        cur = pay.home_currency(profile)
    try:
        low, aim = pay.read(pay_min, cur), pay.read(pay_target, cur)
    except ValueError:
        example = "6.5 (lakhs)" if cur == "INR" else "120000 or 120k"
        raise ValueError(f"Write the pay as a number a year, e.g. {example}.")
    prefs = profile.setdefault("preferences", {})
    prefs["target_roles"] = lines(roles)
    loc = profile.setdefault("locations", {})
    loc["preferred"] = lines(places)
    loc["current_working"] = loc.get("current_working") or (profile.get("contact") or {}).get("location") or ""
    willing = str(loc.get("willing_to_relocate") or "").lower().startswith("yes")
    if bool(relocate) != willing:  # only when changed: a detailed answer ("Yes: UAE, UK…") is kept
        loc["willing_to_relocate"] = "Yes" if relocate else "No"
    if mode in web.WORK_MODES and mode != web.work_mode(loc.get("remote_preference")):  # likewise: your own sentence is kept
        loc["remote_preference"] = web.WORK_MODES[mode]
    if low or aim:  # a blank box keeps what was there, when the currency stays the same
        was_cur, was_low, _ = pay.wanted(profile)
        pay.keep(prefs, cur, low or (was_low if was_cur == cur else 0), aim)
    if notice.strip():
        profile.setdefault("application_facts", {})["notice_period"] = notice.strip()[:80]
    return profile


def save(db, skip: str | None = None, **answers) -> bool:
    """The first-run answers saved to the profile (and companies to skip, unless None), every job scored again, and
    the first job search started. True when the search started now, False when one was already running. Raises
    ValueError with what to fix, before anything is saved."""
    from . import chat
    from . import main as web
    profile = answer(web.load_profile(), **answers)
    if skip is not None:
        mem = chat.memory()
        mem["hide"] = sorted({x[:80] for x in lines(skip)}, key=str.lower)
        chat._save(mem)
    web._save_and_rescore(profile, db)
    return web.start_background("first")
