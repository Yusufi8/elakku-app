// Run with Node 22+:  node --test relay/test/
// The fake D1 is a thin wrapper over node:sqlite (in memory) so the real SQL is exercised.
import { test, beforeEach, afterEach } from "node:test";
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { dirname, join } from "node:path";
import vm from "node:vm";
import { DatabaseSync } from "node:sqlite";
import { handle, scheduled, safeEqual } from "../core.js";

const here = dirname(fileURLToPath(import.meta.url));
const SCHEMA = readFileSync(join(here, "..", "schema.sql"), "utf8");
const HTML = readFileSync(join(here, "..", "miniapp.html"), "utf8");

const BOT_TOKEN = "123456:TEST-token-not-real";
const OWNER = "424242";
const KEY = "relay-key-for-tests-0123456789";
const TG = "tg-secret-for-tests";
const T0 = 1_800_000_000; // seconds

// ---------- fake D1 ----------
class FakeD1 {
  constructor() {
    this.db = new DatabaseSync(":memory:");
    this.db.exec(SCHEMA);
  }
  prepare(sql) {
    const db = this.db;
    const make = (params) => ({
      bind: (...p) => make(p),
      async run() {
        const r = db.prepare(sql).run(...params);
        return { success: true, meta: { changes: Number(r.changes), last_row_id: Number(r.lastInsertRowid) } };
      },
      async all() {
        return { success: true, results: db.prepare(sql).all(...params).map((r) => ({ ...r })), meta: {} };
      },
      async first(col) {
        const r = db.prepare(sql).get(...params);
        if (!r) return null;
        return col ? r[col] : { ...r };
      },
    });
    return make([]);
  }
  rows() {
    return this.db.prepare("SELECT * FROM inbox ORDER BY update_id").all().map((r) => ({ ...r }));
  }
}

// ---------- helpers ----------
let clock; // milliseconds
let env;
let fetchCalls;
const realFetch = globalThis.fetch;

beforeEach(() => {
  clock = T0 * 1000;
  env = {
    DB: new FakeD1(),
    RELAY_KEY: KEY,
    TG_SECRET: TG,
    BOT_TOKEN,
    OWNER_ID: OWNER,
    NOW: () => clock,
  };
  // Fake Telegram API: the relay must never call out.
  fetchCalls = [];
  globalThis.fetch = async (...args) => {
    fetchCalls.push(args);
    return new Response(JSON.stringify({ ok: true, result: true }), { status: 200 });
  };
});
afterEach(() => {
  assert.equal(fetchCalls.length, 0, "relay must not make outbound requests");
  globalThis.fetch = realFetch;
});

const BASE = "https://relay.example.workers.dev";

function req(method, path, { headers = {}, body } = {}) {
  const init = { method, headers: { ...headers } };
  if (body !== undefined) init.body = typeof body === "string" ? body : JSON.stringify(body);
  return new Request(BASE + path, init);
}
const call = async (method, path, opts) => {
  const res = await handle(req(method, path, opts), env, HTML);
  const text = await res.text();
  let data = null;
  try {
    data = JSON.parse(text);
  } catch {}
  return { res, status: res.status, data, text };
};
const auth = (k = KEY) => ({ Authorization: `Bearer ${k}` });
const tgHeaders = (s = TG) => ({ "X-Telegram-Bot-Api-Secret-Token": s, "Content-Type": "application/json" });
const tgUpdate = (id, text = "hi") => ({ update_id: id, message: { message_id: id, chat: { id: 1 }, text } });

// Builds Mini App initData exactly as Telegram signs it (independent implementation via node:crypto).
function initData({ user = { id: Number(OWNER), first_name: "Test" }, authDate = T0, token = BOT_TOKEN, tamper } = {}) {
  const fields = {
    auth_date: String(authDate),
    query_id: "AAE-test",
    user: JSON.stringify(user),
    signature: "sig-not-checked-here",
  };
  const dcs = Object.keys(fields)
    .sort()
    .map((k) => `${k}=${fields[k]}`)
    .join("\n");
  const secret = createHmac("sha256", "WebAppData").update(token).digest();
  let hash = createHmac("sha256", secret).update(dcs).digest("hex");
  if (tamper) hash = hash.slice(0, -1) + (hash.endsWith("0") ? "1" : "0");
  return new URLSearchParams({ ...fields, hash }).toString();
}
const mini = (opts) => ({ "X-Init-Data": initData(opts), "Content-Type": "application/json" });

// ---------- tests ----------
test("safeEqual", () => {
  assert.ok(safeEqual("abc", "abc"));
  assert.ok(!safeEqual("abc", "abd"));
  assert.ok(!safeEqual("abc", "abcd"));
  assert.ok(!safeEqual("", "x"));
});

test("GET /health needs no auth and leaks nothing", async () => {
  const r = await call("GET", "/health");
  assert.equal(r.status, 200);
  assert.deepEqual(r.data, { ok: true, version: 1 });
  assert.equal(r.res.headers.get("cache-control"), "no-store");
});

test("unknown routes and wrong methods are 404 with an error body", async () => {
  for (const [m, p] of [["GET", "/"], ["GET", "/tg"], ["POST", "/pull"], ["DELETE", "/deck"], ["GET", "/nope"]]) {
    const r = await call(m, p);
    assert.equal(r.status, 404, `${m} ${p}`);
    assert.deepEqual(r.data, { ok: false, error: "not found" });
    assert.equal(r.res.headers.get("cache-control"), "no-store");
  }
});

test("POST /tg checks the webhook secret", async () => {
  assert.equal((await call("POST", "/tg", { body: tgUpdate(1) })).status, 401);
  assert.equal((await call("POST", "/tg", { headers: tgHeaders("wrong"), body: tgUpdate(1) })).status, 401);
  const r = await call("POST", "/tg", { headers: tgHeaders(), body: tgUpdate(1) });
  assert.equal(r.status, 200);
  assert.deepEqual(r.data, { ok: true });
  assert.equal(env.DB.rows().length, 1);
  // An unset secret never matches, even an empty header.
  env.TG_SECRET = "";
  assert.equal((await call("POST", "/tg", { headers: tgHeaders(""), body: tgUpdate(2) })).status, 401);
  assert.equal(env.DB.rows().length, 1);
});

test("POST /tg ignores Telegram retries of the same update", async () => {
  await call("POST", "/tg", { headers: tgHeaders(), body: tgUpdate(7, "first") });
  const r = await call("POST", "/tg", { headers: tgHeaders(), body: tgUpdate(7, "retry") });
  assert.equal(r.status, 200);
  const rows = env.DB.rows();
  assert.equal(rows.length, 1);
  assert.equal(JSON.parse(rows[0].body).message.text, "first");
  assert.equal(rows[0].at, T0);
  assert.equal(rows[0].done, 0);
  assert.equal(rows[0].taken_at, null);
});

test("POST /tg rejects bad bodies and bodies over 256 KB", async () => {
  assert.equal((await call("POST", "/tg", { headers: tgHeaders(), body: "{not json" })).status, 400);
  assert.equal((await call("POST", "/tg", { headers: tgHeaders(), body: { hello: 1 } })).status, 400);
  assert.equal((await call("POST", "/tg", { headers: tgHeaders(), body: { update_id: "5" } })).status, 400);
  const big = { update_id: 9, message: { text: "x".repeat(256 * 1024) } };
  const r = await call("POST", "/tg", { headers: tgHeaders(), body: big });
  assert.equal(r.status, 413);
  assert.equal(r.data.ok, false);
  // A declared Content-Length over the limit is refused before reading.
  const r2 = await call("POST", "/tg", { headers: { ...tgHeaders(), "Content-Length": "300000" }, body: tgUpdate(10) });
  assert.equal(r2.status, 413);
  // Just under the limit is fine.
  const ok = { update_id: 11, message: { text: "x".repeat(200 * 1024) } };
  assert.equal((await call("POST", "/tg", { headers: tgHeaders(), body: ok })).status, 200);
  assert.deepEqual(env.DB.rows().map((r) => r.update_id), [11]);
});

test("auth failures on /pull, /ack and PUT /deck", async () => {
  const bad = [{}, auth("wrong"), { Authorization: KEY }, { Authorization: "Bearer " }, { Authorization: "Basic " + KEY }];
  for (const headers of bad) {
    assert.equal((await call("GET", "/pull", { headers })).status, 401);
    assert.equal((await call("POST", "/ack", { headers, body: { ids: [] } })).status, 401);
    assert.equal((await call("PUT", "/deck", { headers, body: { cards: [] } })).status, 401);
  }
  const r = await call("GET", "/pull", { headers: auth("wrong") });
  assert.deepEqual(r.data, { ok: false, error: "unauthorized" });
  env.RELAY_KEY = "";
  assert.equal((await call("GET", "/pull", { headers: { Authorization: "Bearer " } })).status, 401);
  assert.equal((await call("GET", "/pull", { headers: auth("") })).status, 401);
});

test("pull leases rows, ack finishes them, unacked rows come back after 120 s", async () => {
  for (const id of [30, 10, 20]) await call("POST", "/tg", { headers: tgHeaders(), body: tgUpdate(id) });

  let r = await call("GET", "/pull", { headers: auth() });
  assert.equal(r.status, 200);
  assert.equal(r.res.headers.get("cache-control"), "no-store");
  assert.equal(r.data.now, T0);
  assert.deepEqual(r.data.updates.map((u) => u.update_id), [10, 20, 30]);
  assert.equal(r.data.updates[0].message.text, "hi"); // parsed body, not a string
  assert.ok(env.DB.rows().every((row) => row.taken_at === T0));

  // Taken rows are not handed out again right away.
  clock += 60_000;
  r = await call("GET", "/pull", { headers: auth() });
  assert.deepEqual(r.data.updates, []);

  // Ack two of them.
  r = await call("POST", "/ack", { headers: auth(), body: { ids: [10, 30, 999] } });
  assert.equal(r.status, 200);
  assert.deepEqual(r.data, { ok: true, acked: 2 });

  // Exactly 120 s after taking: still leased (strictly older than now-120 comes back).
  clock = (T0 + 120) * 1000;
  r = await call("GET", "/pull", { headers: auth() });
  assert.deepEqual(r.data.updates, []);

  clock = (T0 + 121) * 1000;
  r = await call("GET", "/pull", { headers: auth() });
  assert.deepEqual(r.data.updates.map((u) => u.update_id), [20]);
  assert.equal(r.data.now, T0 + 121);

  await call("POST", "/ack", { headers: auth(), body: { ids: [20] } });
  clock += 1000_000;
  r = await call("GET", "/pull", { headers: auth() });
  assert.deepEqual(r.data.updates, []);
});

test("pull limit: default 50, max 100, min 1", async () => {
  for (let i = 1; i <= 105; i++) {
    await env.DB.prepare("INSERT INTO inbox (update_id, body, at) VALUES (?, ?, ?)")
      .bind(i, JSON.stringify(tgUpdate(i)), T0)
      .run();
  }
  let r = await call("GET", "/pull?limit=2", { headers: auth() });
  assert.deepEqual(r.data.updates.map((u) => u.update_id), [1, 2]);
  r = await call("GET", "/pull", { headers: auth() });
  assert.equal(r.data.updates.length, 50);
  assert.equal(r.data.updates[0].update_id, 3);
  r = await call("GET", "/pull?limit=1000", { headers: auth() });
  assert.equal(r.data.updates.length, 53); // only 53 left untaken
  clock += 121_000;
  r = await call("GET", "/pull?limit=1000", { headers: auth() });
  assert.equal(r.data.updates.length, 100);
  r = await call("GET", "/pull?limit=0", { headers: auth() });
  assert.equal(r.data.updates.length, 1);
  r = await call("GET", "/pull?limit=abc", { headers: auth() });
  assert.equal(r.data.updates.length, 4);
});

test("ack validates ids and removes acked rows older than a day", async () => {
  for (const body of [{}, { ids: "1" }, { ids: [1, "2"] }, { ids: [1.5] }, [1, 2], { ids: Array(1001).fill(1) }]) {
    const r = await call("POST", "/ack", { headers: auth(), body });
    assert.equal(r.status, 400, JSON.stringify(body).slice(0, 40));
    assert.equal(r.data.ok, false);
  }
  assert.equal((await call("POST", "/ack", { headers: auth(), body: "nope" })).status, 400);

  await call("POST", "/tg", { headers: tgHeaders(), body: tgUpdate(1) });
  await call("POST", "/tg", { headers: tgHeaders(), body: tgUpdate(2) });
  let r = await call("POST", "/ack", { headers: auth(), body: { ids: [1, 2] } });
  assert.deepEqual(r.data, { ok: true, acked: 2 });
  assert.equal(env.DB.rows().length, 2); // kept for a day

  clock += 86_401_000;
  await call("POST", "/tg", { headers: tgHeaders(), body: tgUpdate(3) });
  r = await call("POST", "/ack", { headers: auth(), body: { ids: [] } });
  assert.deepEqual(r.data, { ok: true, acked: 0 });
  assert.deepEqual(env.DB.rows().map((x) => x.update_id), [3]);
});

test("ack accepts more than 100 ids (D1 bound-parameter limit)", async () => {
  const ids = [];
  for (let i = 1; i <= 150; i++) {
    ids.push(i);
    await env.DB.prepare("INSERT INTO inbox (update_id, body, at) VALUES (?, ?, ?)").bind(i, "{}", T0).run();
  }
  ids.push(-5);
  const r = await call("POST", "/ack", { headers: auth(), body: { ids } });
  assert.deepEqual(r.data, { ok: true, acked: 150 });
});

const DECK = {
  cards: [
    { id: 11, title: "Data Analyst", company: "Acme", place: "Remote", pay: "", score: 82, fit: "SQL and Python match", flags: ["reposted 3×"], url: "https://example.com/j/11" },
    { id: 12, title: "BI Developer", company: "Globex", place: "Chennai", pay: "₹12L", score: 64, fit: "Power BI", flags: [], url: "https://example.com/j/12" },
  ],
  at: T0,
};

test("deck: PUT with the relay key, GET with signed initData", async () => {
  let r = await call("GET", "/deck", { headers: mini() });
  assert.equal(r.status, 200);
  assert.deepEqual(r.data, { cards: [] });

  r = await call("PUT", "/deck", { headers: auth(), body: DECK });
  assert.deepEqual(r.data, { ok: true });
  r = await call("GET", "/deck", { headers: mini() });
  assert.deepEqual(r.data, DECK);
  assert.equal(r.res.headers.get("cache-control"), "no-store");

  // Upsert replaces.
  await call("PUT", "/deck", { headers: auth(), body: { cards: [DECK.cards[1]], at: T0 + 5 } });
  r = await call("GET", "/deck", { headers: mini() });
  assert.deepEqual(r.data.cards.map((c) => c.id), [12]);
  assert.equal(env.DB.db.prepare("SELECT COUNT(*) n FROM deck").get().n, 1);

  // An initData that is 23 h old still works.
  r = await call("GET", "/deck", { headers: mini({ authDate: T0 - 23 * 3600 }) });
  assert.equal(r.status, 200);
});

test("deck: PUT validation and 200 KB limit", async () => {
  assert.equal((await call("PUT", "/deck", { headers: auth(), body: [1, 2] })).status, 400);
  assert.equal((await call("PUT", "/deck", { headers: auth(), body: "null" })).status, 400);
  assert.equal((await call("PUT", "/deck", { headers: auth(), body: "{bad" })).status, 400);
  const big = { cards: [{ id: 1, title: "x".repeat(200 * 1024) }] };
  assert.equal((await call("PUT", "/deck", { headers: auth(), body: big })).status, 413);
  const ok = { cards: [{ id: 1, title: "x".repeat(190 * 1024) }] };
  assert.equal((await call("PUT", "/deck", { headers: auth(), body: ok })).status, 200);
});

test("deck GET rejects bad initData", async () => {
  await call("PUT", "/deck", { headers: auth(), body: DECK });
  const cases = {
    missing: {},
    garbage: { "X-Init-Data": "hello" },
    wrongHash: mini({ tamper: true }),
    otherToken: mini({ token: "999:other" }),
    oldAuthDate: mini({ authDate: T0 - 24 * 3600 - 1 }),
    otherUser: mini({ user: { id: 1111, first_name: "Someone" } }),
    noUser: mini({ user: null }),
  };
  for (const [name, headers] of Object.entries(cases)) {
    const r = await call("GET", "/deck", { headers });
    assert.equal(r.status, 401, name);
    assert.equal(r.data.ok, false, name);
    assert.equal(r.data.cards, undefined, name);
  }
  // Tampering with a field after signing breaks the hash.
  const params = new URLSearchParams(initData());
  params.set("user", JSON.stringify({ id: Number(OWNER), first_name: "Changed" }));
  assert.equal((await call("GET", "/deck", { headers: { "X-Init-Data": params.toString() } })).status, 401);
  // Upper-case hex hash is accepted (same value).
  const up = new URLSearchParams(initData());
  up.set("hash", up.get("hash").toUpperCase());
  assert.equal((await call("GET", "/deck", { headers: { "X-Init-Data": up.toString() } })).status, 200);
  // No linked owner: every Mini App call is refused.
  env.OWNER_ID = "";
  assert.equal((await call("GET", "/deck", { headers: mini() })).status, 401);
  env.OWNER_ID = OWNER;
  env.BOT_TOKEN = "";
  assert.equal((await call("GET", "/deck", { headers: mini() })).status, 401);
});

test("swipe validates input and queues a synthetic update", async () => {
  const bads = [{}, { job_id: 11 }, { job_id: "11", action: "yes" }, { job_id: 1.5, action: "yes" }, { job_id: 11, action: "maybe" }, [11, "yes"]];
  for (const body of bads) {
    const r = await call("POST", "/swipe", { headers: mini(), body });
    assert.equal(r.status, 400, JSON.stringify(body));
  }
  assert.equal((await call("POST", "/swipe", { headers: mini(), body: "{x" })).status, 400);
  assert.equal((await call("POST", "/swipe", { body: { job_id: 11, action: "yes" } })).status, 401);
  assert.equal((await call("POST", "/swipe", { headers: mini({ user: { id: 5 } }), body: { job_id: 11, action: "yes" } })).status, 401);
  assert.equal(env.DB.rows().length, 0);

  await call("POST", "/tg", { headers: tgHeaders(), body: tgUpdate(500) });
  for (const action of ["yes", "no", "later"]) {
    const r = await call("POST", "/swipe", { headers: mini(), body: { job_id: 11, action } });
    assert.equal(r.status, 200);
    assert.deepEqual(r.data, { ok: true });
    clock += 1; // next millisecond
  }
  const r = await call("GET", "/pull", { headers: auth() });
  const ups = r.data.updates;
  assert.equal(ups.length, 4);
  assert.equal(ups[3].update_id, 500); // real updates after synthetic (negative) ones
  const swipes = ups.slice(0, 3);
  for (const u of swipes) {
    assert.ok(Number.isSafeInteger(u.update_id) && u.update_id < 0);
    assert.equal(u.elakku_swipe.job_id, 11);
    assert.equal(u.elakku_swipe.chat_id, Number(OWNER));
    assert.ok(Math.abs(u.update_id) >= T0 * 1000 * 1000);
  }
  assert.deepEqual(new Set(swipes.map((u) => u.elakku_swipe.action)), new Set(["yes", "no", "later"]));
  // Ack works with negative ids too.
  const a = await call("POST", "/ack", { headers: auth(), body: { ids: ups.map((u) => u.update_id) } });
  assert.deepEqual(a.data, { ok: true, acked: 4 });
});

test("swipe retries when the synthetic id collides", async () => {
  const realRandom = Math.random;
  const seq = [0.5, 0.5, 0.7];
  Math.random = () => (seq.length ? seq.shift() : 0.1);
  try {
    await call("POST", "/swipe", { headers: mini(), body: { job_id: 1, action: "yes" } });
    const r = await call("POST", "/swipe", { headers: mini(), body: { job_id: 2, action: "no" } });
    assert.equal(r.status, 200);
  } finally {
    Math.random = realRandom;
  }
  const rows = env.DB.rows();
  assert.equal(rows.length, 2);
  assert.notEqual(rows[0].update_id, rows[1].update_id);
});

test("swipe rejects bodies over 64 KB", async () => {
  const r = await call("POST", "/swipe", { headers: mini(), body: { job_id: 1, action: "yes", pad: "x".repeat(70 * 1024) } });
  assert.equal(r.status, 413);
});

test("GET /app serves the Mini App with a strict CSP", async () => {
  const r = await call("GET", "/app");
  assert.equal(r.status, 200);
  assert.equal(r.res.headers.get("content-type"), "text/html; charset=utf-8");
  assert.equal(r.text, HTML);
  const csp = r.res.headers.get("content-security-policy");
  assert.match(csp, /default-src 'none'/);
  assert.match(csp, /script-src https:\/\/telegram\.org 'sha256-[A-Za-z0-9+/=]+'/);
  assert.match(csp, /style-src 'sha256-/);
  assert.match(csp, /connect-src 'self'/);
  assert.doesNotMatch(csp, /unsafe-inline|unsafe-eval/);
  // The hash really is the inline script's.
  const { createHash } = await import("node:crypto");
  const inline = /<script>([\s\S]*?)<\/script>/.exec(HTML)[1];
  assert.ok(csp.includes(`'sha256-${createHash("sha256").update(inline).digest("base64")}'`));
  // Without an HTML module the route is a 404.
  const r2 = await handle(req("GET", "/app"), env, undefined);
  assert.equal(r2.status, 404);
});

test("miniapp.html: inline script parses and uses no inline handlers or styles", () => {
  const inline = /<script>([\s\S]*?)<\/script>/.exec(HTML)[1];
  assert.doesNotThrow(() => new vm.Script(inline));
  assert.doesNotMatch(HTML, /\son[a-z]+=/i);
  assert.doesNotMatch(HTML, /\sstyle=/i);
  assert.doesNotMatch(HTML, /innerHTML/);
  assert.match(HTML, /telegram-web-app\.js/);
  for (const s of ["X-Init-Data", "/swipe", "/deck", "All done. Your Elakku makes the CVs and sends them to this chat.", "Try again", "aria-label"]) {
    assert.ok(HTML.includes(s), s);
  }
});

test("scheduled() drops acked rows and anything older than 3 days", async () => {
  const add = (id, at, done) =>
    env.DB.prepare("INSERT INTO inbox (update_id, body, at, done) VALUES (?, ?, ?, ?)").bind(id, "{}", at, done).run();
  await add(1, T0, 1); // acked
  await add(2, T0 - 3 * 86400 - 1, 0); // stale, never acked
  await add(3, T0 - 3 * 86400 + 60, 0); // 2.9 days old, keep
  await add(4, T0, 0); // fresh, keep
  await scheduled(env);
  assert.deepEqual(env.DB.rows().map((r) => r.update_id), [3, 4]);
});

test("unexpected failures return a plain 500", async () => {
  env.DB = { prepare() { throw new Error("boom"); } };
  const r = await call("POST", "/tg", { headers: tgHeaders(), body: tgUpdate(1) });
  assert.equal(r.status, 500);
  assert.deepEqual(r.data, { ok: false, error: "server error" });
});
