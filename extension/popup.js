// The popup: save the job on this tab, fill the application form on it, attach the approved CV, and record the
// application once you press Submit yourself. The popup never presses Submit (only the apply queue may, when you
// turned Submit for me on).
const $ = (id) => document.getElementById(id);
const ask = (msg) => new Promise((ok) => chrome.runtime.sendMessage(msg, ok));
let tab, server, cv;

function show(html) { $("result").innerHTML = html; }
function esc(s) { return String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
async function run(func, args = []) {
  const [r] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func, args });
  return r && r.result;
}

// ---- popup ---------------------------------------------------------------------------------------------

async function init() {
  [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const r = await ask({ type: "ping" });
  if (r.error) {
    $("status").innerHTML = `<span class="error">${esc(r.error)}</span> <a href="options.html" target="_blank">Settings</a>`;
    $("save").disabled = $("fill").disabled = true;
    return;
  }
  server = r.server;
  $("status").textContent = `Connected${r.name ? " as " + r.name : ""}.`;
  const q = await ask({ type: "queue" });
  if (q.jobs && q.jobs.length) $("queue").textContent = `Apply queue: ${q.jobs.length} approved job(s)`;
  if (!/^https?:/.test(tab.url || "")) $("save").disabled = $("fill").disabled = true;
}

$("save").onclick = async () => {
  $("save").disabled = true;
  show("<p class='muted'>Saving…</p>");
  const page = await run(grabPage);
  const r = await ask({ type: "save", page });
  $("save").disabled = false;
  if (r.error) return show(`<p class="error">${esc(r.error)}</p>`);
  show(`<div class="card"><b>${esc(r.title)}</b><br>${esc(r.company)}<br>
    ${r.created ? "Saved." : r.updated ? "Details added to the job in Elakku." : "Already in Elakku."} Score <span class="score">${esc(r.score)}</span> · ${esc(r.recommendation)}
    ${(r.warnings || []).map((w) => `<div class="warn">⚠ ${esc(w)}</div>`).join("")}
    ${r.check_fields ? "<div class='warn'>Check the title and company in Elakku.</div>" : ""}
    <div><a href="${esc(server + r.path)}" target="_blank">Open in Elakku</a></div></div>`);
};

$("fill").onclick = async () => {
  $("fill").disabled = true;
  const data = await ask({ type: "fill", url: tab.url });
  $("fill").disabled = false;
  if (data.error) return show(`<p class="error">${esc(data.error)}</p>`);
  let r = await run(fillPage, [data]);
  if (r && (r.ask || []).length) {  // questions still empty: your saved answers, in a second pass
    const m = await ask({ type: "match", questions: r.ask, url: tab.url, job_id: data.job ? data.job.id : 0 });
    if (m.answers && Object.keys(m.answers).length) {
      const again = await run(fillPage, [{ ...data, memory: m.answers, prior: r.filled.length }]);
      if (again) r = { ...again, filled: [...r.filled, ...again.filled] };
    }
  }
  if (r && (r.combos || []).length) {  // custom dropdowns: their lists are opened and the answer clicked
    const c = await run(fillCombos, [r.combos]);
    if (c) r = { ...r, filled: [...r.filled, ...c.filled], needs: [...r.needs, ...c.failed] };
  }
  cv = data.cv;
  $("attach").hidden = !(cv && r && r.fileBoxes);
  const forJob = data.job && !data.job.applied;
  await run(watchSubmit, [forJob ? data.job.id : 0, tab.url]);  // also keeps the answers you type, for next time
  const watching = forJob;
  const needs = (r && r.needs) || [];
  show(`<div class="card">${data.platform ? `${esc(data.platform)} form. ` : ""}Filled ${r ? r.filled.length : 0} answer(s).
    ${data.job ? `<br>This is <b>${esc(data.job.title)}</b> at ${esc(data.job.company)}: its answers were used.` : "<br>Only your profile details were used."}
    ${needs.length ? `<div class="warn">These questions need you:<ul>${needs.map((q) => `<li>${esc(q)}</li>`).join("")}</ul></div>` : ""}
    ${data.cv_note ? `<div class="warn">${esc(data.cv_note)}</div>` : ""}
    ${watching ? "<div class='muted'>When you press Submit on the page, Elakku records the application.</div>" : ""}
    ${data.job && data.job.applied ? "<div class='muted'>Elakku already has this application.</div>" : ""}</div>`);
};

$("attach").onclick = async () => {
  const r = await ask({ type: "cv", version: cv.version, pages: cv.pages });
  if (r.error) return show(`<p class="error">${esc(r.error)}</p>`);
  const ok = await run(attachFile, [r.base64, cv.name]);
  show(ok ? "<p>Your approved CV is attached. Check the file name on the page.</p>" : "<p class='error'>No file box found on this page.</p>");
};

$("queue").onclick = () => chrome.tabs.create({ url: chrome.runtime.getURL("queue.html") });

init();
