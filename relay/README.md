# Elakku relay

A tiny always-on mailbox that lives in **your own free Cloudflare account**. It lets
Telegram reach your Elakku even when your laptop is asleep or offline:

```
Telegram ──webhook──▶  relay (Cloudflare Worker + D1)  ◀──HTTPS pull── your Elakku
Mini App swipes ─────▶        keeps a small queue
```

- Telegram sends each update to the relay's webhook. The relay stores it and replies at once.
- The swipe deck (a Telegram Mini App) is served by the relay, so you can swipe jobs from
  your phone any time. Each swipe is queued the same way.
- Your Elakku, wherever it runs, pulls the queue over HTTPS, handles the messages and
  swipes, then acks them. Nothing heavy (AI, CVs, scraping) runs in the relay.
- If Elakku is offline, messages wait (up to 3 days) and are delivered when it comes back.

No one else runs this relay: it is your worker, your database, your keys.

## Files

| File | What it is |
|---|---|
| `core.js` | All request logic (`handle`, `scheduled`). Web APIs only. |
| `worker.js` | Worker entry point. Imports `miniapp.html` as a text module. |
| `miniapp.html` | The swipe deck Mini App (one file, follows Telegram light/dark theme). |
| `schema.sql` | D1 tables: `inbox` (queue) and `deck` (current swipe deck). |
| `test/core.test.mjs` | Tests: `node --test test/core.test.mjs` (Node 22+, uses `node:sqlite` as a fake D1). |

## Setup

Elakku deploys the relay for you from its **Connections** page. You paste a Cloudflare
API token made from the template **"Edit Cloudflare Workers"** with **D1 Edit**
permission added. Elakku then creates the D1 database, runs `schema.sql`, uploads the
worker (with `miniapp.html` as a text module), sets the secrets, adds a cron trigger,
and points your Telegram bot's webhook at the relay.

Bindings the worker expects:

| Name | Kind | Meaning |
|---|---|---|
| `DB` | D1 database | The queue. |
| `RELAY_KEY` | secret | Shared with your Elakku; protects `/pull`, `/ack`, `PUT /deck`. |
| `TG_SECRET` | secret | Telegram webhook secret token (`secret_token` in `setWebhook`). |
| `BOT_TOKEN` | secret | Your bot token; used only to check Mini App sign-in data. |
| `OWNER_ID` | plain text | Your Telegram user id. Empty = the Mini App refuses everyone. |

The relay never calls the Telegram API itself; your Elakku sends all replies.

## Protocol (version 1)

All bodies are JSON, times are Unix seconds, JSON responses carry `Cache-Control: no-store`.
Errors look like `{"ok":false,"error":"..."}`. Unknown routes return 404.

| Route | Auth | Does |
|---|---|---|
| `GET /health` | none | `{"ok":true,"version":1}` |
| `POST /tg` | header `X-Telegram-Bot-Api-Secret-Token` = `TG_SECRET` | Stores a Telegram Update (duplicate `update_id` ignored). Max 256 KB. `{"ok":true}` |
| `GET /pull?limit=N` | `Authorization: Bearer <RELAY_KEY>` | Up to N (default 50, 1..100) waiting updates, oldest `update_id` first: `{"updates":[...],"now":ts}`. Pulled rows are leased for 120 s; if not acked by then they are delivered again. |
| `POST /ack` | Bearer | `{"ids":[update_id,...]}` (max 1000) marks them done. `{"ok":true,"acked":n}` (n = ids found). Also removes acked rows older than a day. |
| `PUT /deck` | Bearer | Replaces the swipe deck. Any JSON object, max 200 KB. `{"ok":true}` |
| `GET /app` | none | The Mini App page, with a strict Content-Security-Policy. |
| `GET /deck` | header `X-Init-Data` (Telegram Mini App initData) | The deck, or `{"cards":[]}`. |
| `POST /swipe` | `X-Init-Data` | `{"job_id":int,"action":"yes"\|"no"\|"later"}` queues a swipe. `{"ok":true}` |

**Deck shape** (what the Mini App shows):

```json
{"cards":[{"id":123,"title":"Data Analyst","company":"Acme","place":"Remote","pay":"",
  "score":82,"fit":"Your SQL and Python match","flags":["reposted 3×"],
  "url":"https://..."}],"at":1767000000}
```

`id` must be an integer (it comes back as `job_id`). `score` is shown as "Match N%"
(0..100, or 0..1 as a fraction). Only `http(s)` URLs get an "Open the post" link.

**Swipes** arrive in `/pull` as synthetic updates with a negative `update_id`, so they
sort before real Telegram updates:

```json
{"update_id":-1767000000123456,"elakku_swipe":{"job_id":123,"action":"yes","chat_id":424242}}
```

**Mini App sign-in check** (`GET /deck`, `POST /swipe`): the relay verifies Telegram's
initData signature with `BOT_TOKEN` (HMAC-SHA256 as in Telegram's docs), refuses data
older than 24 hours, and accepts only the user whose id equals `OWNER_ID`.

**Cleanup**: the cron trigger (`scheduled`) deletes acked rows and anything older than
3 days. A daily cron (for example `0 3 * * *`) is enough.

## Limits (Cloudflare free plan)

- Workers: 100,000 requests a day.
- D1: 100,000 rows written a day, 5 million rows read a day, 5 GB storage.

Rough budget: each Telegram message costs one request and about three row writes
(insert, lease, ack). Pulling an empty queue costs one request and no writes, so pull
about every 5 to 10 seconds: one pull every 5 s is 17,280 requests a day, well inside
the limit. Pull faster while a chat is active and slower when idle.

## Tests

```
cd relay
node --test test/core.test.mjs
```

Needs Node 22 or newer (for `node:sqlite`, `fetch`, `Request`, `crypto.subtle`).
