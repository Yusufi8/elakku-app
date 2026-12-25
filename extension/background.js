// Talks to your Elakku (on this laptop, or your online account). Pages never reach Elakku directly.
// Also runs the apply queue: a job page opened from queue.html is filled by itself once it has loaded (and again on
// each next step of a multi-page form), with the approved CV attached. You check it and press Submit yourself, unless
// you turned on Submit for me in Elakku: then simple public forms are submitted after their checks and a countdown
// you can stop (trySubmit in page.js).
importScripts("page.js");

const DEFAULT_SERVER = "http://127.0.0.1:8000";
const QUEUE_MINUTES = 45;  // how long an opened job's tab keeps being filled as you go through its steps

async function settings() {
  const s = await chrome.storage.local.get({ server: DEFAULT_SERVER, key: "" });
  return { server: s.server.replace(/\/+$/, ""), key: s.key };
}

async function call(path, options = {}) {
  const { server, key } = await settings();
  const headers = { "X-Elakku-Extension": "1", ...(options.headers || {}) };
  if (key) headers.Authorization = `Bearer ${key}`;
  let r;
  try {
    r = await fetch(server + path, { ...options, headers, credentials: "omit" });
  } catch (e) {
    throw new Error(`Can't reach Elakku at ${server}. Is it running?`);
  }
  if (r.status === 401 || r.status === 403) throw new Error("Elakku refused: check the extension key in the extension's options.");
  if (!r.ok) throw new Error((await r.text()).slice(0, 200) || `Elakku answered ${r.status}`);
  return r;
}

async function cvBase64(version, pages) {
  const r = await call(`/api/cv/${version}?pages=${pages || 1}`);
  const bytes = new Uint8Array(await r.arrayBuffer());
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

// ---- apply queue ---------------------------------------------------------------------------------------

const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const site = (url) => { try { return new URL(url).hostname.split(".").slice(-2).join("."); } catch (e) { return ""; } };

async function openTabs() { return (await chrome.storage.session.get({ queue: {} })).queue; }
async function saveTabs(q) { await chrome.storage.session.set({ queue: q }); }

async function openJob(job) {
  const { server } = await settings();
  const url = job.how === "elakku" ? server + job.url : job.url;
  const tab = await chrome.tabs.create({ url, active: true });
  if (job.how === "fill") {
    const q = await openTabs();
    q[tab.id] = { jobId: job.id, title: job.title, company: job.company, site: site(url), until: Date.now() + QUEUE_MINUTES * 60000,
                  autoSubmit: !!job.auto_submit };
    await saveTabs(q);
  }
  return { opened: true };
}

const execIn = (tabId) => async (func, args = []) => {
  const [r] = await chrome.scripting.executeScript({ target: { tabId }, func, args });
  return r && r.result;
};

async function fillQueued(tabId, url, entry) {
  const exec = execIn(tabId);
  const data = await (await call(`/api/fill?url=${encodeURIComponent(url)}&job_id=${entry.jobId}`)).json();
  const r = await fillWithMemory(exec, data, url, entry.jobId);
  let attached = false;
  if (data.cv && r && r.fileBoxes && !entry.attached) {
    attached = await exec(attachFile, [await cvBase64(data.cv.version, data.cv.pages), data.cv.name]);
    if (attached) {
      const q = await openTabs();
      if (q[tabId]) { q[tabId].attached = true; await saveTabs(q); }
    }
  }
  await exec(watchSubmit, [entry.jobId, url, true]);
  const needs = (r && r.needs) || [];
  const filled = r ? r.filled.length : 0;
  if (!filled && !attached && !needs.length) return;  // a page with no form (yet): say nothing
  const tryIt = entry.autoSubmit && !entry.triedSubmit && filled > 0;
  await exec(notice, [`<b>Elakku: ${esc(entry.title)}</b> at ${esc(entry.company)}<br>
    Filled ${filled} answer(s)${attached ? " and attached your approved CV" : ""}.
    ${needs.length ? `<br><span style="color:#ffd27a">Needs you: ${needs.map(esc).join("; ")}</span>` : ""}
    <br>${tryIt ? "Submit for you is on: the bar at the top counts down, and Stop keeps it for you." :
             "Check everything, then press Submit yourself. Elakku records it when you do."}`]);
  if (tryIt) {  // once per opened job: a form that wasn't ready stays yours
    const q = await openTabs();
    if (q[tabId]) { q[tabId].triedSubmit = true; await saveTabs(q); }
    await exec(trySubmit, [10]);
  }
}

// Fill from the profile, then the questions still empty from your saved answers (a second pass with them), then
// the custom dropdowns the last pass found (they need their lists opened, so they come last).
async function fillWithMemory(exec, data, url, jobId) {
  let r = await exec(fillPage, [data]);
  if (r && (r.ask || []).length) {
    const m = await matchAnswers(r.ask, url, jobId);
    if (Object.keys(m).length) {
      const again = await exec(fillPage, [{ ...data, memory: m, prior: r.filled.length }]);
      if (again) r = { ...again, filled: [...r.filled, ...again.filled] };
    }
  }
  if (r && (r.combos || []).length) {
    const c = await exec(fillCombos, [r.combos]);
    if (c) r = { ...r, filled: [...r.filled, ...c.filled], needs: [...r.needs, ...c.failed] };
  }
  return r;
}

// A step of the form appeared without a new page (Workday): fill it like the first one. For a job in the apply
// queue its note says what was done; otherwise the page's own banner does. At most once every 3 seconds per tab.
const lastRefill = {};
async function refill(tabId, url, jobId) {
  if (Date.now() - (lastRefill[tabId] || 0) < 3000) return;
  lastRefill[tabId] = Date.now();
  const entry = (await openTabs())[tabId];
  if (entry) return fillQueued(tabId, url, entry);
  const exec = execIn(tabId);
  const data = await (await call(`/api/fill?url=${encodeURIComponent(url)}${jobId ? "&job_id=" + jobId : ""}`)).json();
  await fillWithMemory(exec, data, url, jobId);
}

async function matchAnswers(questions, url, jobId) {
  const r = await call("/api/answers/match", { method: "POST", headers: { "Content-Type": "application/json" },
                                               body: JSON.stringify({ questions, url, job_id: jobId || 0 }) });
  return (await r.json()).answers || {};
}

chrome.tabs.onUpdated.addListener(async (tabId, info, tab) => {
  if (info.status !== "complete" || !/^https?:/.test(tab.url || "")) return;
  const q = await openTabs();
  const entry = q[tabId];
  if (!entry) return;
  // Only while the form is being filled: within the time limit, on the job's site. One move to another site (the
  // employer's careers page -> its ATS) is followed; a second one means you went elsewhere, and filling stops.
  if (Date.now() > entry.until || (site(tab.url) !== entry.site && entry.moved)) {
    delete q[tabId];
    await saveTabs(q);
    return;
  }
  if (site(tab.url) !== entry.site) {
    Object.assign(entry, { moved: true, site: site(tab.url) });
    await saveTabs(q);
  }
  try {
    await fillQueued(tabId, tab.url, entry);
  } catch (e) {
    // Usually no permission for this site yet: the popup's Fill button still works here.
  }
});

chrome.tabs.onRemoved.addListener(async (tabId) => {
  const q = await openTabs();
  if (q[tabId]) { delete q[tabId]; await saveTabs(q); }
});

// Proof of the application: the text the page shows after Submit, and a screenshot of it when the browser allows
// one (the tab must be the one on screen). Elakku reads whether the page confirmed it.
async function keepProof(tabId, jobId) {
  const tab = await chrome.tabs.get(tabId);
  const [r] = await chrome.scripting.executeScript({ target: { tabId },
    func: () => ((document.querySelector("main, [role=main]") || document.body).innerText || "").slice(0, 6000) });
  let image = "";
  if (tab.active) {
    try { image = await chrome.tabs.captureVisibleTab(tab.windowId, { format: "jpeg", quality: 55 }); } catch (e) { /* not allowed here */ }
  }
  await call("/api/proof", { method: "POST", headers: { "Content-Type": "application/json" },
                             body: JSON.stringify({ job_id: jobId, text: (r && r.result) || "", image }) });
}

// ---- messages from the popup, the queue page and pages ----------------------------------------------------

chrome.runtime.onMessage.addListener((msg, sender, reply) => {
  (async () => {
    const { server } = await settings();
    if (msg.type === "ping") return { ...(await (await call("/api/ping")).json()), server };
    if (msg.type === "save") {
      const r = await call("/api/jobs", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(msg.page) });
      return { ...(await r.json()), server };
    }
    if (msg.type === "fill") return { ...(await (await call("/api/fill?url=" + encodeURIComponent(msg.url))).json()), server };
    if (msg.type === "queue") return { ...(await (await call("/api/queue")).json()), server };
    if (msg.type === "open") return await openJob(msg.job);
    if (msg.type === "applied") {
      const r = await call("/api/applied", { method: "POST", headers: { "Content-Type": "application/json" },
                                             body: JSON.stringify({ url: msg.url, job_id: msg.job_id, queued: !!msg.queued, auto: !!msg.auto }) });
      const out = await r.json();
      if (out.recorded && sender.tab) {  // done with this job: its tab isn't filled again
        const q = await openTabs();
        delete q[sender.tab.id];
        await saveTabs(q);
        setTimeout(() => keepProof(sender.tab.id, msg.job_id).catch(() => {}), 3500);  // once the thank-you page is up
      }
      return out;
    }
    if (msg.type === "cv") return { base64: await cvBase64(msg.version, msg.pages) };
    if (msg.type === "refill" && sender.tab) return (await refill(sender.tab.id, msg.url, msg.job_id), { ok: true });
    if (msg.type === "match") return { answers: await matchAnswers(msg.questions, msg.url, msg.job_id) };
    if (msg.type === "learn") {
      const r = await call("/api/answers/learn", { method: "POST", headers: { "Content-Type": "application/json" },
                                                   body: JSON.stringify({ answers: msg.answers, url: msg.url, job_id: msg.job_id || 0 }) });
      return await r.json();
    }
    throw new Error("Unknown request");
  })().then(reply, (e) => reply({ error: e.message }));
  return true; // answer arrives asynchronously
});
