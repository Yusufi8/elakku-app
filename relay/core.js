// Elakku relay: all request logic. Runs in a Cloudflare Worker; uses only Web APIs.
// The worker never does heavy work: it stores Telegram updates and Mini App swipes in
// D1, and the user's own Elakku pulls them over HTTPS (see README.md for the protocol).

export const VERSION = 1;

const KB = 1024;
const MAX_TG_BODY = 256 * KB;
const MAX_DECK_BODY = 200 * KB;
const MAX_SMALL_BODY = 64 * KB; // /ack and /swipe
const MAX_ACK_IDS = 1000;
const LEASE_SECONDS = 120; // pulled but not acked rows come back after this
const ACKED_KEEP_SECONDS = 86400; // acked rows are deleted after 1 day
const INBOX_KEEP_SECONDS = 3 * 86400; // anything is deleted after 3 days
const INIT_DATA_MAX_AGE = 86400;
const ACTIONS = new Set(["yes", "no", "later"]);

const enc = new TextEncoder();

class HttpError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

// ---------- small helpers ----------

function nowMs(env) {
  return typeof env.NOW === "function" ? Number(env.NOW()) : Date.now();
}

function nowSec(env) {
  return Math.floor(nowMs(env) / 1000);
}

function json(status, data) {
  return new Response(typeof data === "string" ? data : JSON.stringify(data), {
    status,
    headers: {
      "content-type": "application/json; charset=utf-8",
      "cache-control": "no-store",
      "x-content-type-options": "nosniff",
    },
  });
}

function fail(status, error) {
  return json(status, { ok: false, error });
}

// Constant-time string compare (time depends only on the longer length).
export function safeEqual(a, b) {
  const x = enc.encode(String(a));
  const y = enc.encode(String(b));
  const n = Math.max(x.length, y.length);
  let diff = x.length ^ y.length;
  for (let i = 0; i < n; i++) diff |= (x[i] | 0) ^ (y[i] | 0);
  return diff === 0;
}

function requireKey(request, env) {
  const key = env.RELAY_KEY || "";
  const header = request.headers.get("authorization") || "";
  const m = /^Bearer\s+(.+)$/i.exec(header);
  const given = m ? m[1].trim() : "";
  // An unset key must never match an empty header.
  const ok = safeEqual(given, key);
  if (!key || !given || !ok) throw new HttpError(401, "unauthorized");
}

async function readText(request, limit) {
  const declared = Number(request.headers.get("content-length"));
  if (Number.isFinite(declared) && declared > limit) throw new HttpError(413, "body too large");
  const buf = await request.arrayBuffer();
  if (buf.byteLength > limit) throw new HttpError(413, "body too large");
  return new TextDecoder().decode(buf);
}

async function readJson(request, limit) {
  const text = await readText(request, limit);
  let data;
  try {
    data = JSON.parse(text);
  } catch {
    throw new HttpError(400, "body is not valid JSON");
  }
  return { text, data };
}

function isObject(v) {
  return v !== null && typeof v === "object" && !Array.isArray(v);
}

function hex(buf) {
  return [...new Uint8Array(buf)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

async function hmac(keyBytes, data) {
  const key = await crypto.subtle.importKey("raw", keyBytes, { name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  return crypto.subtle.sign("HMAC", key, typeof data === "string" ? enc.encode(data) : data);
}

// ---------- Telegram Mini App initData ----------

// Returns the Telegram user object when initData is genuine, fresh and from the owner.
export async function verifyInitData(initData, env) {
  const token = env.BOT_TOKEN || "";
  const owner = String(env.OWNER_ID || "").trim();
  if (!initData || !token || !owner) throw new HttpError(401, "unauthorized");

  const params = new URLSearchParams(initData);
  const hash = params.get("hash") || "";
  params.delete("hash");
  const pairs = [];
  for (const [k, v] of params) pairs.push([k, v]);
  pairs.sort((a, b) => (a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0));
  const dataCheckString = pairs.map(([k, v]) => `${k}=${v}`).join("\n");

  const secret = await hmac(enc.encode("WebAppData"), token);
  const expected = hex(await hmac(secret, dataCheckString));
  if (!hash || !safeEqual(hash.toLowerCase(), expected)) throw new HttpError(401, "unauthorized");

  const authDate = Number(params.get("auth_date"));
  if (!Number.isFinite(authDate) || nowSec(env) - authDate > INIT_DATA_MAX_AGE) {
    throw new HttpError(401, "login expired, open the deck again from the chat");
  }

  let user;
  try {
    user = JSON.parse(params.get("user") || "null");
  } catch {
    user = null;
  }
  if (!isObject(user) || user.id === undefined || String(user.id) !== owner) {
    throw new HttpError(401, "unauthorized");
  }
  return user;
}

function initDataFrom(request) {
  return request.headers.get("x-init-data") || "";
}

// ---------- Content-Security-Policy for the Mini App ----------

const cspCache = new Map();

async function sha256b64(text) {
  const d = new Uint8Array(await crypto.subtle.digest("SHA-256", enc.encode(text)));
  let s = "";
  for (const b of d) s += String.fromCharCode(b);
  return btoa(s);
}

// Allows only the page's own inline <script>/<style> blocks (by hash) and telegram.org.
async function cspFor(html) {
  if (cspCache.has(html)) return cspCache.get(html);
  const scripts = [];
  const styles = [];
  for (const m of html.matchAll(/<script(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi)) {
    scripts.push(`'sha256-${await sha256b64(m[1])}'`);
  }
  for (const m of html.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/gi)) {
    styles.push(`'sha256-${await sha256b64(m[1])}'`);
  }
  const csp = [
    "default-src 'none'",
    `script-src https://telegram.org ${scripts.join(" ")}`.trim(),
    `style-src ${styles.join(" ") || "'none'"}`,
    "connect-src 'self'",
    "img-src 'self' data:",
    "base-uri 'none'",
    "form-action 'none'",
    "frame-ancestors https://web.telegram.org https://*.telegram.org",
  ].join("; ");
  cspCache.set(html, csp);
  return csp;
}

// ---------- routes ----------

async function postTg(request, env) {
  const secret = env.TG_SECRET || "";
  const given = request.headers.get("x-telegram-bot-api-secret-token") || "";
  const ok = safeEqual(given, secret);
  if (!secret || !ok) throw new HttpError(401, "unauthorized");

  const { text, data } = await readJson(request, MAX_TG_BODY);
  if (!isObject(data) || !Number.isSafeInteger(data.update_id)) {
    throw new HttpError(400, "not a Telegram update");
  }
  await env.DB.prepare("INSERT OR IGNORE INTO inbox (update_id, body, at) VALUES (?, ?, ?)")
    .bind(data.update_id, text, nowSec(env))
    .run();
  return json(200, { ok: true });
}

async function getPull(request, env, url) {
  requireKey(request, env);
  let limit = parseInt(url.searchParams.get("limit") || "", 10);
  if (!Number.isFinite(limit)) limit = 50;
  limit = Math.min(100, Math.max(1, limit));
  const now = nowSec(env);
  // One statement: claim the rows and return them (safe if two pulls overlap).
  const res = await env.DB.prepare(
    "UPDATE inbox SET taken_at = ? WHERE update_id IN (" +
      "SELECT update_id FROM inbox WHERE done = 0 AND (taken_at IS NULL OR taken_at < ?) " +
      "ORDER BY update_id LIMIT ?) RETURNING update_id, body",
  )
    .bind(now, now - LEASE_SECONDS, limit)
    .all();
  const rows = (res.results || []).slice().sort((a, b) => a.update_id - b.update_id);
  const updates = [];
  for (const r of rows) {
    try {
      updates.push(JSON.parse(r.body));
    } catch {
      updates.push({ update_id: r.update_id, elakku_bad_body: true });
    }
  }
  return json(200, { updates, now });
}

async function postAck(request, env) {
  requireKey(request, env);
  const { data } = await readJson(request, MAX_SMALL_BODY);
  const ids = isObject(data) ? data.ids : undefined;
  if (!Array.isArray(ids) || ids.length > MAX_ACK_IDS || !ids.every(Number.isSafeInteger)) {
    throw new HttpError(400, `ids must be a list of at most ${MAX_ACK_IDS} integers`);
  }
  let acked = 0;
  if (ids.length) {
    // json_each keeps it to one bound parameter (D1 allows at most 100 per query).
    const r = await env.DB.prepare(
      "UPDATE inbox SET done = 1 WHERE update_id IN (SELECT value FROM json_each(?))",
    )
      .bind(JSON.stringify(ids))
      .run();
    acked = (r.meta && r.meta.changes) || 0;
  }
  await env.DB.prepare("DELETE FROM inbox WHERE done = 1 AND at < ?")
    .bind(nowSec(env) - ACKED_KEEP_SECONDS)
    .run();
  return json(200, { ok: true, acked });
}

async function putDeck(request, env) {
  requireKey(request, env);
  const { text, data } = await readJson(request, MAX_DECK_BODY);
  if (!isObject(data)) throw new HttpError(400, "deck must be a JSON object");
  await env.DB.prepare("INSERT OR REPLACE INTO deck (id, body, at) VALUES (1, ?, ?)")
    .bind(text, nowSec(env))
    .run();
  return json(200, { ok: true });
}

async function getDeck(request, env) {
  await verifyInitData(initDataFrom(request), env);
  const row = await env.DB.prepare("SELECT body FROM deck WHERE id = 1").first();
  return json(200, row && row.body ? row.body : { cards: [] });
}

async function postSwipe(request, env) {
  const user = await verifyInitData(initDataFrom(request), env);
  const { data } = await readJson(request, MAX_SMALL_BODY);
  if (!isObject(data) || !Number.isSafeInteger(data.job_id) || !ACTIONS.has(data.action)) {
    throw new HttpError(400, 'need job_id (integer) and action ("yes", "no" or "later")');
  }
  const at = nowSec(env);
  for (let attempt = 0; attempt < 5; attempt++) {
    const id = -(Math.floor(nowMs(env)) * 1000 + Math.floor(Math.random() * 1000));
    const body = JSON.stringify({
      update_id: id,
      elakku_swipe: { job_id: data.job_id, action: data.action, chat_id: user.id },
    });
    const r = await env.DB.prepare("INSERT OR IGNORE INTO inbox (update_id, body, at) VALUES (?, ?, ?)")
      .bind(id, body, at)
      .run();
    if (r.meta && r.meta.changes) return json(200, { ok: true });
  }
  throw new HttpError(503, "busy, try again");
}

async function getApp(html) {
  if (typeof html !== "string" || !html) throw new HttpError(404, "not found");
  return new Response(html, {
    status: 200,
    headers: {
      "content-type": "text/html; charset=utf-8",
      "cache-control": "no-store",
      "content-security-policy": await cspFor(html),
      "x-content-type-options": "nosniff",
      "referrer-policy": "no-referrer",
    },
  });
}

export async function handle(request, env, html) {
  try {
    const url = new URL(request.url);
    const route = `${request.method} ${url.pathname}`;
    switch (route) {
      case "GET /health":
        return json(200, { ok: true, version: VERSION });
      case "POST /tg":
        return await postTg(request, env);
      case "GET /pull":
        return await getPull(request, env, url);
      case "POST /ack":
        return await postAck(request, env);
      case "PUT /deck":
        return await putDeck(request, env);
      case "GET /deck":
        return await getDeck(request, env);
      case "POST /swipe":
        return await postSwipe(request, env);
      case "GET /app":
        return await getApp(html);
      default:
        return fail(404, "not found");
    }
  } catch (e) {
    if (e instanceof HttpError) return fail(e.status, e.message);
    return fail(500, "server error");
  }
}

// Cron trigger: drop acked rows and anything older than 3 days.
export async function scheduled(env) {
  await env.DB.prepare("DELETE FROM inbox WHERE done = 1 OR at < ?")
    .bind(nowSec(env) - INBOX_KEEP_SECONDS)
    .run();
}
