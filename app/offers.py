"""Offers: what a CTC means in your hand each month, offers side by side in your own currency, and a negotiation script.

Indian offers get a take-home estimate under the new tax regime. Gulf offers are paid without income tax, so the
monthly figure is close to what arrives; elsewhere the figure is before tax, and says so. Offers in other currencies
are converted roughly to yours (app/pay.py) so they can be ranked. Companies split CTC differently, so every
assumption (basic pay, PF, gratuity, professional tax) is shown and can be changed. The negotiation script
uses only true facts: your profile, the job, and offers you actually have in Elakku.
"""
import json
from dataclasses import asdict, dataclass

from .interview import _a
from .letters import _join, _matching
from .profile import experience_phrase

TAX_YEAR = "FY 2025-26"  # new-regime slabs from the 2025 Budget; check for later changes
SLABS = [(400000, 0.0), (800000, 0.05), (1200000, 0.10), (1600000, 0.15), (2000000, 0.20), (2400000, 0.25),
         (float("inf"), 0.30)]
STANDARD_DEDUCTION = 75000
REBATE_UP_TO = 1200000  # section 87A: no tax up to this taxable income, with marginal relief just above
CESS = 0.04
PF_RATE, PF_WAGE_CAP = 0.12, 15000 * 12  # many employers pay PF only on the first ₹15,000 of monthly basic
GRATUITY_RATE = 0.0481
DEFAULT_BASIC_SHARE = 0.40
DEFAULT_PROFESSIONAL_TAX = 2500  # Tamil Nadu; differs by state, nil in some


@dataclass
class Offer:
    ctc: float = 0                 # total cost to company per year, ₹
    variable: float = 0            # bonus / variable part of the CTC per year (not guaranteed)
    basic: float = 0               # basic pay per year; 0 = assume 40% of fixed pay
    pf_in_ctc: bool = True         # employer PF counted inside the CTC
    pf_full_basic: bool = False    # PF on the whole basic instead of the ₹15,000/month cap
    gratuity_in_ctc: bool = False  # gratuity counted inside the CTC
    professional_tax: float = DEFAULT_PROFESSIONAL_TAX
    currency: str = "INR"
    joining: str = ""              # joining date as written
    deadline: str = ""             # reply-by date as written
    notes: str = ""


def load(job) -> Offer | None:
    data = json.loads(job.offer_json) if getattr(job, "offer_json", "") else None
    if not data:
        return None
    return Offer(**{k: v for k, v in data.items() if k in Offer.__dataclass_fields__})


def dump(offer: Offer) -> str:
    return json.dumps(asdict(offer))


def income_tax(taxable: float) -> float:
    """New-regime tax with the 87A rebate, marginal relief and 4% cess."""
    tax, lower = 0.0, 0.0
    for upper, rate in SLABS:
        if taxable > lower:
            tax += (min(taxable, upper) - lower) * rate
        lower = upper
    if taxable <= REBATE_UP_TO:
        tax = 0.0
    else:
        tax = min(tax, taxable - REBATE_UP_TO)  # marginal relief: never pay more tax than income above the limit
    return round(tax * (1 + CESS))


def take_home(o: Offer) -> dict:
    """Yearly and monthly money in hand, with each deduction listed. India only."""
    fixed = max(o.ctc - o.variable, 0)
    basic = o.basic or round(fixed * DEFAULT_BASIC_SHARE)
    pf = round(PF_RATE * (basic if o.pf_full_basic else min(basic, PF_WAGE_CAP)))
    employer_pf = pf if o.pf_in_ctc else 0
    gratuity = round(GRATUITY_RATE * basic) if o.gratuity_in_ctc else 0
    gross = fixed - employer_pf - gratuity  # salary actually paid out over the year, before deductions
    tax = income_tax(max(gross - STANDARD_DEDUCTION, 0))
    in_hand = gross - pf - o.professional_tax - tax
    with_variable = gross + o.variable
    tax_var = income_tax(max(with_variable - STANDARD_DEDUCTION, 0))
    return {
        "fixed": fixed, "basic": basic, "basic_assumed": not o.basic, "employer_pf": employer_pf, "gratuity": gratuity,
        "gross": gross, "employee_pf": pf, "professional_tax": o.professional_tax, "tax": tax,
        "in_hand_year": in_hand, "in_hand_month": round(in_hand / 12),
        "variable_in_hand": round(o.variable - (tax_var - tax)) if o.variable else 0,
        "savings_pf": pf + (pf if o.pf_in_ctc else 0),  # goes to your PF account, not lost
    }


NO_INCOME_TAX = {"AED", "SAR", "QAR", "OMR", "BHD", "KWD"}  # the Gulf: no personal income tax on salaries


def monthly(o: Offer) -> tuple[float, str]:
    """(a month in the offer's currency, what it is): take-home for India, gross elsewhere."""
    if o.currency == "INR":
        return take_home(o)["in_hand_month"], "in hand"
    return o.ctc / 12, "in hand (no income tax there)" if o.currency in NO_INCOME_TAX else "before tax"


def compare(jobs: list, mine: str = "INR") -> list[dict]:
    """Every job with offer details, best a month first, compared in your own currency (`mine`)."""
    from . import pay
    rows = []
    for j in jobs:
        o = load(j)
        if not o or not o.ctc:
            continue
        month, kind = monthly(o)
        rows.append({"job": j, "offer": o, "pay": take_home(o) if o.currency == "INR" else None, "month": month,
                     "kind": kind, "mine": pay.convert(month, o.currency, mine), "my_currency": mine})
    rows.sort(key=lambda r: -(r["mine"] if r["mine"] is not None else -1))
    return rows


def deadline_day(o: Offer, today=None):
    """The reply-by date as a date, when it's written clearly enough ('20 Dec', '2026-12-20'); None otherwise."""
    from datetime import date
    from .notify import read_when
    when = read_when(o.deadline or "", today)
    return date.fromisoformat(when[:10]) if when else None


def lakh(n: float) -> str:
    return f"₹{n / 100000:.2f}".rstrip("0").rstrip(".") + " LPA"


def amount(n: float, currency: str) -> str:
    """₹5.5 LPA for rupees, AED 120,000 for others."""
    return lakh(n) if currency == "INR" else f"{currency} {n:,.0f}"


def negotiation(job, offer: Offer, profile: dict, others: list[dict]) -> dict:
    """A short, honest reply to an offer: ask for your expected pay if the offer is below it, mention a better
    offer only if you really have one, otherwise ask about joining bonus and review timing."""
    comp = profile.get("compensation") or {}
    expected = comp.get("expected_india_min_annual") or 0
    skills = _matching(profile, job)[:3]
    role = profile.get("current_designation") or "developer"
    why = f"With {experience_phrase(profile)} of hands-on work as {_a(role)}" + (f" with {_join(skills)}" if skills else "")
    better = next((r for r in others if r["job"].id != job.id and r["offer"].currency == offer.currency
                   and r["offer"].ctc > offer.ctc), None)
    asks = []
    from .pay import home_currency
    expected = expected if offer.currency == home_currency(profile) else 0  # your expectation is in your home currency
    if expected and offer.ctc < expected:
        asks.append(f"I was hoping for {'a CTC of ' if offer.currency == 'INR' else ''}{amount(expected, offer.currency)}. "
                    "Is there room to bring the offer closer to that?")
    if better:
        asks.append(f"For transparency, I also have an offer at {amount(better['offer'].ctc, offer.currency)}. "
                    f"{job.company} is where I'd rather be, so I wanted to ask before deciding.")
    if not asks:
        asks.append("The offer works for me. Could you tell me when the first salary review happens, and whether a joining "
                    "bonus is possible?")
    text = (f"Hi,\n\nThank you for the offer for the {job.title} role. I'm glad about the chance to join {job.company}.\n\n"
            f"{why}, I'm confident I can contribute from the first weeks. " + " ".join(asks) +
            "\n\nI'm happy to talk it over on a call.\n\nRegards,\n" + profile.get("name", ""))
    tips = ["Reply within a day or two, politely, by email or call.",
            "Ask once, with one number. Don't invent other offers; recruiters often check.",
            "Get the final CTC break-up in writing before you resign or accept."]
    if offer.variable:
        tips.append("Ask how the variable pay was actually paid out last year; it is not guaranteed.")
    return {"text": text, "tips": tips, "below_expected": bool(expected and offer.ctc < expected), "expected": expected}
