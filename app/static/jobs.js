// Jobs page: on a wide screen the job opens beside the list (no page change), keys move through the list, and jobs
// added since your last visit say New.
(() => {
  const list = document.querySelector(".job-list");
  if (!list) return;
  const cards = () => [...list.querySelectorAll(".job-card")];
  const pane = document.querySelector(".job-pane");
  const frame = pane && pane.querySelector("iframe");
  const wide = matchMedia("(min-width: 1200px)");
  let current = null;

  // New since your last visit (this browser): the time you last looked at this list.
  const KEY = "elakku.jobsSeen";
  let seen = 0;
  try { seen = Number(localStorage.getItem(KEY)) || 0; } catch {}
  if (seen) {
    cards().forEach((c) => {
      if (c.dataset.added && Date.parse(c.dataset.added) > seen) {
        c.classList.add("is-new");
        const t = c.querySelector(".title");
        if (t) t.insertAdjacentHTML("afterend", ' <span class="chip new-chip">New</span>');
      }
    });
  }
  addEventListener("pagehide", () => { try { localStorage.setItem(KEY, String(Date.now())); } catch {} });

  const select = (card, scroll = true) => {
    if (!card) return;
    if (current) current.classList.remove("kb-on");
    current = card;
    card.classList.add("kb-on");
    if (scroll) card.scrollIntoView({ block: "nearest" });
  };

  const open = (card) => {
    const link = card && card.querySelector(".title");
    if (!link) return;
    select(card, false);
    if (!wide.matches || !pane) { location.href = link.href; return; }
    frame.src = link.getAttribute("href");
    pane.querySelector(".pane-full").href = link.getAttribute("href");
    pane.hidden = false;
    document.body.classList.add("pane-open");
    const u = new URL(location.href);
    u.searchParams.set("open", card.dataset.id);
    history.replaceState(null, "", u);
  };

  const close = () => {
    if (!pane) return;
    pane.hidden = true;
    frame.src = "about:blank";
    document.body.classList.remove("pane-open");
    const u = new URL(location.href);
    u.searchParams.delete("open");
    history.replaceState(null, "", u);
  };

  list.addEventListener("click", (e) => {
    const link = e.target.closest(".job-card .title");
    if (!link || !wide.matches || e.metaKey || e.ctrlKey || e.shiftKey) return;
    e.preventDefault();
    open(link.closest(".job-card"));
  });
  if (pane) pane.querySelector(".pane-close").addEventListener("click", close);
  const start = new URL(location.href).searchParams.get("open");
  if (start && wide.matches) open(document.getElementById("job-" + start));

  // Keys, while you're not typing in a box.
  const help = () => alert("Keys on Jobs\n\nj / k   next / previous job\no or Enter   open it\na   review and approve, or apply\n" +
                           "s   save it\nx   not for me (pick a reason)\nEsc   close the job beside the list");
  document.addEventListener("keydown", (e) => {
    if (e.target.closest("input, textarea, select, [contenteditable]") || e.metaKey || e.ctrlKey || e.altKey) return;
    const all = cards();
    const i = current ? all.indexOf(current) : -1;
    const press = (sel) => { const b = current && current.querySelector(sel); if (b) b.click(); };
    switch (e.key) {
      case "j": select(all[Math.min(i + 1, all.length - 1)]); break;
      case "k": select(all[Math.max(i - 1, 0)]); break;
      case "o": case "Enter": if (current) open(current); else return; break;
      case "a": press(".jc-actions a.btn"); break;
      case "s": press(".jc-actions form.inline button"); break;
      case "x": press(".jc-actions .pass-open"); break;
      case "Escape": close(); break;
      case "?": help(); break;
      default: return;
    }
    e.preventDefault();
  });
})();
