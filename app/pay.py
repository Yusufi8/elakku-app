"""The pay a person wants, in their own currency, and rough conversions for comparing a posting's pay with it.

Asked in the first-run questions: the lowest pay worth showing jobs for and the pay aimed for, a year, in the currency
of the country the person lives in (or one they choose). Older profiles hold rupees under salary_*_inr_annual and keep
working. Conversions are rough and always shown as approximate.
"""
import re

# Rough value of one unit in rupees, for comparing; not for quoting pay to anyone.
APPROX_INR = {"INR": 1, "USD": 84, "AED": 23, "SGD": 63, "EUR": 91, "GBP": 107, "SAR": 22.4, "QAR": 23, "OMR": 218,
              "BHD": 223, "KWD": 274, "MYR": 18, "AUD": 55, "CAD": 61, "NZD": 50, "CHF": 95, "JPY": 0.56, "KES": 0.65,
              "NGN": 0.055, "ZAR": 4.6, "PKR": 0.3, "BDT": 0.7, "LKR": 0.28, "NPR": 0.625, "PHP": 1.45,
              "IDR": 0.0052, "EGP": 1.7, "JOD": 118, "HKD": 10.8, "CNY": 11.7}

# The currency of each country eligibility.authorized() may name.
COUNTRY_CURRENCY = {"India": "INR", "UAE": "AED", "United States": "USD", "United Kingdom": "GBP", "Europe": "EUR",
                    "Singapore": "SGD", "Saudi Arabia": "SAR", "Qatar": "QAR", "Oman": "OMR", "Bahrain": "BHD",
                    "Kuwait": "KWD", "Malaysia": "MYR", "Philippines": "PHP", "Indonesia": "IDR", "Japan": "JPY",
                    "Australia": "AUD", "Canada": "CAD", "Egypt": "EGP", "Jordan": "JOD", "Kenya": "KES",
                    "Nigeria": "NGN", "South Africa": "ZAR", "Pakistan": "PKR", "Bangladesh": "BDT", "Sri Lanka": "LKR",
                    "Nepal": "NPR", "New Zealand": "NZD", "Switzerland": "CHF", "Hong Kong": "HKD", "China": "CNY"}


def home_currency(profile: dict) -> str:
    from .eligibility import authorized
    return COUNTRY_CURRENCY.get(authorized(profile)[0], "INR")


def wanted(profile: dict) -> tuple[str, float, float]:
    """(currency, lowest, target) a year. The currency chosen, else the home country's; amounts 0 when not given."""
    prefs = profile.get("preferences") or {}
    if prefs.get("salary_currency"):
        cur = prefs["salary_currency"].upper()
        return cur, float(prefs.get("salary_min_annual") or 0), float(prefs.get("salary_target_annual") or 0)
    if prefs.get("salary_min_inr_annual") or prefs.get("salary_target_inr_annual"):  # older profiles: rupees
        return "INR", float(prefs.get("salary_min_inr_annual") or 0), float(prefs.get("salary_target_inr_annual") or 0)
    return home_currency(profile), 0.0, 0.0


def keep(prefs: dict, currency: str, low: float, target: float) -> None:
    """Save the wanted pay; the older rupee fields go, so there is one answer."""
    prefs["salary_currency"] = currency.upper()
    prefs["salary_min_annual"] = round(low or 0)
    prefs["salary_target_annual"] = round(max(target or 0, low or 0))
    prefs.pop("salary_min_inr_annual", None)
    prefs.pop("salary_target_inr_annual", None)


def convert(amount: float, from_cur: str, to_cur: str) -> float | None:
    """Roughly, or None for a currency Elakku doesn't know."""
    a, b = APPROX_INR.get((from_cur or "").upper()), APPROX_INR.get((to_cur or "").upper())
    return amount * a / b if a and b else None


def show(amount: float, currency: str) -> str:
    """'₹6.5 LPA' for rupees, as Indian postings say it; 'AED 120,000' otherwise."""
    if currency.upper() == "INR":
        return f"₹{amount / 1e5:.1f} LPA"
    return f"{currency.upper()} {amount:,.0f}"


def as_typed(amount: float, currency: str) -> str:
    """The amount as the person would type it back: lakhs for rupees ('6.5'), whole for others ('120,000')."""
    if not amount:
        return ""
    return f"{amount / 1e5:.5f}".rstrip("0").rstrip(".") if currency.upper() == "INR" else f"{amount:,.0f}"


def read(text: str, currency: str) -> int:
    """What the person typed, a year: '6.5' or '6.5 LPA' lakhs for rupees; '120000', '120,000', '120k' or '1.2m' for
    any currency. A plain number under 1,000 is lakhs for rupees and thousands for others. Blank -> 0."""
    t = re.sub(r"[₹$€£,]|\b[a-z]{3}\b(?=\s*\d)", "", (text or "").lower()).strip()  # "AED 120,000", "₹6.5"
    if not t:
        return 0
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(k|thousand|lpa|l|lakhs?|lacs?|cr|crores?|m|mn|million)?\s*(a year|per year|/\s*yr|pa)?", t)
    if not m:
        raise ValueError(f"'{text}' is not an amount")
    n, unit = float(m.group(1)), m.group(2) or ""
    if unit in ("k", "thousand"):
        n *= 1_000
    elif unit in ("cr", "crore", "crores"):
        n *= 10_000_000
    elif unit in ("m", "mn", "million"):
        n *= 1_000_000
    elif unit:
        n *= 100_000
    elif n < 1000:
        n *= 100_000 if currency.upper() == "INR" else 1_000
    return round(n)
