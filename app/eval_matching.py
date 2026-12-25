"""Does matching by meaning rank your Yes jobs above your No jobs better than today's score? Measured on your own
decisions, never guessed:

    python -m app.eval_matching

Yes: jobs you approved a CV for, applied to or shortlisted. No: jobs you said No to. For each way of ranking
(today's score, the meaning match alone, and the two together at a few weights) it prints the chance that a random
Yes job ranks above a random No job (1.0 perfect, 0.5 a coin toss). Needs 10 of each.
"""
import json
import sys

from .db import Feedback, Job, SessionLocal, StatusChange

YES_STATUSES = {"Approved", "Applied", "Interview Scheduled", "Interviewing", "Offer", "Shortlisted"}
NEED = 10


def labels(db) -> dict[int, bool]:
    """Job id -> True (you wanted it) or False (you said No). A later No wins over an earlier Yes."""
    out = {}
    for sc in db.query(StatusChange).filter(StatusChange.to_status.in_(YES_STATUSES)).all():
        out[sc.job_id] = True
    for f in db.query(Feedback).filter(Feedback.kind == "shortlisted").all():
        out[f.job_id] = True
    for f in db.query(Feedback).filter(Feedback.kind == "not_interested").all():
        out[f.job_id] = False
    return out


def auc(pairs: list[tuple[float, bool]]) -> float:
    """The chance a Yes ranks above a No (ties count half)."""
    yes = [v for v, y in pairs if y]
    no = [v for v, y in pairs if not y]
    wins = sum((a > b) + 0.5 * (a == b) for a in yes for b in no)
    return wins / (len(yes) * len(no))


def main(argv: list[str]) -> int:
    db = SessionLocal()
    lab = labels(db)
    jobs = [j for j in db.query(Job).filter(Job.id.in_(list(lab))).all() if j.meaning is not None]
    yes, no = sum(lab[j.id] for j in jobs), sum(not lab[j.id] for j in jobs)
    if yes < NEED or no < NEED:
        print(f"Not enough decisions yet: {yes} Yes and {no} No with a meaning match (need {NEED} of each). "
              "Swipe through more jobs, then run this again.")
        return 0
    lo = min(j.meaning for j in jobs)
    hi = max(j.meaning for j in jobs)
    scaled = lambda j: 100 * (j.meaning - lo) / ((hi - lo) or 1)  # the meaning match on the score's 0-100 scale
    print(f"{yes} Yes and {no} No jobs.")
    print(f"  today's score            {auc([(j.score or 0, lab[j.id]) for j in jobs]):.3f}")
    print(f"  meaning match alone      {auc([(j.meaning, lab[j.id]) for j in jobs]):.3f}")
    for w in (0.1, 0.2, 0.3):
        mixed = [((1 - w) * (j.score or 0) + w * scaled(j), lab[j.id]) for j in jobs]
        print(f"  score + {int(w * 100)}% meaning       {auc(mixed):.3f}")
    print("Keep the meaning match in the score only if a mix beats today's score clearly (by 0.03 or more).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
