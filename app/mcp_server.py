"""Elakku as an MCP server, so Claude Desktop, ChatGPT and other AI apps can use it.

The assistant can search and read your jobs, see what's due today, read your profile, add a job you
found, update a job's status, build a tailored CV draft and check its keyword match. It can't send,
submit or apply to anything: those tools don't exist. CVs it builds wait for your review as usual.

  Claude Desktop / Codex (local, recommended):  .venv/bin/python -m app.mcp_server
  ChatGPT (needs a tunnel, see README):         .venv/bin/python -m app.mcp_server --http --port 8765
                                                (requires ELAKKU_MCP_TOKEN; clients send it as a Bearer token)
"""
import argparse
import json
import os
import secrets

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from . import cvdoc
from .db import STATUSES, Job, SessionLocal, init_db
from .profile import experience_phrase, load_profile
from .signals import job_flags
from .services import add_job as _add_job, change_status
from .tracking import today_queue

READ = ToolAnnotations(readOnlyHint=True, openWorldHint=False)
LOCAL_WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, openWorldHint=False)

mcp = FastMCP(
    "Elakku",
    instructions=(
        "Elakku is the user's local job-search assistant. Use it to find and compare jobs, see what needs doing "
        "today, and prepare truthful tailored CVs. Facts about the user come only from get_profile; never invent "
        "experience, skills or numbers. Elakku never applies or sends messages: tell the user how to apply instead."
    ),
)


def _summary(j: Job) -> dict:
    return {"id": j.id, "title": j.title, "company": j.company, "location": j.location,
            "work_arrangement": j.work_arrangement, "score": j.score, "recommendation": j.recommendation,
            "status": j.status, "posted": str(j.posted_date or ""), "url": j.job_url, "source": j.source,
            "salary": j.salary_text, "follow_up": str(j.follow_up_date or "")}


def _db():
    init_db()
    return SessionLocal()


@mcp.tool(annotations=READ)
def search_jobs(query: str = "", status: str = "", min_score: int = 0, limit: int = 20) -> list[dict]:
    """Search saved jobs by words in the title, company or location, optionally by tracker status
    (e.g. "Discovered", "Applied") and minimum match score (0-100). Best matches first."""
    db = _db()
    try:
        q = db.query(Job)
        if query:
            like = f"%{query}%"
            q = q.filter(Job.title.ilike(like) | Job.company.ilike(like) | Job.location.ilike(like))
        if status:
            q = q.filter(Job.status == status)
        if min_score:
            q = q.filter(Job.score >= min_score)
        return [_summary(j) for j in q.order_by(Job.score.desc()).limit(max(1, min(limit, 100))).all()]
    finally:
        db.close()


@mcp.tool(annotations=READ)
def get_job(job_id: int) -> dict:
    """One job in full: description, the 100-point score breakdown with reasons, visa/eligibility notes,
    warnings (possible scam, old or reposted listing, notice period, degree, bond), tracker status and its CV versions."""
    db = _db()
    try:
        j = db.get(Job, job_id)
        if not j:
            return {"error": f"No job #{job_id}"}
        score = json.loads(j.score_json or "{}")
        return {**_summary(j), "description": j.description[:12000], "eligibility": j.eligibility_notes,
                "sponsorship": j.sponsorship, "experience_asked": j.experience_text,
                "score_breakdown": score.get("criteria", score),
                "warnings": [f["text"] for f in job_flags(j, load_profile())],
                "cv_versions": [{"version_id": v.id, "version": v.version, "status": v.status} for v in j.cv_versions],
                "notes": j.notes if hasattr(j, "notes") else ""}
    finally:
        db.close()


@mcp.tool(annotations=READ)
def today() -> dict:
    """What needs the user today: follow-ups due, approved CVs ready to apply with, CVs awaiting review,
    and the best new matches."""
    db = _db()
    try:
        return {k: [_summary(j) for j in v] for k, v in today_queue(db.query(Job).all()).items()}
    finally:
        db.close()


@mcp.tool(annotations=READ)
def get_profile() -> dict:
    """The user's master profile: the only allowed source of facts about them (jobs, lines, skills,
    education, preferences, notice period, salary answers, and things never to claim)."""
    p = load_profile()
    return {**p, "experience_counted": experience_phrase(p)}


@mcp.tool(annotations=LOCAL_WRITE)
def add_job(title: str, company: str, description: str, url: str = "", location: str = "") -> dict:
    """Save a job the user wants to track (pasted description). Elakku reads its skills, salary and
    visa wording and scores it. Duplicates are detected and not added twice."""
    db = _db()
    try:
        job, created = _add_job(db, Job(title=title.strip(), company=company.strip(), description=description,
                                        job_url=url.strip(), location=location.strip(), source="AI assistant"))
        return {"created": created, **_summary(job)}
    finally:
        db.close()


@mcp.tool(annotations=LOCAL_WRITE)
def set_status(job_id: int, status: str, note: str = "") -> dict:
    """Move a job on the user's tracker, e.g. to "Shortlisted", "Applied", "Interview Scheduled" or
    "Not Interested". Only record what the user says actually happened."""
    if status not in STATUSES:
        return {"error": f"Status must be one of: {', '.join(STATUSES)}"}
    db = _db()
    try:
        j = db.get(Job, job_id)
        if not j:
            return {"error": f"No job #{job_id}"}
        change_status(db, j, status, note or "via AI assistant")
        db.commit()
        return _summary(j)
    finally:
        db.close()


@mcp.tool(annotations=LOCAL_WRITE)
def build_cv(job_id: int) -> dict:
    """Build a tailored CV (1- and 2-page), cover letter and application answers for a job, from the
    profile only. The result waits for the user's review in Elakku; nothing is sent."""
    from .packages import generate_package
    db = _db()
    try:
        j = db.get(Job, job_id)
        if not j:
            return {"error": f"No job #{job_id}"}
        v = generate_package(db, j)
        doc = json.loads(v.doc_json)
        return {"version_id": v.id, "version": v.version, "status": v.status,
                "review_in_browser": f"http://127.0.0.1:{os.environ.get('ELAKKU_PORT', '8000')}/cv/{v.id}/edit",
                "keyword_match": cvdoc.keyword_match(doc, 2, j.description or "", load_profile())}
    finally:
        db.close()


@mcp.tool(annotations=READ)
def interview_prep(job_id: int) -> dict:
    """Interview prep for a job: a "tell me about yourself" answer, a question per skill the job asks
    for with the profile lines (E1, E2, …) that prove it, skills the user lacks (never claim them),
    practical answers (notice, salary, relocation, visa), questions to ask, and any saved AI questions.
    When you write more answers, use only the evidence lines and cite them."""
    from .interview import build
    db = _db()
    try:
        j = db.get(Job, job_id)
        if not j:
            return {"error": f"No job #{job_id}"}
        return {"job": _summary(j), **build(j, load_profile())}
    finally:
        db.close()


@mcp.tool(annotations=READ)
def get_cv(version_id: int, pages: int = 2) -> dict:
    """The text of a CV version (pages=1 for the 1-page version) and its keyword match against the job."""
    from .db import CVVersion
    db = _db()
    try:
        v = db.get(CVVersion, version_id)
        if not v or not v.doc_json:
            return {"error": f"No editable CV #{version_id}"}
        doc = json.loads(v.doc_json)
        return {"job_id": v.job_id, "status": v.status, "text": cvdoc.plain_text_view(cvdoc.view(doc, 1 if pages == 1 else 2)),
                "keyword_match": cvdoc.keyword_match(doc, pages, v.job.description or "", load_profile())}
    finally:
        db.close()


def _http_app(token: str):
    """Streamable HTTP with a required bearer token (for ChatGPT through a tunnel)."""
    from starlette.middleware.base import BaseHTTPMiddleware
    from starlette.responses import JSONResponse

    app = mcp.streamable_http_app()

    class TokenCheck(BaseHTTPMiddleware):
        async def dispatch(self, request, call_next):
            given = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
            if not secrets.compare_digest(given, token):
                return JSONResponse({"error": "unauthorized"}, status_code=401)
            return await call_next(request)

    app.add_middleware(TokenCheck)
    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Elakku MCP server")
    parser.add_argument("--http", action="store_true", help="serve streamable HTTP on /mcp instead of stdio")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not args.http:
        mcp.run("stdio")
        return
    token = os.environ.get("ELAKKU_MCP_TOKEN", "")
    if len(token) < 24:
        raise SystemExit("Set ELAKKU_MCP_TOKEN to a long random value first, e.g.:\n"
                         f"  export ELAKKU_MCP_TOKEN={secrets.token_urlsafe(32)}")
    import uvicorn
    uvicorn.run(_http_app(token), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
