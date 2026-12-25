// The swipe deck (templates/swipe.html): one card at a time, Yes / No / Later / CV by swipe, button or arrow key.
// A choice waits a few seconds with an Undo before it's saved (like "undo send"), so a slip costs nothing.
(() => {
  const deck = document.getElementById("sw-deck");
  if (!deck) return;
  const bar = document.getElementById("sw-bar"), toast = document.getElementById("sw-toast");
  const sheet = document.getElementById("sw-sheet"), empty = document.getElementById("sw-empty");
  const count = document.getElementById("sw-count");
  const UNDO_MS = 8000, FAR = 100;
  const calm = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  let pending = null;  // {card, action, reason, timer}

  const cards = () => [...deck.querySelectorAll(".sw-card")].filter((c) => !c.dataset.out);
  const top = () => cards()[0];

  function refresh(focus = true) {
    const all = cards();
    all.forEach((c, i) => { c.hidden = i > 0; });
    empty.hidden = all.length > 0;
    bar.hidden = all.length === 0;
    count.textContent = all.length ? `${all.length} to go` : "";
    const c = all[0];
    if (!c) return;
    const step = c.dataset.step;
    bar.querySelector(".sw-yes-label").textContent = step === "cv" ? "Yes: make the CV" : step === "apply" ? "Apply" : "Yes";
    bar.querySelector("[data-act=yes]").setAttribute("aria-label", (step === "cv" ? "Yes, make the CV for " : step === "apply" ? "Apply to " : "Yes to ") + c.dataset.title);
    bar.querySelector("[data-act=no]").setAttribute("aria-label", "No to " + c.dataset.title);
    bar.querySelector("[data-act=later]").setAttribute("aria-label", "Later for " + c.dataset.title);
    bar.querySelector("[data-act=cv]").disabled = !c.dataset.cv;
    if (focus) c.focus({ preventScroll: true });
  }

  async function post(url, data) {
    const r = await fetch(url, { method: "POST", body: new URLSearchParams(data), headers: { Accept: "application/json" } });
    if (!r.ok) throw new Error((await r.text()).slice(0, 160) || `Elakku answered ${r.status}`);
    return r.json();
  }

  function say(text, link) {
    toast.hidden = false;
    toast.querySelector(".sw-toast-text").innerHTML = "";
    toast.querySelector(".sw-toast-text").append(text);
    if (link) {
      const a = document.createElement("a");
      a.href = link; a.textContent = " Fix it here";
      toast.querySelector(".sw-toast-text").append(a);
    }
    toast.querySelector(".sw-undo").hidden = !pending;
    toast.querySelector(".sw-reasons").hidden = !(pending && pending.action === "no");
    // Yes on a CV that's ready: apply straight away (the CV is approved first), or keep swiping.
    const apply = toast.querySelector(".sw-apply"), card = pending && pending.action === "yes" ? pending.card : null;
    apply.hidden = !(card && card.dataset.applyUrl);
    if (!apply.hidden) {
      apply.href = card.dataset.applyUrl;
      apply.textContent = card.dataset.applyLabel + (card.dataset.applyTab ? " ↗" : "");
      if (card.dataset.applyTab) { apply.target = "_blank"; apply.rel = "noopener"; } else { apply.removeAttribute("target"); }
    }
  }

  function putBack(card) {
    delete card.dataset.out;
    card.classList.remove("leaving", "fly-yes", "fly-no", "fly-later");
    card.style.transform = "";
    deck.insertBefore(card, top() || empty);
  }

  function commit() {
    if (!pending) return Promise.resolve(true);
    const p = pending;
    pending = null;
    clearTimeout(p.timer);
    toast.hidden = true;
    return post(`/swipe/${p.card.dataset.id}`, { action: p.action, reason: p.reason || "" })
      .then((r) => {
        if (r.ok) { p.card.remove(); return true; }
        putBack(p.card); refresh(); say(r.message, r.fix);  // e.g. a CV line your profile doesn't back
        return false;
      })
      .catch((e) => { putBack(p.card); refresh(); say("Couldn't save that choice: " + e.message); return false; });
  }

  function fly(card, action) {
    card.dataset.out = "1";
    card.classList.add("leaving", "fly-" + action);  // out of the layout at once: the next card takes its place
    setTimeout(() => { if (card.dataset.out) card.hidden = true; }, calm ? 0 : 220);
  }

  function choose(action) {
    const card = top();
    if (!card) return;
    if (action === "cv") return openCv(card);
    if (action === "yes" && card.dataset.step === "apply") { window.location.href = `/jobs/${card.dataset.id}#apply`; return; }
    if (action === "yes" && card.dataset.step === "cv") return makeCv(card);
    commit();  // the previous choice is final now
    fly(card, action);
    pending = { card, action, reason: "", timer: setTimeout(commit, UNDO_MS) };
    const name = card.dataset.title;
    say(action === "yes" ? `Yes: ${name}. Its CV is approved in a moment.` : action === "no" ? `No: ${name}.` : `Later: ${name} comes back tomorrow.`);
    refresh();
  }

  function undo() {
    if (!pending) return;
    clearTimeout(pending.timer);
    const card = pending.card;
    pending = null;
    toast.hidden = true;
    putBack(card);
    refresh();
  }

  async function makeCv(card) {
    commit();
    bar.querySelectorAll("button").forEach((b) => { b.disabled = true; });
    say(`Making the CV for ${card.dataset.title}… this takes about 10 seconds.`);
    try {
      const r = await post(`/swipe/${card.dataset.id}/make`, {});
      if (r.ok) { window.location.reload(); return; }  // the card comes back on top, with its CV to check
      say(r.message, r.fix);
    } catch (e) {
      say("Couldn't make the CV: " + e.message);
    }
    bar.querySelectorAll("button").forEach((b) => { b.disabled = false; });
    refresh(false);
  }

  function openSheet(title, fill) {
    sheet.querySelector(".sw-sheet-title").textContent = title;
    const body = sheet.querySelector(".sw-sheet-body");
    body.innerHTML = "";
    fill(body);
    sheet.showModal();
  }

  function openCv(card) {
    if (!card.dataset.cv) { say("No CV yet: say Yes and Elakku makes one for this job."); return; }
    const id = card.dataset.cv;
    openSheet("CV for " + card.dataset.title, (body) => {
      const links = document.createElement("p");
      links.className = "small";
      links.innerHTML = `<button type="button" class="pill-btn on" data-pages="1">1 page</button> <button type="button" class="pill-btn" data-pages="2">2 pages</button>
        · <a href="/cv/${id}">Check it line by line</a> · <a href="/cv/${id}/edit">Edit</a>`;
      const frame = document.createElement("iframe");
      frame.className = "sw-cv";
      frame.title = "CV preview";
      frame.src = `/cv/${id}/preview?pages=1`;
      links.addEventListener("click", (e) => {
        const b = e.target.closest("[data-pages]");
        if (!b) return;
        links.querySelectorAll("[data-pages]").forEach((x) => x.classList.toggle("on", x === b));
        frame.src = `/cv/${id}/preview?pages=${b.dataset.pages}`;
      });
      const ai = card.querySelector("template.sw-ai");
      const changed = ai ? JSON.parse(ai.dataset.new || "[]") : [];
      frame.addEventListener("load", () => mark(frame, changed));
      if (ai) body.append(ai.content.cloneNode(true));
      body.append(links, frame);
    });
  }

  // Changed lines stand out in the CV preview (same site, so the frame's page can be read)
  const squash = (t) => String(t || "").replace(/\s+/g, " ").trim();
  function mark(frame, texts) {
    const d = frame.contentDocument;
    if (!d || !texts.length) return;
    const wanted = texts.map(squash).filter((t) => t.length > 12);
    for (const el of d.querySelectorAll("li, p, div, span, h2, h3")) {
      const t = squash(el.textContent);
      if (el.children.length > 3 || !wanted.some((w) => t === w || (t.length < w.length + 40 && t.includes(w)))) continue;
      el.style.background = "#fff3b0";
      el.style.borderRadius = "3px";
    }
  }

  async function longJob(url, waiting) {
    sheet.querySelectorAll("[data-tailor], [data-untailor]").forEach((b) => { b.disabled = true; });
    const note = document.createElement("p");
    note.className = "small";
    note.setAttribute("role", "status");
    note.textContent = waiting;
    sheet.querySelector(".sw-sheet-body").prepend(note);
    try {
      const r = await post(url, {});
      note.textContent = r.message || (r.ok ? "Done." : "That didn't work.");
      if (r.ok) setTimeout(() => window.location.reload(), 900);
    } catch (e) {
      note.textContent = "That didn't work: " + e.message;
    }
    sheet.querySelectorAll("[data-tailor], [data-untailor]").forEach((b) => { b.disabled = false; });
  }
  sheet.addEventListener("click", (e) => {
    const t = e.target.closest("[data-tailor]"), u = e.target.closest("[data-untailor]");
    if (t) longJob(`/swipe/${t.dataset.tailor}/tailor`, "The AI is tailoring this CV to the job. With the AI on this laptop it can take a few minutes; you can keep this open.");
    if (u) longJob(`/cv/${u.dataset.untailor}/untailor`, "Putting back the CV without the AI changes…");
  });

  function openDetails(card) {
    openSheet(card.dataset.title, (body) => body.append(card.querySelector("template.sw-details").content.cloneNode(true)));
  }

  // Buttons
  bar.addEventListener("click", (e) => { const b = e.target.closest("[data-act]"); if (b) choose(b.dataset.act); });
  deck.addEventListener("click", (e) => {
    const b = e.target.closest("[data-open]");
    if (!b) return;
    const card = b.closest(".sw-card");
    if (b.dataset.open === "cv") openCv(card); else openDetails(card);
  });
  toast.querySelector(".sw-undo").addEventListener("click", undo);
  toast.querySelector(".sw-apply").addEventListener("click", (e) => {
    // Approve now. A form opens in a new tab at once; a page of Elakku's own opens once the approval is saved.
    if (e.currentTarget.target === "_blank") { commit(); return; }
    e.preventDefault();
    const href = e.currentTarget.href;
    commit().then((ok) => { if (ok) window.location.href = href; });
  });
  toast.querySelector(".sw-reasons").addEventListener("click", (e) => {
    const b = e.target.closest("[data-reason]");
    if (!b || !pending) return;
    pending.reason = b.dataset.reason;
    toast.querySelectorAll("[data-reason]").forEach((x) => x.classList.toggle("on", x === b));
    clearTimeout(pending.timer);
    pending.timer = setTimeout(commit, 2500);  // reason given: saved shortly, Undo still works until then
  });
  sheet.querySelector(".sw-close").addEventListener("click", () => sheet.close());
  sheet.addEventListener("click", (e) => { if (e.target === sheet) sheet.close(); });  // tap outside the sheet

  // Keyboard: arrows choose, U undoes
  document.addEventListener("keydown", (e) => {
    if (sheet.open || e.altKey || e.ctrlKey || e.metaKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
    const act = { ArrowRight: "yes", ArrowLeft: "no", ArrowDown: "later", ArrowUp: "cv" }[e.key];
    if (act) { e.preventDefault(); choose(act); }
    if (e.key === "u" || e.key === "U") undo();
  });

  // Swipes: the top card follows your finger; let go past the edge to choose, or come back to cancel
  let drag = null;
  deck.addEventListener("pointerdown", (e) => {
    const card = e.target.closest(".sw-card");
    if (!card || card !== top() || e.target.closest("button, a, template") || e.button > 0) return;
    drag = { card, x: e.clientX, y: e.clientY, dx: 0, dy: 0 };
    card.setPointerCapture(e.pointerId);
    card.classList.add("dragging");
  });
  deck.addEventListener("pointermove", (e) => {
    if (!drag) return;
    drag.dx = e.clientX - drag.x;
    drag.dy = e.clientY - drag.y;
    drag.card.style.transform = `translate(${drag.dx}px, ${drag.dy}px) rotate(${drag.dx / 22}deg)`;
    const dir = Math.abs(drag.dx) > Math.abs(drag.dy) ? (drag.dx > 0 ? "yes" : "no") : (drag.dy > 0 ? "later" : "");
    const strength = Math.min(1, Math.max(Math.abs(drag.dx), Math.abs(drag.dy)) / FAR);
    drag.card.querySelectorAll(".sw-stamp").forEach((s) => { s.style.opacity = s.classList.contains(dir) ? strength : 0; });
  });
  const release = (cancelled) => {
    if (!drag) return;
    const { card, dx, dy } = drag;
    drag = null;
    card.classList.remove("dragging");
    card.querySelectorAll(".sw-stamp").forEach((s) => { s.style.opacity = 0; });
    card.style.transform = "";
    if (cancelled) return;
    if (Math.abs(dx) > Math.abs(dy) && Math.abs(dx) > FAR) choose(dx > 0 ? "yes" : "no");
    else if (dy > FAR) choose("later");
    else if (dy < -FAR) choose("cv");
  };
  deck.addEventListener("pointerup", () => release(false));
  deck.addEventListener("pointercancel", () => release(true));

  // Leaving the page keeps a choice that's still waiting for its Undo time
  window.addEventListener("pagehide", () => {
    if (!pending) return;
    navigator.sendBeacon(`/swipe/${pending.card.dataset.id}`, new URLSearchParams({ action: pending.action, reason: pending.reason || "" }));
    pending = null;
  });

  refresh(false);
})();
