"""Where a job is, in the tiers you choose by: your city, your state, the rest of your country, remote, and abroad
by country. Read from the job's location text (and its work arrangement), with the place names in app/places.py.
Built for Chennai first; the home city, state and country come from the profile, so it works for anyone in India.

    where(job, profile) -> {"tier": "home" | "state" | "country" | "remote" | "abroad" | "unknown",
                            "country": "India" | "Germany" | …, "label": "Chennai" | "Tamil Nadu" | …}
"""
import re
from functools import lru_cache

from .places import CHENNAI_AREAS, EUROPE_PLACES, GULF_AND_ASIA, INDIA_PLACES, UK_PLACES, US_PLACES, us_state_code

TIERS = [("home", "{city}"), ("state", "{state}"), ("country", "Rest of {country}"), ("remote", "Remote"),
         ("abroad", "Abroad"), ("unknown", "Place not given")]

# The Indian states and their usual short forms in job posts ("Tiruppur, TN, India"), and their main cities.
STATES = {
    "Tamil Nadu": ["tamil nadu", "tn", "chennai", "coimbatore", "madurai", "tiruppur", "salem", "trichy", "tiruchirappalli",
                   "hosur", "vellore", "erode", "tirunelveli", "thoothukudi", "tuticorin", "kanchipuram", "chengalpattu",
                   "sriperumbudur", "karur", "namakkal", "dindigul", "thanjavur", "nagercoil", "cuddalore", "pondicherry",
                   "puducherry"],
    "Karnataka": ["karnataka", "ka", "bangalore", "bengaluru", "mysore", "mysuru", "mangalore", "hubli"],
    "Kerala": ["kerala", "kl", "kochi", "cochin", "trivandrum", "thiruvananthapuram", "kozhikode", "calicut", "payyannur",
               "thrissur", "kannur"],
    "Telangana": ["telangana", "ts", "hyderabad", "secunderabad", "warangal"],
    "Andhra Pradesh": ["andhra pradesh", "ap", "visakhapatnam", "vizag", "vijayawada", "guntur", "tirupati"],
    "Maharashtra": ["maharashtra", "mh", "mumbai", "mumbai city", "navi mumbai", "thane", "pune", "nagpur", "nashik"],
    "Gujarat": ["gujarat", "gj", "ahmedabad", "gandhinagar", "vadodara", "surat", "rajkot", "jamnagar"],
    "Delhi NCR": ["delhi", "new delhi", "ncr", "noida", "greater noida", "gurgaon", "gurugram", "ghaziabad", "faridabad"],
    "Haryana": ["haryana", "hr", "hisar", "panipat"],
    "Rajasthan": ["rajasthan", "rj", "jaipur", "bhiwadi", "udaipur", "jodhpur"],
    "West Bengal": ["west bengal", "wb", "kolkata"],
    "Uttar Pradesh": ["uttar pradesh", "up", "lucknow", "kanpur"],
    "Bihar": ["bihar", "patna"],
    "Madhya Pradesh": ["madhya pradesh", "mp", "indore", "bhopal"],
    "Punjab / Chandigarh": ["punjab", "chandigarh", "mohali"],
    "Odisha": ["odisha", "bhubaneswar"],
    "Goa": ["goa"],
}
EUROPE_COUNTRIES = {
    "Germany": ["germany", "berlin", "munich", "hamburg", "frankfurt", "cologne", "ulm", "stuttgart", "bonn", "essen"],
    "Netherlands": ["netherlands", "amsterdam", "rotterdam", "utrecht", "beugen"],
    "Belgium": ["belgium", "brussels", "antwerp", "ghent", "aalst", "opwijk", "sint-niklaas", "st-niklaas", "grobbendonk",
                "leuven", "hasselt", "roeselare"],
    "France": ["france", "paris", "lyon", "toulouse", "angers", "nantes", "bordeaux", "lille", "marseille", "chambéry",
               "chambery"],
    "Spain": ["spain", "madrid", "barcelona", "valencia"], "Portugal": ["portugal", "lisbon", "porto"],
    "Italy": ["italy", "milan", "rome", "turin"], "Ireland": ["ireland", "dublin"],
    "Poland": ["poland", "warsaw", "krakow", "wroclaw"], "Czechia": ["czechia", "prague"],
    "Austria": ["austria", "vienna", "scharnstein"],
    "Switzerland": ["switzerland", "zurich", "geneva", "aesch", "liebefeld", "lenzburg", "bern", "basel"],
    "Luxembourg": ["luxembourg", "strassen"], "Cyprus": ["cyprus", "limassol", "nicosia"],
    "Romania": ["romania", "bucharest"], "Finland": ["finland", "helsinki"], "Sweden": ["sweden", "stockholm"],
    "Denmark": ["denmark", "copenhagen"], "Norway": ["norway", "oslo"], "Greece": ["greece", "athens"],
}
OTHER_COUNTRIES = {**GULF_AND_ASIA, "United Kingdom": UK_PLACES, "United States": US_PLACES,
                   "Vietnam": ["vietnam", "ho chi minh", "hanoi", "thinh minh"], "DR Congo": ["congo", "kinshasa"]}
REMOTE = re.compile(r"\b(remote|work from home|wfh|anywhere)\b", re.I)


def _has(text: str, names: list[str]) -> bool:
    return bool(_names_rx(tuple(names)).search(text))


@lru_cache(maxsize=512)
def _names_rx(names: tuple[str, ...]):
    """One pattern for a list of place names, made once: a jobs page asks it thousands of times."""
    return re.compile(r"(^|[^a-z])(" + "|".join(re.escape(n) for n in names) + r")([^a-z]|$)")


def _home(profile: dict | None) -> dict:
    """Your city, state and country: from the profile's location, Chennai / Tamil Nadu / India when it doesn't say."""
    loc = ((profile or {}).get("contact") or {}).get("location") or (profile or {}).get("location") or "Chennai"
    city = loc.split(",")[0].strip() or "Chennai"
    state = next((s for s, names in STATES.items() if _has(loc.lower(), names)), "Tamil Nadu")
    return {"city": city, "state": state, "country": "India"}


def where(job, profile: dict | None = None) -> dict:
    home = _home(profile)
    text = (job.location or "").lower().strip()
    remote = bool(REMOTE.search(text)) or (getattr(job, "work_arrangement", "") or "") == "remote"
    if not text and not remote:
        return {"tier": "unknown", "country": "", "label": "Place not given"}
    city_names = CHENNAI_AREAS if home["city"].lower() == "chennai" else [home["city"].lower()]
    if _has(text, city_names):
        return {"tier": "home", "country": "India", "label": home["city"]}
    state = next((s for s, names in STATES.items() if _has(text, names)), "")
    if state == home["state"]:
        return {"tier": "state", "country": "India", "label": state}
    abroad = next((c for c, names in {**EUROPE_COUNTRIES, **OTHER_COUNTRIES}.items() if _has(text, names)), "")
    if not abroad and us_state_code(job.location or "") and not state:
        abroad = "United States"
    if not abroad and _has(text, EUROPE_PLACES):
        abroad = "Europe"
    india = bool(state) or _has(text, INDIA_PLACES) or "all india" in text or "pan india" in text
    if remote and (india or not abroad) and not (abroad and not india):
        return {"tier": "remote", "country": "India" if india else "", "label": "Remote" + (" (India)" if india else "")}
    if india and not abroad:
        return {"tier": "country", "country": "India", "label": state or "India"}
    if abroad:
        return {"tier": "abroad", "country": abroad, "label": abroad}
    last = (job.location or "").split(",")[-1].strip()
    if "," in (job.location or "") and len(last) > 3 and last.isalpha():  # "Mexico City, Mexico": the country is last
        return {"tier": "abroad", "country": last.title(), "label": last.title()}
    return {"tier": "unknown", "country": "", "label": job.location or "Place not given"}


def tiers(jobs: list, profile: dict | None = None) -> tuple[list[dict], dict]:
    """The tier tabs with their counts, and each job's place ({job id: where}). Abroad lists its countries."""
    home = _home(profile)
    places = {j.id: where(j, profile) for j in jobs}
    tabs = []
    for key, label in TIERS:
        n = sum(1 for p in places.values() if p["tier"] == key)
        if n or key in ("home", "state", "country"):
            tab = {"key": key, "label": label.format(**home), "n": n}
            if key == "abroad":
                counts = {}
                for p in places.values():
                    if p["tier"] == "abroad":
                        counts[p["country"]] = counts.get(p["country"], 0) + 1
                tab["countries"] = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
            tabs.append(tab)
    return tabs, places
