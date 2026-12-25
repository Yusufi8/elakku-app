"""Professions ("fields") Elakku understands: the skills a posting in that field asks for, and the words its
job titles use. A profile belongs to one or more fields, chosen in the profile or worked out from its skills
and target roles.

The Odoo / ERP field keeps the detailed rules Elakku started with (Odoo versions, modules, techno-functional
roles, three Odoo base CVs). Every other field uses general rules driven by the person's own skills and target
roles, so no profession is scored against someone else's.
"""
import re
from functools import lru_cache

from .extract import ERP_NEIGHBOURS, SKILLS as ODOO_SKILLS


def _pack(label: str, roles: list[str], skills: list[str]) -> dict:
    """skills: "Display" (matched as whole words) or "Display=regex" (case-insensitive; | separates alternatives)."""
    out = {}
    for item in skills:
        name, _, pats = item.partition("=")
        out[name.strip().lower()] = {"display": name.strip(),
                                     "patterns": [pats.strip()] if pats else [_phrase(name.strip())]}
    return {"label": label, "roles": roles, "skills": out}


def _phrase(text: str) -> str:
    """A skill or role written in plain words, matched as whole words with flexible spacing and punctuation."""
    words = [re.escape(w) for w in re.split(r"[\s\-/]+", text.lower()) if w]
    return r"(?<![\w])" + r"[\s\-/]*".join(words) + r"(?![\w])"


FIELDS = {
    "odoo_erp": {"label": "Odoo / ERP", "roles": [r"odoo", r"openerp", r"\berp\b", r"techno[- ]?functional"],
                 "skills": {k: {"display": k, "patterns": v} for k, v in ODOO_SKILLS.items()}},
    "software": _pack("Software development",
        [r"developer", r"\bsde\b", r"software engineer", r"programmer", r"full[- ]?stack", r"back[- ]?end", r"front[- ]?end",
         r"devops", r"\bsre\b", r"mobile (app )?developer", r"android", r"\bios\b", r"\bqa\b", r"tester", r"test engineer"],
        ["Python", "Java=\\bjava\\b(?!script)", "JavaScript=javascript|\\bjs\\b", "TypeScript", "React=react(\\.js|js)?\\b",
         "Angular", "Vue.js=\\bvue(\\.js)?\\b", "Node.js=node(\\.js|js)?\\b", "Django", "Flask", "FastAPI", "Spring Boot=spring( boot)?",
         ".NET=\\.net\\b|asp\\.net", "C#=c#|c sharp", "C++=c\\+\\+", "Go=\\bgolang\\b|\\bgo\\b(?= developer| language)", "PHP", "Laravel",
         "Ruby", "Rust", "Kotlin", "Swift", "Flutter", "React Native", "SQL=\\bsql\\b", "PostgreSQL=postgre\\s*sql|postgres",
         "MySQL", "MongoDB", "Redis", "REST APIs=rest\\s*(ful)?\\s*apis?", "GraphQL", "Microservices", "Git=\\bgit\\b|github|gitlab",
         "Docker", "Kubernetes=kubernetes|\\bk8s\\b", "AWS=\\baws\\b|amazon web services", "Azure", "GCP=\\bgcp\\b|google cloud",
         "Linux", "CI/CD=ci\\s*/\\s*cd|continuous integration", "Unit testing=unit test", "Selenium", "HTML=\\bhtml",
         "CSS=\\bcss\\b", "Tailwind CSS=tailwind", "Data structures=data structures|\\bdsa\\b", "System design"]),
    "data": _pack("Data and analytics",
        [r"data analyst", r"data scientist", r"data engineer", r"business analyst", r"\bbi\b", r"analytics", r"machine learning",
         r"\bml\b", r"\bai\b engineer", r"mis executive"],
        ["SQL=\\bsql\\b", "Excel=\\bexcel\\b", "Power BI=power\\s*bi", "Tableau", "Looker", "Python", "R=\\br\\b(?= programming| language|,)",
         "Pandas", "NumPy", "Statistics=statistic", "Machine learning=machine learning|\\bml\\b", "Deep learning",
         "NLP=\\bnlp\\b|natural language", "Data visualization=data visuali[sz]ation|dashboards?", "ETL=\\betl\\b",
         "Apache Spark=\\bspark\\b", "Airflow", "Snowflake", "BigQuery", "Google Analytics", "A/B testing=a/b test",
         "Data cleaning", "Forecasting", "MIS reporting=\\bmis\\b"]),
    "design": _pack("Design",
        [r"designer", r"\bui\b", r"\bux\b", r"graphic", r"visual", r"illustrator", r"video editor", r"motion", r"creative"],
        ["Figma", "Adobe XD=adobe xd|\\bxd\\b", "Photoshop", "Illustrator=illustrator", "InDesign", "Sketch=\\bsketch\\b",
         "After Effects", "Premiere Pro=premiere", "Canva", "UI design=\\bui\\b", "UX research=ux research|user research",
         "Wireframing=wirefram", "Prototyping=prototyp", "Typography", "Branding=brand identity|branding", "Design systems",
         "Motion graphics", "Video editing", "3D modelling=3d model|blender"]),
    "marketing": _pack("Marketing",
        [r"marketing", r"\bseo\b", r"content writer", r"copywriter", r"social media", r"brand", r"growth", r"digital"],
        ["SEO=\\bseo\\b|search engine optimi", "SEM=\\bsem\\b|search engine marketing", "Google Ads=google ads|adwords",
         "Meta Ads=meta ads|facebook ads|instagram ads", "Social media marketing=social media", "Content writing=content writ",
         "Copywriting", "Email marketing", "Google Analytics", "Marketing automation", "HubSpot", "WordPress",
         "Influencer marketing", "Brand management", "Market research", "Performance marketing", "Campaign management=campaign",
         "Content strategy", "Affiliate marketing", "Canva"]),
    "sales": _pack("Sales and business development",
        [r"sales", r"business development", r"\bbde\b", r"\bbdm\b", r"account executive", r"account manager",
         r"relationship manager", r"inside sales", r"pre-?sales"],
        ["B2B sales=b2b", "B2C sales=b2c", "Lead generation", "Cold calling", "Negotiation=negotiat", "Account management",
         "Inside sales", "Field sales", "Client relationship=client relationship|customer relationship",
         "Salesforce", "Sales forecasting", "Target achievement=targets?", "Presentation skills=presentation", "CRM=\\bcrm\\b"]),
    "finance": _pack("Accounting and finance",
        [r"accountant", r"accounts", r"finance", r"auditor", r"\bca\b", r"chartered accountant", r"financial analyst", r"tax",
         r"\bgst\b", r"bookkeep"],
        ["Accounting=accounting", "Bookkeeping", "Tally=tally", "GST=\\bgst\\b", "TDS=\\btds\\b", "Income tax=income tax|taxation",
         "Auditing=audit", "Financial analysis", "Financial modelling=financial model", "Budgeting=budget", "Accounts payable",
         "Accounts receivable", "Bank reconciliation=reconciliation", "Payroll", "Excel=\\bexcel\\b", "SAP FICO=\\bfico\\b",
         "QuickBooks", "Zoho Books", "IFRS", "Ind AS=ind\\s*as\\b", "MIS reporting=\\bmis\\b", "Costing=cost accounting|costing"]),
    "hr": _pack("HR and recruitment",
        [r"\bhr\b", r"human resources", r"recruiter", r"recruitment", r"talent acquisition", r"\bhrbp\b", r"people"],
        ["Recruitment=recruit", "Talent acquisition", "Sourcing", "Onboarding", "Payroll", "Employee engagement", "HRMS=\\bhrms\\b|\\bhris\\b",
         "Performance management", "Labour law compliance=labou?r law|statutory compliance|\\bpf\\b.*\\besi\\b",
         "Training and development=training (and|&) development|\\bl&d\\b", "Exit interviews=exit", "Naukri RMS=naukri", "LinkedIn Recruiter"]),
    "healthcare": _pack("Healthcare and nursing",
        [r"nurse", r"nursing", r"\bgnm\b", r"\banm\b", r"doctor", r"medical officer", r"pharmacist", r"physiotherap", r"lab technician",
         r"medical coder", r"clinical", r"caregiver", r"dental", r"radiograph"],
        ["Patient care", "ICU=\\bicu\\b|intensive care", "Emergency care=emergency|casualty", "Vital signs=vital",
         "Medication administration=medication", "BLS=\\bbls\\b|basic life support", "ACLS=\\bacls\\b", "Wound care=wound",
         "Infection control", "Phlebotomy=phlebotom|blood collection", "Clinical documentation=documentation",
         "EMR/EHR=\\bemr\\b|\\behr\\b|electronic (medical|health) record", "Pharmacy=pharmac", "Physiotherapy=physiotherap",
         "Medical coding=medical coding|icd-?10|\\bcpt\\b", "Operation theatre=\\bot\\b|operation theat", "Dialysis", "Paediatrics=pa?ediatric"]),
    "education": _pack("Teaching and education",
        [r"teacher", r"tutor", r"lecturer", r"faculty", r"professor", r"educator", r"trainer", r"\bpgt\b", r"\btgt\b", r"\bprt\b"],
        ["Lesson planning=lesson plan", "Classroom management", "Curriculum development=curriculum", "CBSE=\\bcbse\\b", "ICSE=\\bicse\\b",
         "IB curriculum=\\bib\\b", "Cambridge=cambridge|igcse", "Online teaching=online (teaching|classes)", "Assessment=assessment",
         "Mathematics=\\bmaths?\\b|mathematics", "Science=\\bscience\\b", "English=\\benglish\\b", "Physics", "Chemistry", "Biology",
         "Special education", "Smart classroom=smart class", "Parent communication=parent"]),
    "support": _pack("Customer support",
        [r"customer support", r"customer service", r"customer care", r"support executive", r"call cent", r"\bbpo\b", r"telecaller",
         r"\bcsr\b", r"helpdesk", r"technical support", r"chat support"],
        ["Customer service=customer service", "Voice process=voice", "Chat support=chat support|non-?voice", "Email support",
         "Ticketing=ticket", "Zendesk", "Freshdesk", "Complaint handling=complaint", "Technical support", "CRM=\\bcrm\\b",
         "Escalation handling=escalat", "Customer satisfaction=\\bcsat\\b|customer satisfaction", "Typing speed=typing"]),
    "operations": _pack("Operations and supply chain",
        [r"operations", r"supply chain", r"logistics", r"procurement", r"purchase executive", r"warehouse", r"store keeper",
         r"inventory", r"dispatch", r"planner"],
        ["Supply chain", "Logistics", "Procurement=procurement|purchasing", "Inventory management=inventory", "Warehouse management=warehouse",
         "Vendor management=vendor", "SAP MM=sap mm|\\bmm module", "Demand planning", "Lean=\\blean\\b", "Six Sigma", "Quality control=quality control|\\bqc\\b",
         "Dispatch", "Shipping=shipping|freight", "Excel=\\bexcel\\b", "ERP=\\berp\\b"]),
    "engineering": _pack("Mechanical, civil and electrical engineering",
        [r"mechanical", r"civil", r"electrical", r"site engineer", r"design engineer", r"production engineer", r"maintenance engineer",
         r"quality engineer", r"\bmep\b", r"structural", r"draughtsman|draftsman"],
        ["AutoCAD", "SolidWorks", "CATIA", "Revit", "STAAD Pro=staad", "ETABS", "PLC=\\bplc\\b", "SCADA", "HVAC", "CNC=\\bcnc\\b",
         "Site supervision=site (supervision|execution)", "Estimation=estimat|quantity survey|\\bboq\\b", "MEP=\\bmep\\b", "ANSYS",
         "GD&T=gd\\s*&\\s*t", "Quality control=quality control|\\bqc\\b", "Preventive maintenance=preventive maintenance", "Primavera", "MS Project"]),
    "admin": _pack("Office and administration",
        [r"admin", r"office assistant", r"receptionist", r"front office", r"back office", r"data entry", r"executive assistant",
         r"office coordinator", r"secretary"],
        ["MS Office=ms office|microsoft office", "Excel=\\bexcel\\b", "Word=ms word|microsoft word", "Data entry", "Typing=typing",
         "Documentation=documentation", "Scheduling=schedul|calendar", "Front office", "Record keeping=record", "Email correspondence=email",
         "Vendor coordination=vendor", "Travel arrangements=travel"]),
}
# Fields whose skills overlap, so a job in one is half-relevant to someone in the other.
RELATED = {frozenset(p) for p in [("software", "data"), ("software", "odoo_erp"), ("data", "odoo_erp"), ("marketing", "sales"),
                                   ("marketing", "design"), ("sales", "support"), ("finance", "operations"), ("finance", "odoo_erp"),
                                   ("operations", "odoo_erp"), ("admin", "hr"), ("admin", "support"), ("hr", "finance"),
                                   ("data", "finance"), ("engineering", "operations")]}
CHOICES = [(k, v["label"]) for k, v in FIELDS.items()]


def _profile_skills(profile: dict) -> list[str]:
    return [s.lower().strip() for g in ("technical", "functional", "partial") for s in (profile.get("skills") or {}).get(g, []) if s.strip()]


def field_ids(profile: dict) -> list[str]:
    """The person's fields: chosen in the profile, or worked out from their skills, target roles and job titles."""
    chosen = [f for f in ((profile.get("preferences") or {}).get("fields") or []) if f in FIELDS]
    if chosen:
        return chosen
    roles = " ".join((profile.get("preferences") or {}).get("target_roles") or []) + " " + (profile.get("current_designation") or "")
    roles += " " + " ".join(e.get("title", "") for e in profile.get("employment") or [])
    return list(_worked_out(tuple(_profile_skills(profile)), roles))


@lru_cache(maxsize=64)
def _worked_out(skills: tuple[str, ...], roles: str) -> tuple[str, ...]:
    """field_ids for a profile that doesn't choose its fields. Checking every skill against every field's patterns
    takes a while, and a CV check asks many times, so each set of skills and roles is worked out once."""
    scores = {}
    for fid, f in FIELDS.items():
        hits = sum(1 for s in skills if s in f["skills"] or any(re.search(p, s, re.I) for v in f["skills"].values() for p in v["patterns"]))
        hits += 3 * sum(1 for r in f["roles"] if re.search(r, roles, re.I))
        if hits:
            scores[fid] = hits
    if not scores:
        return ()
    best = max(scores.values())
    return tuple(f for f, n in sorted(scores.items(), key=lambda kv: -kv[1]) if n >= best * 0.5)[:2]


def is_odoo(profile: dict) -> bool:
    """Profiles in the Odoo / ERP field keep Elakku's original, Odoo-specific rules."""
    return "odoo_erp" in field_ids(profile)


# An Odoo / ERP profile reads postings with Odoo's own skills plus the ones ERP postings also ask for.
ODOO_VOCAB = {**ODOO_SKILLS, **{k: v for k, v in ERP_NEIGHBOURS.items() if k not in ODOO_SKILLS}}


def vocabulary(profile: dict | None) -> dict[str, list[str]]:
    """Skill name -> patterns that count as that skill in a job posting, for this person.
    Odoo profiles use the original list plus ERP_NEIGHBOURS; others get their fields' skills plus every skill in their profile."""
    if profile is None or is_odoo(profile):
        return ODOO_VOCAB
    ids = field_ids(profile) or [f for f in FIELDS if f != "odoo_erp"]
    vocab = {}
    for fid in ids:
        for name, s in FIELDS[fid]["skills"].items():
            vocab.setdefault(name, s["patterns"])
    for skill in _profile_skills(profile):
        vocab.setdefault(skill, [_phrase(skill)])
    return vocab


def display(skill: str, profile: dict | None = None) -> str:
    """How a skill is written: the person's own spelling first, then the field's, then as given."""
    for g in ("technical", "functional", "partial", "tools"):
        for s in ((profile or {}).get("skills") or {}).get(g, []):
            if s.lower().strip() == skill and s != s.lower():
                return s
    for f in FIELDS.values():
        if skill in f["skills"] and f is not FIELDS["odoo_erp"]:
            return f["skills"][skill]["display"]
    return skill if skill != skill.lower() else (skill.upper() if len(skill) <= 3 else skill[:1].upper() + skill[1:])


def job_field(title: str, description: str) -> tuple[str | None, dict]:
    """The field a posting belongs to, read from its title (strongest) and the skills it names."""
    scores = {}
    for fid, f in FIELDS.items():
        n = 6 * sum(1 for r in f["roles"] if re.search(r, title or "", re.I))
        n += sum(1 for s in f["skills"].values() if any(re.search(p, description or "", re.I) for p in s["patterns"]))
        if n:
            scores[fid] = n
    return (max(scores, key=scores.get) if scores else None), scores


def related(a: str, b: str) -> bool:
    return frozenset((a, b)) in RELATED


SENIOR = r"\b(senior|sr\.?|lead|principal|architect|manager|head|director|vp|chief)\b"
STOP = {"and", "or", "of", "the", "a", "an", "for", "in", "with", "to", "senior", "sr", "junior", "jr", "lead", "trainee", "intern",
        "executive", "associate", "i", "ii", "iii", "-", "&", "/"}


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9+#.]+", (text or "").lower()) if w not in STOP]


def role_match(title: str, profile: dict) -> tuple[int, str]:
    """0-15: how close a job title is to the roles the person is aiming for."""
    targets = [r for r in (profile.get("preferences") or {}).get("target_roles") or [] if r.strip()]
    if not targets:
        targets = [t for t in [profile.get("current_designation", "")] + [e.get("title", "") for e in profile.get("employment") or []] if t]
    t = _words(title)
    best, why = 0, "The title doesn't match the roles in your profile."
    for target in targets:
        w = _words(target)
        if not w or not t:
            continue
        if " ".join(w) in " ".join(t):
            return 15, f"Matches your target role \"{target}\"."
        overlap = len(set(w) & set(t)) / len(set(w) | set(t))
        if overlap >= 0.5 and best < 12:
            best, why = 12, f"Close to your target role \"{target}\"."
        elif w[-1] == t[-1] and best < 9:
            best, why = 9, f"Same kind of role as \"{target}\" ({w[-1]})."
        elif set(w) & set(t) and best < 6:
            best, why = 6, f"Partly like your target role \"{target}\"."
    if best < 7:
        fid, _ = job_field(title, "")
        if fid and fid in field_ids(profile):
            return 7, f"A role in your field ({FIELDS[fid]['label']}), though not one of your target titles."
    return best, why
