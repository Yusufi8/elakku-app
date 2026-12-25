"""The MCP tools AI apps call, against a throwaway database."""
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app import mcp_server
from app.db import Base


@pytest.fixture(autouse=True)
def temp_db(monkeypatch):
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False},
                           poolclass=__import__("sqlalchemy.pool", fromlist=["StaticPool"]).StaticPool)
    Base.metadata.create_all(engine)
    monkeypatch.setattr(mcp_server, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(mcp_server, "init_db", lambda: None)


def test_add_search_status_flow():
    added = mcp_server.add_job("Odoo Developer", "Acme", "Odoo 16, Python, PostgreSQL. Remote India.", "https://acme.example/jobs/1")
    assert added["created"] and added["score"] is not None
    again = mcp_server.add_job("Odoo Developer", "Acme", "Odoo 16, Python, PostgreSQL. Remote India.", "https://acme.example/jobs/1")
    assert not again["created"] and again["id"] == added["id"]
    assert [j["id"] for j in mcp_server.search_jobs("odoo")] == [added["id"]]
    assert mcp_server.set_status(added["id"], "Shortlisted")["status"] == "Shortlisted"
    assert "error" in mcp_server.set_status(added["id"], "Hired by magic")
    assert mcp_server.get_job(added["id"])["title"] == "Odoo Developer"
    assert "error" in mcp_server.get_job(999)


def test_no_tool_can_send_or_apply():
    import asyncio
    names = {t.name for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert names == {"search_jobs", "get_job", "today", "get_profile", "add_job", "set_status", "build_cv", "get_cv", "interview_prep"}
    assert not any(w in n for n in names for w in ("send", "apply", "submit", "email"))
