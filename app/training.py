"""Your own data, kept to learn from, and your own job-picking model (sprint 7, phase E).

    python -m app.training export <folder>   the training files for this account (run as the person, like the search)
    python -m app.training picker            train the job-picking model and say whether it beats today's score

**The data** (written to `<folder>`, then put by the server in the private Hugging Face dataset, `training/`):
- `jobs.jsonl`: each job (title, company, place, the posting's text, Elakku's score and its parts, how close it is to
  your work), what you decided (Yes, No, nothing yet) and what came of it (applied, a reply, an interview, an offer).
- `texts.jsonl`: what was written for you and kept: the CV you approved (its text), the AI's form answers, and the
  answers you gave on forms. The examples a writing model of our own would learn from.
- `picker.json` and `MODEL_CARD.md`: the job-picking model and how it measured.
Never in it: passwords, keys, your phone number or email address (any address or number in a text is replaced by
[email] or [phone]), or anything the answer memory never keeps (age, ID numbers, health…).

**The job-picking model** learns from your own Yes and No: how close a job is, in meaning, to the jobs you said Yes to
and to those you said No to (the bge-small model of app/meaning.py), mixed with today's score. It's measured on
decisions it didn't see (leave-one-out), and switched on only when it beats today's score by 0.02 or more with at least
30 Yes and 30 No; otherwise today's score keeps ranking. On 24 Dec 2026, with 19 Yes and 34 No, it didn't
(docs/decisions.md 53). Retrained every week with the export.
"""
import json
import re
import sys
from datetime import datetime
from pathlib import Path

from .config import DATA_DIR, log

PICKER = DATA_DIR / "picker.json"
NEED = 30          # Yes and No decisions each, before the model may be switched on
MARGIN = 0.02      # how much better than today's score it must rank, on decisions it didn't see
MIX = (0.3, 0.5, 0.7)  # weights of today's score tried in the blend

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
PHONE = re.compile(r"(?<!\w)(\+?\d[\d\s().-]{8,}\d)(?!\w)")


def scrub(text) -> str:
    """No email address or phone number in the training data."""
    return PHONE.sub("[phone]", EMAIL.sub("[email]", str(text or "")))


# --- the data -----------------------------------------------------------------------------------------------------

def _outcome(job) -> str:
    s = job.status or ""
    if s == "Offer":
        return "offer"
    if s.startswith("Interview"):
        return "interview"
    if s == "Recruiter Contacted":
        return "reply"
    if s == "Applied":
        return "applied"
    return ""


def job_rows(db) -> list[dict]:
    from .db import Job
    from .eval_matching import labels
    lab = labels(db)
    out = []
    for j in db.query(Job).all():
        try:
            parts = json.loads(j.score_json or "{}")
        except ValueError:
            parts = {}
        out.append({"id": j.id, "title": j.title, "company": j.company, "location": j.location or "",
                    "source": j.source or "", "posted": str(j.posted_date or ""), "found": str(j.created_at or "")[:19],
                    "description": scrub((j.description or "")[:6000]), "score": j.score, "score_parts": parts,
                    "meaning": j.meaning, "recommendation": j.recommendation or "",
                    "decision": {True: "yes", False: "no"}.get(lab.get(j.id), ""), "status": j.status,
                    "outcome": _outcome(j), "channel": j.apply_channel or ""})
    return out


def text_rows(db) -> list[dict]:
    from . import drafts
    from .db import Answer, Job
    out = []
    for j in db.query(Job).all():
        v = next((v for v in j.cv_versions if v.status == "Approved"), None)
        if v and v.doc_json:
            try:
                doc = json.loads(v.doc_json)
            except ValueError:
                doc = {}
            out.append({"kind": "approved_cv", "job_id": j.id, "job_title": j.title, "company": j.company,
                        "headline": (doc.get("header") or {}).get("headline", ""),
                        "text": scrub(_doc_text(doc))})
        for q, a in drafts.kept(j.id).items():
            out.append({"kind": "ai_form_answer", "job_id": j.id, "job_title": j.title, "company": j.company,
                        "question": q, "text": scrub(a)})
    for a in db.query(Answer).all():
        out.append({"kind": "your_form_answer", "question": a.question, "text": scrub(a.answer),
                    "company": getattr(a, "company", "") or ""})
    return out


def _doc_text(doc: dict) -> str:
    """A CV document's words, section by section (no contact line)."""
    lines = []

    def walk(x):
        if isinstance(x, str):
            if x.strip():
                lines.append(x.strip())
        elif isinstance(x, list):
            for i in x:
                walk(i)
        elif isinstance(x, dict):
            for k, v in x.items():
                if k not in ("contact", "links", "accent", "style", "id", "hidden"):
                    walk(v)
    walk({k: v for k, v in doc.items() if k != "header"})
    return "\n".join(lines)


def export(folder: Path) -> dict:
    """Write the training files into `folder`. Returns the counts."""
    from .db import SessionLocal
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    db = SessionLocal()
    try:
        jobs, texts = job_rows(db), text_rows(db)
    finally:
        db.close()
    for name, rows in (("jobs.jsonl", jobs), ("texts.jsonl", texts)):
        (folder / name).write_text("".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in rows))
    model = train_picker()
    (folder / "picker.json").write_text(json.dumps(model, indent=1))
    counts = {"jobs": len(jobs), "decided": sum(1 for r in jobs if r["decision"]),
              "yes": sum(1 for r in jobs if r["decision"] == "yes"), "no": sum(1 for r in jobs if r["decision"] == "no"),
              "texts": len(texts), "approved_cvs": sum(1 for t in texts if t["kind"] == "approved_cv"),
              "picker_active": model.get("active", False)}
    (folder / "MODEL_CARD.md").write_text(model_card(model, counts))
    return counts


def model_card(model: dict, counts: dict) -> str:
    when = datetime.now().strftime("%d %b %Y %H:%M")
    state = "**switched on**" if model.get("active") else "off (today's score ranks the jobs)"
    lines = [f"# Elakku training data and job-picking model ({when})", "",
             f"- Jobs: {counts['jobs']}; your decisions: {counts['decided']} ({counts['yes']} Yes, {counts['no']} No)",
             f"- Texts kept to learn from: {counts['texts']} ({counts['approved_cvs']} approved CVs)",
             f"- Job-picking model: {state}"]
    if model.get("score_auc") is not None:
        lines += ["", "| Ranking | How often a Yes job ranks above a No job (1.0 perfect, 0.5 a coin toss) |", "|---|---|",
                  f"| Today's score | {model['score_auc']:.3f} |"]
        lines += [f"| {name} | {auc:.3f} |" for name, auc in (model.get("tried") or {}).items()]
    lines += ["", f"Why: {model.get('why', '')}", "",
              "A small writing model of our own is trained from texts.jsonl once it has 200 approved texts: "
              "see training/finetune_writer.py in the code."]
    return "\n".join(lines) + "\n"


# --- the job-picking model ----------------------------------------------------------------------------------------

def _auc(scores, labels) -> float:
    from .eval_matching import auc
    return auc(list(zip(scores, labels)))


def train_picker() -> dict:
    """Train and measure; saved to data/picker.json. {"active", "why", "score_auc", "tried", "weight", "yes", "no"}."""
    from .db import Job, SessionLocal
    from .eval_matching import labels
    db = SessionLocal()
    try:
        lab = labels(db)
        jobs = [j for j in (db.get(Job, i) for i in lab) if j]
    finally:
        pass
    y = [lab[j.id] for j in jobs]
    yes, no = sum(y), len(y) - sum(y)
    model = {"active": False, "yes": yes, "no": no, "trained": datetime.now().isoformat(timespec="seconds")}
    if yes < 5 or no < 5:
        model["why"] = f"too few decisions to measure ({yes} Yes, {no} No)"
        db.close()
        _save(model)
        return model
    try:
        import numpy as np
        from . import meaning
        X = np.array(meaning.embed([meaning.job_text(j) for j in jobs]), dtype=float)
    except Exception as e:  # no model download possible: try again next week
        model["why"] = f"the meaning model isn't available ({type(e).__name__})"
        db.close()
        _save(model)
        return model
    db.close()
    X = X / np.maximum(np.linalg.norm(X, axis=1, keepdims=True), 1e-9)
    Y = np.array(y, dtype=bool)
    score = np.array([(j.score or 0) / 100 for j in jobs])
    score_auc = _auc(score.tolist(), y)
    tried = {}
    for w in MIX:
        pred = []
        for i in range(len(y)):  # leave one out: each decision is predicted by a model that never saw it
            m = np.ones(len(y), bool)
            m[i] = False
            if not Y[m].any() or not (~Y[m]).any():
                pred.append(score[i])
                continue
            closeness = X[i] @ X[m][Y[m]].mean(0) - X[i] @ X[m][~Y[m]].mean(0)
            pred.append(w * score[i] + (1 - w) * 5 * closeness)
        tried[f"{int(w * 100)}% today's score + {int((1 - w) * 100)}% closeness to your Yes/No"] = _auc(pred, y)
    best_name = max(tried, key=tried.get)
    best_w = MIX[list(tried).index(best_name)]
    model.update(score_auc=round(score_auc, 3), tried={k: round(v, 3) for k, v in tried.items()}, weight=best_w,
                 yes_centroid=X[Y].mean(0).round(5).tolist(), no_centroid=X[~Y].mean(0).round(5).tolist())
    gain = tried[best_name] - score_auc
    if yes < NEED or no < NEED:
        model["why"] = f"needs {NEED} Yes and {NEED} No first (has {yes} and {no}); best blend {tried[best_name]:.3f} vs {score_auc:.3f}"
    elif gain < MARGIN:
        model["why"] = f"doesn't beat today's score by {MARGIN} ({tried[best_name]:.3f} vs {score_auc:.3f})"
    else:
        model.update(active=True, why=f"beats today's score: {tried[best_name]:.3f} vs {score_auc:.3f}, measured on decisions it didn't see")
    _save(model)
    log.info("Job-picking model: %s", model["why"])
    return model


def _save(model: dict) -> None:
    PICKER.parent.mkdir(parents=True, exist_ok=True)
    PICKER.write_text(json.dumps(model))


def picker() -> dict | None:
    """The job-picking model when it's switched on, else None."""
    try:
        m = json.loads(PICKER.read_text())
    except (FileNotFoundError, ValueError):
        return None
    return m if m.get("active") else None


def rank(jobs: list) -> list:
    """The jobs best first by the job-picking model when it's on; otherwise unchanged."""
    m = picker()
    if not m or not jobs:
        return jobs
    try:
        import numpy as np
        from . import meaning
        X = np.array(meaning.embed([meaning.job_text(j) for j in jobs]), dtype=float)
        X = X / np.maximum(np.linalg.norm(X, axis=1, keepdims=True), 1e-9)
        yes, no, w = np.array(m["yes_centroid"]), np.array(m["no_centroid"]), m["weight"]
        keys = [w * ((j.score or 0) / 100) + (1 - w) * 5 * float(x @ yes - x @ no) for j, x in zip(jobs, X)]
    except Exception as e:
        log.info("Job-picking model not used: %s", type(e).__name__)
        return jobs
    return [j for _, j in sorted(zip(keys, jobs), key=lambda p: -p[0])]


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "export" and len(sys.argv) > 2:
        print(json.dumps(export(Path(sys.argv[2]))))
    elif cmd == "picker":
        m = train_picker()
        print(m.get("why"), {k: m.get(k) for k in ("score_auc", "tried")})
    else:
        print(__doc__)
        sys.exit(2)
