"""Turn a job page into a prefilled 'Add job' form.

Two ways in:
- the Elakku capture button (a bookmarklet) sends the page you are looking at
  in your own browser: works on LinkedIn, Naukri, Indeed and any company site,
  because you are the one viewing the page;
- 'Fill from link' fetches a public page itself, only where the site allows it.
Nothing is saved until you confirm the form.
"""
import re
from urllib.parse import urlsplit

from .services import BLOCKED_HOSTS
from .sources import html_to_text
from .sources.fetch import Blocked, get
from .sources.odoo_partners import find_location

SITE_NAMES = re.compile(r"^(linkedin|naukri(\.com)?|indeed(\.com)?|glassdoor|foundit|shine(\.com)?|cutshort|"
                        r"monster|instahyre|wellfound|jobs?|careers?)$", re.I)


def guess_fields(url: str, page_title: str = "", h1: str = "") -> dict:
    """Best guess of title, company and location from the page title. You can correct them before saving."""
    pt = re.sub(r"\s+", " ", page_title or "").strip()
    out = {"title": (h1 or "").strip()[:300], "company": "", "location": ""}
    # LinkedIn: "Acme hiring Odoo Developer in Chennai, Tamil Nadu, India | LinkedIn"
    m = re.match(r"^(.+?) hiring (.+?)(?: in (.+?))? \| LinkedIn", pt)
    if m:
        return {"title": out["title"] or m.group(2), "company": m.group(1), "location": m.group(3) or ""}
    if out["title"] and out["title"].lower() in pt.lower():  # take the known title out before splitting
        i = pt.lower().index(out["title"].lower())
        pt = (pt[:i] + " | " + pt[i + len(out["title"]):]).strip(" |-")
    parts = [p.strip() for p in re.split(r"\s+[|\-–—]\s+|^\s*[|\-–—]\s+", pt) if p.strip(" |-–—")]
    parts = [p for p in parts if not SITE_NAMES.match(p.replace(" ", ""))]
    # Indeed / Naukri style: "Odoo Developer - Acme - Chennai, Tamil Nadu"
    if parts or out["title"]:
        out["title"] = out["title"] or parts[0]
        rest = [p.strip(" |-–—") for p in parts if p.strip(" |-–—").lower() != out["title"].lower()]
        rest = [p for p in rest if not re.search(r"\b(years?|yrs|jobs?|job opening|apply|hiring)\b", p, re.I)]
        if rest:
            out["company"] = rest[0]
        if len(rest) > 1:
            out["location"] = rest[1]
    if not out["company"]:
        host = urlsplit(url).netloc.lower().removeprefix("www.")
        if host and not any(h in host for h in BLOCKED_HOSTS):
            out["company"] = host.split(".")[0].replace("-", " ").title()
    return out


def from_link(url: str) -> dict:
    """Fetch a public job page (only if the site allows automated reading) and prefill the form."""
    url = (url or "").strip()
    result = {"job_url": url, "title": "", "company": "", "location": "", "description": "", "note": ""}
    if not re.match(r"^https?://", url):
        result["note"] = "That doesn't look like a web link."
        return result
    if any(h in url for h in BLOCKED_HOSTS):
        result["note"] = ("This site doesn't allow automated reading. Open the job in your browser and use the "
                          "Elakku capture button, or paste the description below.")
        return result
    try:
        r = get(url, count=False)  # a pasted link, not a search's page
    except Blocked:
        result["note"] = "The site's robots.txt asks tools not to read this page. Paste the description below."
        return result
    if not r:
        result["note"] = "Couldn't load the page. Paste the description below."
        return result
    page = r.text
    title = re.search(r"<title[^>]*>(.*?)</title>", page, re.S | re.I)
    h1 = re.search(r"<h1[^>]*>(.*?)</h1>", page, re.S | re.I)
    guess = guess_fields(url, html_to_text(title.group(1)) if title else "", html_to_text(h1.group(1)) if h1 else "")
    main = re.search(r"(?is)<main[^>]*>(.*?)</main>", page)
    result.update(guess)
    result["description"] = html_to_text(main.group(1) if main else page)[:15000]
    result["location"] = find_location(page, result["description"], url) or result["location"]
    if len(result["description"].split()) < 60:
        result["note"] = "The page had little readable text (it may need JavaScript). Check the description, or use the capture button."
    return result
