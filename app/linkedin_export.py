"""Starting a profile from LinkedIn, without Elakku ever reading LinkedIn: LinkedIn lets you download your own data
(Settings → Data privacy → Get a copy of your data). Its zip holds your profile as CSV files: Profile.csv,
Positions.csv, Education.csv, Skills.csv and the like, and Connections.csv. Each fact is copied word for word into
a profile draft you check before saving (like a CV import: app/cvimport.py); the connections go to "People you know"
(app/network.py). Nothing is sent anywhere.
"""
import csv
import io
import re
import zipfile

from . import network
from .cvimport import merge_fields, to_month

MAX_FILE = 5_000_000  # bytes, unzipped, per file read: LinkedIn's own files are far smaller
FILES = ("profile", "positions", "education", "skills", "certifications", "languages", "projects", "email addresses",
         "phonenumbers", "connections")


def _tables(data: bytes) -> dict[str, str]:
    """The export's CSV files by name ("positions"), only those Elakku uses, from wherever they sit in the zip."""
    try:
        z = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise ValueError("That isn't a zip file. Upload the zip LinkedIn emailed you, as it is.")
    out = {}
    for info in z.infolist():
        name = info.filename.rsplit("/", 1)[-1].lower().removesuffix(".csv").replace("_", " ")
        if name in FILES and info.file_size <= MAX_FILE and name not in out:
            out[name] = z.read(info).decode("utf-8-sig", "replace")
    if not ({"profile", "positions", "connections"} & set(out)):
        raise ValueError("That zip has no Profile.csv, Positions.csv or Connections.csv: it isn't LinkedIn's data export.")
    return out


def _rows(text: str) -> list[dict]:
    lines = text.splitlines()
    # Connections.csv starts with a few lines of notes before its header
    start = next((i for i, line in enumerate(lines) if "," in line and not line.startswith(("Notes", '"'))), 0)
    return [{k.strip(): (v or "").strip() for k, v in row.items() if k} for row in csv.DictReader(io.StringIO("\n".join(lines[start:])))]


def _lines(description: str) -> list[str]:
    parts = [re.sub(r"^\s*([-•*·▪●◦‣–]|\d+[.)])\s+", "", x).strip() for x in re.split(r"\n+", description or "")]
    return [x for x in parts if len(x) > 3]


def read(data: bytes) -> tuple[dict, dict, list[dict], list[str]]:
    """(basic, fields, connections, notes) from LinkedIn's export zip; raises ValueError for any other file."""
    t = _tables(data)
    profile = (_rows(t["profile"]) or [{}])[0] if "profile" in t else {}
    emails = _rows(t.get("email addresses", ""))
    email = next((e.get("Email Address", "") for e in emails if e.get("Primary", "").lower() == "yes"),
                 emails[0].get("Email Address", "") if emails else "")
    phone = next((p.get("Number", "") for p in _rows(t.get("phonenumbers", "")) if p.get("Number")), "")
    basic = {"name": f"{profile.get('First Name', '')} {profile.get('Last Name', '')}".strip(), "email": email, "phone": phone,
             "linkedin": "", "github": "", "portfolio": ""}
    fields: dict = {"name": basic["name"]}
    if profile.get("Headline"):
        fields["current_designation"] = profile["Headline"][:120]
    if profile.get("Geo Location"):
        fields["location"] = profile["Geo Location"][:80]
    if profile.get("Summary"):
        fields["summary"] = profile["Summary"]
    fields["employment"] = [
        {"company": p.get("Company Name", "")[:120], "title": p.get("Title", "")[:120], "location": p.get("Location", "")[:80],
         "start": to_month(p.get("Started On", "")), "end": to_month(p.get("Finished On", "")) or None,
         "highlights": [{"text": x, "tags": []} for x in _lines(p.get("Description", ""))]}
        for p in _rows(t.get("positions", "")) if p.get("Company Name")]
    if fields["employment"] and fields["employment"][0]["title"]:
        fields["current_designation"] = fields["employment"][0]["title"]  # the latest job's title, not a slogan headline
    fields["education"] = [
        {"degree": e.get("Degree Name", "") or e.get("Notes", "")[:80], "institution": e.get("School Name", ""),
         "years": "–".join(y for y in (e.get("Start Date", "")[-4:], e.get("End Date", "")[-4:]) if y)}
        for e in _rows(t.get("education", "")) if e.get("School Name")]
    fields["skills"] = [s["Name"] for s in _rows(t.get("skills", "")) if s.get("Name")][:80]
    fields["certifications"] = [c["Name"] for c in _rows(t.get("certifications", "")) if c.get("Name")]
    fields["languages"] = [x["Name"] for x in _rows(t.get("languages", "")) if x.get("Name")]
    fields["projects"] = [{"name": x.get("Title", "")[:70], "where": "", "summary": x.get("Description", ""), "tags": []}
                          for x in _rows(t.get("projects", "")) if x.get("Title")]
    people = []
    if "connections" in t:
        try:
            people = network.parse_csv(t["connections"])
        except ValueError:
            people = []
    found = [f"{len(fields['employment'])} job(s)" if fields["employment"] else "",
             "education" if fields["education"] else "", f"{len(fields['skills'])} skills" if fields["skills"] else "",
             f"{len(people)} connections" if people else ""]
    notes = ["Read from your LinkedIn data: " + ", ".join(x for x in found if x) + ". Every line is copied from LinkedIn; "
             "check titles, companies and dates, and add the results and numbers LinkedIn doesn't have."]
    if any(not j["start"] for j in fields["employment"]):
        notes.append("Some start dates were missing: fill them in (YYYY-MM).")
    return basic, fields, people, notes


def build_draft(current: dict, data: bytes) -> tuple[dict, list[dict], list[str]]:
    """A profile draft from the export (keeping your preferences and answers), and the connections in it."""
    basic, fields, people, notes = read(data)
    return merge_fields(current, basic, fields), people, notes
