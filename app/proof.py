"""Proof of an application sent through an employer's form: after you press Submit, the browser extension sends the
text the page then shows and a screenshot of it. Elakku reads whether the page confirmed the application ("Thank you
for applying", "Application received"…) and keeps both with the job, so you can show what you sent and when (the
idea of AIHawk's submit-and-verify, MIT: check the page after sending, keep proof, never resend an unconfirmed one).
"""
import base64
import re
from datetime import datetime

from .config import OUTPUT_DIR
from .db import Job

CONFIRMED = re.compile(
    r"thank(s| you)( so much)? for (applying|your (application|interest|submission))|application (has been |was )?"
    r"(received|submitted|sent|complete)|we('ve| have) received your application|we have your (application|enquiry|details)|successfully (submitted|applied|sent)|"
    r"you('ve| have) (successfully )?applied|your application (is|has been) (in|on its way|under review)|"
    r"bewerbung (ist )?(eingegangen|erhalten)|vielen dank für ihre bewerbung|candidature (a bien été )?(envoyée|reçue)",
    re.I)
ERROR = re.compile(r"\b(required|is invalid|please (fill|complete|correct)|error|try again|couldn'?t be submitted)\b", re.I)
MAX_IMAGE = 3_000_000  # bytes of JPEG


def confirmed(text: str) -> bool:
    """The page thanked you / said the application arrived, and doesn't show form errors."""
    head = (text or "")[:4000]
    return bool(CONFIRMED.search(head)) and not (ERROR.search(head) and not CONFIRMED.search(head[:600]))


def save(db, job: Job, text: str, image_b64: str = "", new: str | None = None) -> bool:
    """Keep the page's text (the start of it) and screenshot with the job. Returns whether it confirmed the application.
    `new`: only what the page showed after Submit (judged on its own, so the rest of a long page can't mislead)."""
    text = re.sub(r"\s+", " ", text or "").strip()
    job.proof_text = text[:1500]
    job.proof_confirmed = 1 if confirmed(new if new else text) else 0
    try:
        data = base64.b64decode(image_b64.split(",", 1)[-1]) if image_b64 else b""
    except ValueError:  # not base64: keep the text only
        data = b""
    if data[:3] == b"\xff\xd8\xff" and len(data) <= MAX_IMAGE:  # a JPEG, and not a huge one
        folder = OUTPUT_DIR / "proof"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"job-{job.id}-{datetime.now():%Y%m%d-%H%M%S}.jpg"
        path.write_bytes(data)
        job.proof_image = str(path.relative_to(OUTPUT_DIR))
    db.commit()
    return bool(job.proof_confirmed)
