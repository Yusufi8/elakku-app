"""Forms filled without the laptop: the online Elakku sends a form task to Elakku's small Cloudflare Worker
(deploy/cloudflare-forms/), which runs the same filler in Cloudflare's free browser (10 browser-minutes a day: about
ten applications, each a preview and a submit). Used only when the laptop isn't on; the laptop stays first, because
it's a real browser on a home connection, and some sites refuse Cloudflare's.

    ELAKKU_BROWSER_URL     https://elakku-forms.<your-name>.workers.dev
    ELAKKU_BROWSER_SECRET  the same long random text as the Worker's ELAKKU_SECRET
"""
import os
import threading

import httpx

from .config import log


def configured() -> bool:
    return bool(os.environ.get("ELAKKU_BROWSER_URL") and os.environ.get("ELAKKU_BROWSER_SECRET"))


def dispatch(task_id: int) -> bool:
    """Run this queued task in the cloud browser now (in the background), when it's set up and the laptop is off.
    Returns whether it was sent there."""
    from . import approve
    if not configured() or approve.laptop_on():
        return False
    task = approve.take_task(task_id)
    if not task:
        return False
    threading.Thread(target=_run, args=(task,), daemon=True, name=f"cloud-form-{task_id}").start()
    return True


def _run(task: dict) -> None:
    from . import approve, autoapply
    from .db import SessionLocal
    db = SessionLocal()
    try:
        payload = approve.task_payload(db, task)
        if not payload:
            return
        t = payload["task"]
        body = {"url": t["url"], "data": payload["fill"], "yours": t.get("answers") or {}, "title": t.get("title") or "",
                "send": task["kind"] == "submit", "cv": payload.get("cv"), "page_js": autoapply.PAGE_JS.read_text()}
        try:
            r = httpx.post(os.environ["ELAKKU_BROWSER_URL"].rstrip("/"), json=body, timeout=150,
                           headers={"X-Elakku-Secret": os.environ["ELAKKU_BROWSER_SECRET"]})
            r.raise_for_status()
            result = r.json()
        except (httpx.HTTPError, ValueError) as e:
            log.warning("Cloud browser: the form for job %s failed: %s", task["job_id"], e)
            result = {"url": t["url"], "filled": [], "ask": [], "picture": "", "submitted": False,
                      "blockers": ["The online form filler didn't answer. Try again, or send it by email."],
                      "reasons": ["the online form filler didn't answer"]}
        approve.task_result(db, task["id"], result)
    finally:
        db.close()
