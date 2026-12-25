// Copy buttons: <button data-copy="text"> or <button data-copy-from="element-id">
document.addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-copy], [data-copy-from]");
  if (!btn) return;
  e.preventDefault();
  const src = btn.dataset.copyFrom ? document.getElementById(btn.dataset.copyFrom) : null;
  const text = src ? (src.value !== undefined ? src.value : src.innerText) : btn.dataset.copy;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    const ta = document.createElement("textarea");
    ta.value = text; document.body.appendChild(ta); ta.select(); document.execCommand("copy"); ta.remove();
  }
  const old = btn.textContent;
  btn.textContent = "Copied";
  setTimeout(() => (btn.textContent = old), 1200);
});

// Show / Hide next to a password box, to check what you typed.
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-show-password]");
  if (!btn) return;
  const input = btn.parentElement.querySelector("input");
  const hidden = input.type === "password";
  input.type = hidden ? "text" : "password";
  btn.textContent = hidden ? "Hide" : "Show";
  btn.setAttribute("aria-label", hidden ? "Hide password" : "Show password");
  input.focus();
});
// Typed passwords go back to hidden before the form is sent, so the browser saves them as passwords.
document.addEventListener("submit", (e) => {
  e.target.querySelectorAll("[data-show-password]").forEach((btn) => {
    btn.parentElement.querySelector("input").type = "password";
  });
});

// Text boxes in forms grow with their text, so long lines are readable on a phone without scrolling inside the box.
const grow = (ta) => { if (ta.offsetParent === null) return; ta.style.height = "auto"; ta.style.height = ta.scrollHeight + 2 + "px"; };
const growAll = (root) => root.querySelectorAll("main form textarea:not(.code)").forEach(grow);
document.addEventListener("input", (e) => { if (e.target.matches("main form textarea:not(.code)")) grow(e.target); });
document.addEventListener("toggle", (e) => { if (e.target.open) growAll(e.target); }, true);
addEventListener("load", () => growAll(document));

// Job page tabs: links to #fit, #cv … show one panel. The address keeps the tab, so reloads and redirects land on it.
document.documentElement.classList.add("js");
const tabBar = document.querySelector(".tabs[data-default]");
if (tabBar) {
  const panels = [...document.querySelectorAll(".tab-panel")];
  const ids = panels.map((p) => p.id);
  const show = (id, scroll) => {
    // A link to a section inside a tab (#referral, #calendar) opens that tab and scrolls to the section.
    const inner = !ids.includes(id) && id ? document.getElementById(id) : null;
    const owner = inner && inner.closest(".tab-panel");
    if (owner) id = owner.id;
    if (!ids.includes(id)) id = tabBar.dataset.default;
    panels.forEach((p) => (p.hidden = p.id !== id));
    tabBar.querySelectorAll("a").forEach((a) => a.setAttribute("aria-selected", a.hash === "#" + id));
    if (owner) inner.scrollIntoView({ block: "start" });
    else if (scroll && tabBar.getBoundingClientRect().top < 0) tabBar.scrollIntoView({ block: "start" });
  };
  document.addEventListener("click", (e) => {
    const a = e.target.closest(".tabs a, [data-tab-link]");
    if (!a) return;
    e.preventDefault();
    history.replaceState(null, "", a.hash);
    show(a.hash.slice(1), true);
    if (a.matches("[data-tab-link]")) tabBar.scrollIntoView({ behavior: "smooth", block: "start" });
  });
  addEventListener("hashchange", () => show(location.hash.slice(1), true));
  show(location.hash.slice(1), false);
  // Keep the tabs just under the sticky top bar.
  const bar = document.querySelector(".topbar");
  if (bar) document.documentElement.style.setProperty("--topbar-h", bar.offsetHeight + "px");
}

// Lets Elakku be added to a phone's home screen. Only works over https or on this computer.
if ("serviceWorker" in navigator && window.isSecureContext) navigator.serviceWorker.register("/sw.js").catch(() => {});

// Feels faster: a page starts loading when your finger touches its link (or the mouse rests on it for a moment),
// before the tap ends. Only this site's plain page links, each once.
const fetched = new Set();
const prefetch = (a) => {
  if (!a || a.target || a.hasAttribute("download") || a.origin !== location.origin || a.pathname.startsWith("/files/")
      || a.pathname === location.pathname && a.search === location.search || fetched.has(a.href)) return;
  fetched.add(a.href);
  const l = document.createElement("link");
  l.rel = "prefetch"; l.href = a.href;
  document.head.appendChild(l);
};
let hover;
document.addEventListener("touchstart", (e) => prefetch(e.target.closest("a[href]")), { passive: true });
document.addEventListener("mouseover", (e) => {
  clearTimeout(hover);
  const a = e.target.closest("a[href]");
  if (a) hover = setTimeout(() => prefetch(a), 80);
});

// Buttons answer the moment you press them: the one that sent the form shows it's working, and can't be pressed
// twice (a slow server then can't get the same thing twice). Forms with their own onsubmit keep theirs.
document.addEventListener("submit", (e) => {
  const form = e.target;
  if (e.defaultPrevented || form.method.toLowerCase() !== "post") return;
  const btn = e.submitter;
  if (!btn || btn.disabled) return;
  setTimeout(() => {  // after the browser has taken the button's name/value into the form
    btn.disabled = true;
    btn.classList.add("busy");
  }, 0);
});
addEventListener("pageshow", () => document.querySelectorAll("button.busy").forEach((b) => { b.disabled = false; b.classList.remove("busy"); }));

// Tab rows that scroll sideways (Where on Jobs): show the chosen one.
document.querySelectorAll(".place-tabs .on").forEach((t) => t.scrollIntoView({ block: "nearest", inline: "center" }));

// Light, Dark or Auto (follows the device), remembered on this device.
const markTheme = () => {
  const now = document.documentElement.dataset.theme || "";
  document.querySelectorAll("[data-theme-set]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.themeSet === now)));
};
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-theme-set]");
  if (!b) return;
  const t = b.dataset.themeSet;
  if (t) document.documentElement.dataset.theme = t; else delete document.documentElement.dataset.theme;
  try { t ? localStorage.setItem("elakku.theme", t) : localStorage.removeItem("elakku.theme"); } catch {}
  markTheme();
});
markTheme();

// "Not for me" in a list: one reasons box for the page, pointed at the card's job.
document.addEventListener("click", (e) => {
  const open = e.target.closest("[data-pass]");
  const box = document.getElementById("pass-dialog");
  if (open && box) {
    box.querySelector("form").action = `/jobs/${open.dataset.pass}/status`;
    box.showModal();
  } else if (box && (e.target.closest(".pass-cancel") || e.target === box)) {
    box.close();
  }
});

// Labels written as <label>Name</label><input>: tie each to its box, so a screen reader reads the label with the box
// and a tap on the label goes to it. (The script is deferred, so the page is all there.)
let labelN = 0;
document.querySelectorAll("label:not([for])").forEach((label) => {
  if (label.querySelector("input, select, textarea")) return;
  const next = label.nextElementSibling;
  if (!next) return;
  const inside = next.querySelectorAll("input, select, textarea");  // a wrapper such as password + Show
  const box = next.matches("input, select, textarea") ? next : inside.length === 1 ? inside[0] : null;
  if (!box || box.type === "hidden" || box.labels?.length) return;
  if (!box.id) box.id = `f-${++labelN}`;
  label.htmlFor = box.id;
});

// The Android app (android/): "Open in the app" hands this page's own address to it (elakku://open?url=…; the app
// asks before using it). Shown on Android phones only; [data-origin] shows the address to type.
document.querySelectorAll("[data-origin]").forEach((el) => { el.textContent = location.origin; });
if (/Android/i.test(navigator.userAgent)) {
  document.querySelectorAll("[data-app-open]").forEach((el) => {
    if (el.tagName === "A") el.href = `elakku://open?url=${encodeURIComponent(location.origin)}`;
    el.hidden = false;
  });
}
