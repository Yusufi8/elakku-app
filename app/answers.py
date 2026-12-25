"""Answer memory: your answers to application-form questions, so a question asked again on another form is filled
the way you answered it before (the idea from open-source autofill tools: OpenJobAutofill, job-autofill-india,
application-autofill, all MIT; written for Elakku).

- Learned only from what you typed or chose yourself, when you press Next or Submit (the extension sends it).
- Matched by the question's meaning in words: the same wording, one wording inside the other, or close wording
  (difflib ratio >= 0.8). A question saying "not" never takes the answer to one that doesn't, and the reverse.
- An answer about one employer ("Why do you want to work at Acme?", "Have you worked for us before?") is kept for
  that employer only; the rest fit every form.
- Never learned or filled: diversity, health, age, ID numbers, passwords, criminal record, consents and
  signatures. Those are always yours to answer on the form.
- When two saved answers fit a question equally well but differ, nothing is filled.
"""
import re
import unicodedata
from datetime import datetime
from difflib import SequenceMatcher

from sqlalchemy.orm import Session

from .db import Answer

CLOSE = 0.8            # how alike two wordings must be (difflib ratio of the normalised questions)
MAX_ANSWER = 3000

# Never learned, never filled.
SENSITIVE = re.compile(
    r"\b(gender|sex|sexual|pronouns?|race|racial|ethnic\w*|disab\w*|veteran|religio\w*|caste|marital|pregnan\w*|"
    r"health|medical|date of birth|birth ?date|dob|age|nationality|citizenship number|passport|aadhaa?r|pan( card| number)?|"
    r"ssn|social security|national (id|insurance)|tax id|bank|account number|ifsc|password|pin|otp|captcha|criminal|"
    r"convict\w*|arrest\w*|signature|sign here|i (agree|consent|confirm|certify|acknowledge|declare|accept)|"
    r"terms|privacy|gdpr|data protection)\b", re.I)
# Filled from your profile already (app/extension_api.py fill): not worth keeping twice.
PROFILE = re.compile(
    r"^(e-?mail( address)?|phone( number)?|mobile( number)?|(first|last|full|given|family|middle) ?name|name|surname|"
    r"linkedin( profile| url)?|github( profile| url)?|portfolio|website|city|location|resume|cv|cover letter)$", re.I)
# About one employer: kept for that employer only.
COMPANY = re.compile(
    r"\b(why (do you want to |would you like to )?(work|join)|why (us|this company)|about (us|our company)|"
    r"(worked|employed) (for|at|with) (us|this company)|previously (applied|worked)|how did you (hear|find|learn)|"
    r"referr\w*|who referred)\b", re.I)
NEGATIVE = re.compile(r"\b(not|never|don'?t|doesn'?t|won'?t|without|unable)\b", re.I)  # not "no" ("phone no.")


def normalise(question: str) -> str:
    """Lower case, no accents, no "*", "(optional)", "(required)", punctuation or extra spaces."""
    q = unicodedata.normalize("NFKD", question or "").encode("ascii", "ignore").decode().lower()
    q = re.sub(r"\((optional|required|mandatory)\)|\*", " ", q)
    q = re.sub(r"[^a-z0-9+#]+", " ", q)
    return re.sub(r"\s+", " ", q).strip()[:500]


def sensitive(question: str) -> bool:
    return bool(SENSITIVE.search(normalise(question)))


def _negative(key: str) -> bool:
    return bool(NEGATIVE.search(key))


def _likeness(a: str, b: str) -> float:
    """1.0 the same wording; 0.9 one inside the other (the shorter at least 3 words); else difflib's ratio."""
    if a == b:
        return 1.0
    short, long_ = sorted((a, b), key=len)
    if len(short.split()) >= 3 and f" {short} " in f" {long_} ":
        return 0.9
    return SequenceMatcher(None, a, b).ratio()


def _fits(answer: str, options: list[str]) -> str | None:
    """The option this answer picks ("" options mean a free-text box: any answer fits)."""
    if not options:
        return answer
    want = normalise(answer)
    for o in options:
        if normalise(o) == want:
            return o
    for o in options:  # "Yes" for "Yes, I am authorised"
        if normalise(o).startswith(want + " ") or want.startswith(normalise(o) + " "):
            return o
    return None


def match(db: Session, question: str, company: str = "", options: list[str] | None = None) -> str | None:
    """Your saved answer for this question (on a form from `company`), or None when there's none, it's ambiguous,
    the question is one never filled, or the answer isn't one of the form's `options`."""
    key = normalise(question)
    if not key or sensitive(question) or PROFILE.match(key):
        return None
    company = (company or "").strip().lower()
    scored = []
    for a in db.query(Answer).all():
        if a.company and a.company.lower() != company:
            continue
        if _negative(a.key) != _negative(key):
            continue
        score = _likeness(key, a.key)
        if score >= CLOSE:
            picked = _fits(a.answer, options or [])
            if picked is not None:
                scored.append((score + (0.05 if a.company else 0), picked, a))
    if not scored:
        return None
    scored.sort(key=lambda s: (-s[0], -s[2].uses))
    best = scored[0]
    rivals = [s for s in scored[1:] if best[0] - s[0] < 0.03 and normalise(s[1]) != normalise(best[1])]
    return None if rivals else best[1]


def learn(db: Session, question: str, answer: str, company: str = "", scope: str | None = None) -> bool:
    """Keep (or update) your answer to this question. `scope` is the employer it's only for, when you chose it
    yourself; otherwise questions about the employer stay with `company`. Returns False for one never kept."""
    key, answer = normalise(question), (answer or "").strip()
    if not key or not answer or len(key) < 3 or sensitive(question) or PROFILE.match(key) or len(answer) > MAX_ANSWER:
        return False
    if scope is None:
        scope = (company or "").strip() if COMPANY.search(key) else ""
    scope = scope.strip()[:200]
    row = db.query(Answer).filter(Answer.key == key, Answer.company == scope).first()
    if row:
        if row.answer != answer:
            row.answer = answer
        row.uses += 1
        row.question = question.strip()[:500]
        row.updated_at = datetime.now()
    else:
        db.add(Answer(question=question.strip()[:500], key=key, answer=answer, company=scope))
    return True
