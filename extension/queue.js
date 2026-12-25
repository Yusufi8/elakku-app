// The apply queue page: your approved jobs, each opened (and filled by background.js) in one click.
const $ = (id) => document.getElementById(id);
const ask = (msg) => new Promise((ok) => chrome.runtime.sendMessage(msg, ok));
const esc = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const ALL_SITES = { origins: ["https://*/*"] };
const LABEL = { fill: "Open and fill", open: "Open the posting", elakku: "Write the email" };

let allowed = false;  // known before any click: a permission request must come straight from the click

async function load() {
  allowed = await chrome.permissions.contains(ALL_SITES);
  $("perm").hidden = allowed;
  const r = await ask({ type: "queue" });
  if (r.error) return ($("list").innerHTML = `<p class="error">${esc(r.error)}</p>`);
  if (!r.jobs.length) {
    return ($("list").innerHTML = `<p class="muted">Nothing to apply to: approve a CV in Elakku first
      (<a href="${esc(r.server)}/swipe" target="_blank">Swipe</a>).</p>`);
  }
  const stopsOf = (j) => (j.knockouts || []).filter((k) => k.level === "stop");
  const notes = (j) => (j.knockouts || []).slice(0, 3).map((k) =>
    `<div class="${k.level === "stop" ? "error" : "warn"} small">${k.level === "stop" ? "✋ Likely to stop it" : "⚠ Check first"}: ${esc(k.text)}</div>`).join("")
    + ((j.knockouts || []).length > 3 ? `<div class="muted small">and ${j.knockouts.length - 3} more on its page in Elakku</div>` : "");
  const submitNote = (j) => j.auto_submit
    ? `<div class="small score">✓ Submitted for you once filled, after a 10-second countdown you can stop</div>`
    : (j.how === "fill" && j.auto_submit_note && j.auto_submit_note !== "Submit for you is off."
      ? `<div class="muted small">You submit this one: ${esc(j.auto_submit_note)}</div>` : "");
  $("list").innerHTML = r.jobs.map((j, i) => `<div class="job" id="job-${j.id}">
      <div class="what"><b>${esc(j.title)}</b><br>${esc(j.company)} · <span class="score">${esc(j.score)}</span>
        <span class="muted">· ${esc(j.site || "company site")}</span>
        <a href="${esc(r.server + j.path)}" target="_blank" class="small">in Elakku</a>${notes(j)}${submitNote(j)}</div>
      <button data-i="${i}" class="${j.how === "fill" && !stopsOf(j).length ? "" : "secondary"}">${stopsOf(j).length ? "Open anyway" : LABEL[j.how]}</button></div>`).join("");
  document.querySelectorAll(".job button").forEach((b) => {
    b.onclick = async () => {
      const job = r.jobs[+b.dataset.i];
      const stops = stopsOf(job);
      if (job.how === "fill" && !allowed) {
        // First, straight from the click (Chrome asks only then). Without it the page still opens, and the popup's
        // Fill button works there.
        allowed = await chrome.permissions.request(ALL_SITES);
        $("perm").hidden = allowed;
      }
      if (stops.length && !confirm(`${job.title} at ${job.company}:\n\n${stops.map((k) => "• " + k.text).join("\n")}\n\nOpen the application anyway?`)) return;
      await ask({ type: "open", job });
      $(`job-${job.id}`).classList.add("done");
    };
  });
}

$("grant").onclick = async () => { await chrome.permissions.request(ALL_SITES); load(); };
window.addEventListener("focus", load);  // back from a form: applied jobs drop off the list
load();
