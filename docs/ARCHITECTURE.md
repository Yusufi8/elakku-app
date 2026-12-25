# Elakku's architecture

For contributors: where things are and how a request flows.

## How the code is organised

```
app/
  main.py            the web app (FastAPI + Jinja2 pages); every route
  db.py              the database (SQLAlchemy, SQLite); new columns are added on start by init_db()
  display.py         status words, verdicts, "next step" for each job
  scoring.py         the rule-based score (100 points), explainable; SCORING_VERSION re-scores saved jobs on start
  discover.py        the daily search (sources/), then automations, sponsor registers, second reads
  sources/           job sources: alerts, company ATS feeds, Odoo partner sites, job boards
  packages.py, resume.py, cvdoc.py, docgen.py   tailored CVs (PDF and DOCX), letters
  approve.py         approval, the form-filling queue (laptop or cloud browser), the second-read queue
  autoapply.py       the background browser that fills a company form
  mailer.py          sending by email (Gmail), with a send ledger so nothing goes twice
  tracking.py        applied, follow-ups, insights
  tgui.py            Telegram: every message, button and step; tgui.send routes replies by channel (VIA)
  whatsapp.py        WhatsApp: Telegram's messages turned into WhatsApp's, the outbox while the window is closed
  analysis.py        the AI's second read of a posting, every point quoted from the posting
  ai.py              the AI behind one interface: Ollama (local), Gemini/Groq (free key), Claude (own key)
  pitch.py           pitching a company with no opening (a job with source "pitch")
  sponsors.py, eligibility.py, pay.py, offers.py, geo.py   visa, work rights, money, places
  worker.py          the laptop helping the online version (asks for tasks every minute)
  hosted/            the online version: gateway.py (accounts, routing to each person's workspace, Telegram and
                     WhatsApp webhooks), store.py (accounts), workspaces.py, sync.py, jobs.py, billing.py, whatsapp.py
  templates/, static/  pages; one style.css with tokens: 5 text sizes, one spacing scale, light and dark
extension/           the browser extension (save a job, fill a form; never presses Submit)
tests/               pytest; conftest.py gives every run its own empty data and blocks downloads
scripts/staging.sh   the online version on this computer, with its own data
docs/                the plan, research, audits, this guide
```

How a request flows online: browser → gateway (`app/hosted/gateway.py`: signs in, checks the privacy consent) → that
person's workspace process (`app/main.py` with `ELAKKU_HOSTED=1` and their own data folder) → back. Telegram and
WhatsApp messages arrive at the gateway, which passes them to the right workspace; replies go out from the
workspace (Telegram) or through the gateway (WhatsApp, which holds the token and enforces the free limits).

## Newer pieces

```
app/
  relay.py           the always-on relay's client: deploy to your Cloudflare account, pull/ack, failover to polling
  discord_bot.py     Discord as another chat app (gateway client, buttons, files)
  routes.py          the hiring address, found on the company's own pages, with its source and confidence
  drafts.py          the AI's answers to a form's open questions, checked against your profile
  training.py        your decisions as training data; the job-picking model (on only when it beats the score)
  agent.py           the chat assistant: it may find, prepare and show, never send
  hosted/budget.py   the free plan's hours and traffic, counted by the server itself
relay/               the Cloudflare Worker + D1 (webhook queue, Mini App swipe deck); node --test relay/test/*.test.mjs
install/             double-click launchers for Windows, macOS and Linux (no Python needed)
training/            the writing-model fine-tune script for free Kaggle/Colab GPUs
```

Rules the code keeps: nothing reaches an employer without the person's own tap (the AI tools have no way to send);
no line in a CV that isn't in the profile; no bots on LinkedIn, Indeed or Naukri; free by default (local AI or free
keys); tests never touch real data, the network, or the crontab.
