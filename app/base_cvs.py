"""Base CVs. Each is a way of presenting the same master-profile facts:
which bullets lead, which skills come first, what the headline says. None of them adds a fact.

Odoo / ERP profiles have three Odoo-specific bases; every other profession gets a standard and an
international one, with skill groups and headline taken from the profile."""
import re

from .scoring import classify_region

BASE_CVS = {
    "developer": {
        "label": "A. Odoo Developer",
        "headline": "Odoo Developer | Techno-Functional Consultant",
        "tag": "dev",
        "skill_groups": ["Odoo development", "Backend & integration", "ERP modules", "Frontend", "Tools"],
        "closing": "Builds custom modules, QWeb reports and integrations, and debugs issues through to production.",
    },
    "techno_functional": {
        "label": "B. Odoo Techno-Functional",
        "headline": "Odoo Techno-Functional Consultant | Odoo Developer",
        "tag": "tf",
        "skill_groups": ["ERP modules", "Functional delivery", "Odoo development", "Backend & integration", "Tools"],
        "closing": "Works directly with business users to map their process, then builds, tests and supports the Odoo change.",
    },
    "international": {
        "label": "C. International Odoo / ERP",
        "headline": "Odoo Developer | ERP Techno-Functional Consultant",
        "tag": "intl",
        "skill_groups": ["Odoo development", "ERP modules", "Backend & integration", "Functional delivery", "Tools"],
        "closing": "Based in {city}, India; open to remote work and to relocation with employment visa sponsorship.",
    },
}

# For every other profession. The headline comes from the profile (see resume.build_cv).
GENERAL_CVS = {
    "general": {
        "label": "A. Standard", "headline": "", "tag": "general",
        "skill_groups": ["Core skills", "Domain knowledge", "Tools"], "closing": "",
    },
    "general_international": {
        "label": "B. International", "headline": "", "tag": "intl",
        "skill_groups": ["Core skills", "Domain knowledge", "Tools"],
        "closing": "Based in {city}; open to remote work and to relocation with visa sponsorship.",
    },
}
ODOO_CVS = dict(BASE_CVS)
BASE_CVS.update(GENERAL_CVS)  # every key stays readable, so older CV versions keep their labels


def bases_for(profile: dict) -> dict:
    from .fields import is_odoo
    return ODOO_CVS if is_odoo(profile) else GENERAL_CVS


# canonical skill name -> how it is printed on the CV
DISPLAY = {
    "python": "Python", "odoo": "Odoo", "odoo 16": "Odoo 16", "odoo enterprise": "Odoo Enterprise",
    "odoo community": "Odoo Community", "xml": "XML", "odoo orm": "Odoo ORM", "postgresql": "PostgreSQL",
    "sql": "SQL", "javascript": "JavaScript", "qweb": "QWeb", "rest api": "REST APIs", "xml-rpc": "XML-RPC",
    "postman": "Postman", "git": "Git", "github": "GitHub", "linux": "Linux", "html": "HTML", "css": "CSS",
    "custom modules": "Custom modules", "access rights": "Access rights & record rules", "webhooks": "Webhooks",
    "mysql": "MySQL", "sales": "Sales", "purchase": "Purchase", "inventory": "Inventory",
    "manufacturing": "Manufacturing (MRP)", "invoicing": "Invoicing", "crm": "CRM", "quality": "Quality",
    "bom": "Bills of Materials", "product variants": "Product variants", "portal": "Portal", "uat": "UAT",
    "user training": "User training", "requirements analysis": "Requirements analysis",
    "workflow automation": "Workflow automation", "data mining": "Data mining", "data migration": "Data migration",
    "owl": "OWL (basic)", "accounting": "Accounting (basic)", "hr": "HR (basic)",
}

GROUP_OF = {
    "Odoo development": ["odoo 16", "odoo enterprise", "odoo community", "custom modules", "odoo orm", "qweb", "xml", "access rights", "owl"],
    "Backend & integration": ["python", "postgresql", "sql", "mysql", "rest api", "xml-rpc", "webhooks", "git", "github", "linux", "postman"],
    "ERP modules": ["sales", "purchase", "inventory", "manufacturing", "bom", "product variants", "invoicing", "crm", "quality", "portal", "accounting", "hr"],
    "Functional delivery": ["requirements analysis", "workflow automation", "uat", "user training", "data mining",
                            "data migration"],
    "Frontend": ["javascript", "html", "css"],
}


def choose_base(title: str, location: str, arrangement: str, description: str = "", profile: dict | None = None) -> tuple[str, str]:
    """Pick the base CV for a job. Returns (key, reason)."""
    t = (title or "").lower()
    region = classify_region(location, arrangement)
    if profile is not None and bases_for(profile) is GENERAL_CVS:
        if region in ("uae", "singapore", "europe", "us", "abroad_other"):
            return "general_international", "The role is outside India."
        if region == "remote_unknown" and re.search(r"worldwide|global|international|anywhere", (description or "").lower()):
            return "general_international", "Remote role open internationally."
        return "general", "Your standard CV."
    if region in ("uae", "singapore", "europe", "us"):
        return "international", f"The role is outside India ({region.upper() if region in ('uae', 'us') else region.title()})."
    if re.search(r"techno[- ]?functional|functional|consultant|analyst|implement|business", t):
        return "techno_functional", "The title is a consultant/functional role."
    if region == "remote_unknown" and re.search(r"worldwide|global|international|anywhere", (description or "").lower()):
        return "international", "Remote role open internationally."
    return "developer", "The title is a developer/technical role."
