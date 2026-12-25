"""Matching by meaning: how close a job is to your own work, not only which words they share ("ERP rollout" and
"Odoo implementation" are close; "Sales executive" isn't).

A small open model (BAAI's bge-small-en-v1.5, 34 MB, run on the CPU with ONNX Runtime) turns your profile and each
job into a list of numbers; the match is how close the two are (cosine, 0–1). It runs only in the daily search and
the jobs command, never inside a web page, and each job keeps its result in `Job.meaning`. The model is downloaded
from Hugging Face once, into its shared download cache.

The match is shown on every job as one explained line. It doesn't change the score until it has been measured
against your own Yes and No decisions (app/eval_matching.py).
"""
import hashlib
import json
import re

from sqlalchemy.orm import Session

from .config import DATA_DIR, log
from .db import Job

MODEL_REPO, MODEL_FILE = "Xenova/bge-small-en-v1.5", "onnx/model_quantized.onnx"
STATE = DATA_DIR / "meaning.json"  # which profile the stored matches were worked out for
JOB_CHARS = 2500  # the start of a posting says what the job is; the model reads 512 word-pieces at most
# What a match means, from how this model spread its numbers on 78 full Odoo/ERP postings (8 Dec 2026): the top
# quarter is "very close", above the median "close", the next quarter "related".
LEVELS = [(0.81, "very close to your work"), (0.75, "close to your work"), (0.69, "related to your work"), (0.0, "far from your work")]
ENOUGH = 300  # characters of the job's own text; an alert email's title alone says too little

_model = None


def _load():
    global _model
    if _model is None:
        import onnxruntime as ort
        from huggingface_hub import hf_hub_download
        from tokenizers import Tokenizer
        # Hugging Face's own download cache (~/.cache/huggingface): one copy for the whole server, outside every
        # account's folder, so it's never part of an account's saved copies.
        tok = Tokenizer.from_file(hf_hub_download(MODEL_REPO, "tokenizer.json"))
        tok.enable_truncation(512)
        tok.enable_padding()
        session = ort.InferenceSession(hf_hub_download(MODEL_REPO, MODEL_FILE),
                                       providers=["CPUExecutionProvider"])
        _model = (tok, session)
    return _model


def embed(texts: list[str]) -> list[list[float]]:
    """Each text as a unit-length vector (the model's first token, as bge is trained)."""
    import numpy as np
    tok, session = _load()
    out = []
    for i in range(0, len(texts), 16):  # a few at a time: little memory on a small server
        enc = tok.encode_batch(texts[i:i + 16])
        ids = np.array([e.ids for e in enc], dtype=np.int64)
        feed = {"input_ids": ids, "attention_mask": np.array([e.attention_mask for e in enc], dtype=np.int64),
                "token_type_ids": np.zeros_like(ids)}
        vec = session.run(None, feed)[0][:, 0]
        out += (vec / np.linalg.norm(vec, axis=1, keepdims=True)).tolist()
    return out


def profile_text(profile: dict) -> str:
    """Your work in a few hundred words: titles, roles you want, summary, job lines, projects and skills."""
    parts = [profile.get("current_designation") or "", ", ".join((profile.get("preferences") or {}).get("target_roles") or []),
             profile.get("summary") or ""]
    for job in profile.get("employment") or []:
        parts.append(job.get("title") or "")
        parts += [h.get("text") if isinstance(h, dict) else str(h) for h in job.get("highlights") or []]
    parts += [p.get("summary") or "" for p in profile.get("projects") or []]
    parts.append(", ".join(s for g in (profile.get("skills") or {}).values() for s in g))
    return "\n".join(p for p in parts if p)


def job_text(job: Job) -> str:
    text = re.sub(r"\s+", " ", job.description or "")[:JOB_CHARS]
    return f"{job.title}\n{text}"


def level(job: Job) -> str:
    """The match in words, or why there isn't one."""
    if job.meaning is None:
        return ""
    if len((job.description or "").strip()) < ENOUGH:
        return "not enough of the job's text yet"
    return next(label for floor, label in LEVELS if job.meaning >= floor)


def update(db: Session, profile: dict, limit: int = 2000) -> int:
    """Work out the match for jobs that don't have one yet, or for all of them when the profile changed.
    Returns how many were worked out. Never raises: a missing model just leaves the matches empty."""
    key = hashlib.sha256(profile_text(profile).encode()).hexdigest()[:16]
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    changed = state.get("profile") != key or state.get("model") != MODEL_REPO
    jobs = [j for j in db.query(Job).all() if changed or j.meaning is None][:limit]
    if not jobs:
        return 0
    try:
        me, *vecs = embed([profile_text(profile)] + [job_text(j) for j in jobs])
    except Exception as e:  # no network for the first download, or the runtime missing: try again next time
        log.warning("Meaning match skipped: %s", e)
        return 0
    for job, vec in zip(jobs, vecs):
        job.meaning = round(sum(a * b for a, b in zip(me, vec)), 4)
    db.commit()
    STATE.write_text(json.dumps({"profile": key, "model": MODEL_REPO}))
    log.info("Meaning match worked out for %d job(s)", len(jobs))
    return len(jobs)
