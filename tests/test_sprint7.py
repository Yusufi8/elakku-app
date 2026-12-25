"""Sprint 7: the hiring address found by itself, the one-tap route, bounces, the CV queue cap, the training export and
the job-picking model, and the Telegram assistant that can prepare but never send."""
import json
from types import SimpleNamespace

import pytest

from app import routes


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(routes, "STORE", tmp_path / "routes.json")


def job(**kw):
    base = dict(id=1, title="Odoo Developer", company="Geotechnosoft", job_url="https://www.shine.com/jobs/x/1",
                apply_url="", description="We build Odoo apps.", location="Chennai")
    return SimpleNamespace(**{**base, **kw})


# --- reading pages ------------------------------------------------------------------------------------------------

def test_addresses_are_read_however_a_page_writes_them():
    cf = "".join(f"{b:02x}" for b in [0x42] + [ord(c) ^ 0x42 for c in "jobs@acme.in"])
    page = (f'<a href="mailto:HR@Acme.in?subject=CV">Mail us</a> careers [at] acme [dot] in '
            f'<span data-cfemail="{cf}"></span> noreply@acme.in sales@acme.in logo@2x.png info@acme.in')
    found = [e for e, _ in routes.emails_in(page)]
    assert set(found) == {"hr@acme.in", "careers@acme.in", "jobs@acme.in", "info@acme.in"}  # no noreply, sales, image


def test_hiring_addresses_rank_above_general_ones():
    assert routes.rank("hr@acme.in", "https://acme.in/contact", "acme.in") == (90, "hiring address")
    assert routes.rank("info@acme.in", "https://acme.in/", "acme.in") == (70, "general address")
    assert routes.rank("asha@acme.in", "https://acme.in/careers", "acme.in")[0] == 60  # a person: below a general address
    assert routes.rank("team-recruitment@acme.in", "https://acme.in/careers", "acme.in")[0] == 75  # above it (sprint 8)
    assert routes.rank("asha@acme.in", "https://acme.in/about", "acme.in")[0] == 0  # a person, not on the careers page


def test_the_address_in_the_post_wins_and_is_kept(monkeypatch):
    monkeypatch.setattr(routes, "company_site", lambda j: pytest.fail("no need to read the site"))
    j = job(description="Send your CV to talent@geo.com today.")
    r = routes.find(j)
    assert r["email"] == "talent@geo.com" and r["confidence"] == 95 and "talent@geo.com" in r["quote"]
    assert routes.kept(j) == r


def test_the_company_site_is_read_once_and_a_guess_is_marked(monkeypatch):
    pages = {"https://www.geo.com": '<a href="/contact-us">Contact</a>', "https://www.geo.com/contact-us": "hr@geo.com"}
    reads = []
    monkeypatch.setattr(routes, "company_site", lambda j: "https://www.geo.com")
    monkeypatch.setattr(routes, "_fetch", lambda url: reads.append(url) or pages.get(url, ""))
    r = routes.find(job())
    assert r["email"] == "hr@geo.com" and r["confidence"] == 90 and "geo.com/contact-us" in r["source"]
    n = len(reads)
    routes.find(job(id=2))  # another job at the same company: the pages aren't read again
    assert len(reads) == n
    monkeypatch.setattr(routes, "_fetch", lambda url: "<p>Welcome</p>")
    monkeypatch.setattr(routes, "company_site", lambda j: "https://www.quiet.com")
    monkeypatch.setattr(routes, "_mx", lambda d: True)
    g = routes.find(job(id=3, company="Quiet"))
    assert g["email"] == "careers@quiet.com" and g["guess"] and g["confidence"] == 35
    routes.mark_bad("careers@quiet.com")
    assert routes.kept(job(id=3)) is None


def test_the_company_site_comes_from_the_post_or_its_name(monkeypatch):
    j = job(job_url="https://in.linkedin.com/jobs/1", company="Tridots Tech Pvt.Ltd", description="Visit www.tridotstech.com")
    assert routes.company_site(j) == "https://www.tridotstech.com"
    own = job(job_url="https://www.browseinfo.com/jobs/odoo-dev-11")
    assert routes.company_site(own) == "https://www.browseinfo.com"
    monkeypatch.setattr(routes, "_fetch", lambda url: "<title>Geotechnosoft | ERP</title>" if "geotechnosoft.com" in url else "")
    assert routes.company_site(job(description="")) == "https://www.geotechnosoft.com"


# --- the route and the card ---------------------------------------------------------------------------------------

@pytest.fixture
def bot(monkeypatch, tmp_path):
    from app import tgui
    monkeypatch.setattr(tgui, "STATE", tmp_path / "state.json")
    monkeypatch.setattr("app.mailer.ready", lambda: True)
    monkeypatch.setattr("app.approve.preview_for", lambda j: None)
    return tgui


def test_a_job_site_job_goes_to_the_company_when_its_address_is_found(bot, monkeypatch):
    j = job()
    monkeypatch.setattr("app.approve.method_for", lambda j, chosen="": "site")
    monkeypatch.setattr(routes, "find", lambda j: {"email": "hr@geo.com", "confidence": 90, "source": "hiring address on geo.com",
                                                   "guess": False})
    monkeypatch.setattr(routes, "kept", lambda j: {"email": "hr@geo.com", "confidence": 90, "guess": False})
    assert bot.how_it_goes(j)[0] == "email"
    assert bot.approve_button(j) == ("✅ Approve and email hr@geo.com", "oa:1")
    assert "found hiring address on geo.com (90% sure)" in bot.route_line(j)


def test_a_guess_says_so_on_the_button_and_the_card(bot, monkeypatch):
    j = job()
    guess = {"email": "careers@geo.com", "confidence": 35, "source": "a guess", "guess": True}
    monkeypatch.setattr("app.approve.method_for", lambda j, chosen="": "email")
    monkeypatch.setattr(routes, "find", lambda j: guess)
    monkeypatch.setattr(routes, "kept", lambda j: guess)
    assert bot.approve_button(j)[0] == "✅ Approve and email careers@geo.com (a guess)"
    assert "a guess" in bot.route_line(j)


def test_a_weak_address_never_takes_a_job_site_job_off_the_site(bot, monkeypatch):
    j = job()
    monkeypatch.setattr("app.approve.method_for", lambda j, chosen="": "site")
    monkeypatch.setattr(routes, "find", lambda j: {"email": "careers@geo.com", "confidence": 35, "guess": True})
    assert bot.how_it_goes(j)[0] == "site"


def test_a_bounce_marks_the_address_and_the_send(monkeypatch, tmp_path):
    from app import mailer
    from app.connectors import gmail
    monkeypatch.setattr(mailer, "LOG", tmp_path / "sent.json")
    mailer._write_log([{"job_id": 4, "kind": "application", "to": "hr@gone.in", "status": "sent", "at": "2026-12-24T10:00:00"}])
    monkeypatch.setattr("app.telegram.notify", lambda *a: True)
    out = gmail.check_bounces([{"sender": "Mail Delivery Subsystem <mailer-daemon@googlemail.com>",
                                "text": "Address not found. Your message wasn't delivered to hr@gone.in"}])
    assert out == ["hr@gone.in"] and mailer._log()[0]["status"] == "bounced" and mailer.sent_for(4) is None
    assert "hr@gone.in" in json.loads(routes.STORE.read_text())["bad"]


def test_no_new_cvs_while_a_weeks_worth_waits(monkeypatch):
    from app import morning, settings
    monkeypatch.setattr(settings, "load", lambda: {**settings.DEFAULTS, "auto_prepare": 5, "weekly_applications": 10})
    asked = []
    monkeypatch.setattr(morning, "to_prepare", lambda jobs, limit, bar: asked.append(limit) or [])
    db = SimpleNamespace(query=lambda m: SimpleNamespace(all=lambda: []))
    monkeypatch.setattr(morning, "waiting", lambda db: [1] * 12)
    morning.prepare(db)
    monkeypatch.setattr(morning, "waiting", lambda db: [1] * 7)
    morning.prepare(db)
    assert asked == [0, 3]


# --- training -----------------------------------------------------------------------------------------------------

def test_training_text_has_no_contact_details():
    from app.training import scrub
    assert scrub("Mail me at asha.k@gmail.com or +91 98765 43210, Odoo 16") == "Mail me at [email] or [phone], Odoo 16"


def test_the_picker_stays_off_until_it_beats_todays_score(monkeypatch, tmp_path):
    from app import training
    monkeypatch.setattr(training, "PICKER", tmp_path / "picker.json")
    training._save({"active": False})
    assert training.picker() is None
    jobs = [SimpleNamespace(score=s) for s in (50, 90)]
    assert training.rank(jobs) == jobs  # off: today's order
    training._save({"active": True, "weight": 1.0, "yes_centroid": [0.0], "no_centroid": [0.0]})
    monkeypatch.setattr("app.meaning.embed", lambda texts: [[1.0] for _ in texts])
    monkeypatch.setattr("app.meaning.job_text", lambda j: "")
    assert [j.score for j in training.rank(jobs)] == [90, 50]


def test_the_model_card_says_why():
    from app.training import model_card
    card = model_card({"active": False, "score_auc": 0.695, "tried": {"blend": 0.689}, "why": "needs 30 Yes"},
                      {"jobs": 220, "decided": 53, "yes": 19, "no": 34, "texts": 8, "approved_cvs": 2})
    assert "19 Yes, 34 No" in card and "| Today's score | 0.695 |" in card and "needs 30 Yes" in card


# --- the assistant ------------------------------------------------------------------------------------------------

def test_best_n_is_understood_without_ai(monkeypatch):
    from app import agent
    m = agent.BEST.search("Apply to the best 3 Odoo jobs in Chennai")
    assert m.group(3) == "3" and m.group(4) == "Odoo jobs in Chennai"
    assert agent.BEST.search("get me the top odoo jobs").group(3) is None


def test_the_ai_can_only_pick_tools_that_never_send(monkeypatch):
    from app import agent, ai, chat
    assert not any("send" in k or "submit" in k for k in agent.TOOLS)
    monkeypatch.setattr(ai, "ask_json", lambda *a, **k: {"tool": "find", "query": "remote odoo jobs"})
    monkeypatch.setattr(chat, "find", lambda db, q: [{"text": f"found {q}"}])
    assert agent.understand(None, "anything remote for odoo people?") == [{"text": "found remote odoo jobs"}]
    monkeypatch.setattr(ai, "ask_json", lambda *a, **k: {"tool": "send_everything"})
    assert agent.understand(None, "just send all of them now") is None
    monkeypatch.setattr(ai, "ask_json", lambda *a, **k: (_ for _ in ()).throw(ai.AIError("down")))
    assert agent.understand(None, "what's new today?") is None
