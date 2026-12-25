// Applications board on a computer: drag a job to another column to move it there (saved right away).
(() => {
  const STATUS = { saved: "Shortlisted", applied: "Applied", interview: "Interview Scheduled", offer: "Offer Received", closed: "Rejected" };
  let dragged = null;
  document.addEventListener("dragstart", (e) => {
    dragged = e.target.closest(".app-card[draggable]");
    if (dragged) { dragged.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; }
  });
  document.addEventListener("dragend", () => {
    if (dragged) dragged.classList.remove("dragging");
    document.querySelectorAll(".column.drop").forEach((c) => c.classList.remove("drop"));
    dragged = null;
  });
  document.querySelectorAll(".column[data-stage]").forEach((col) => {
    col.addEventListener("dragover", (e) => { if (dragged) { e.preventDefault(); col.classList.add("drop"); } });
    col.addEventListener("dragleave", () => col.classList.remove("drop"));
    col.addEventListener("drop", async (e) => {
      e.preventDefault();
      col.classList.remove("drop");
      const card = dragged, from = card && card.closest(".column");
      if (!card || from === col) return;
      const body = new URLSearchParams({ status: STATUS[col.dataset.stage], back: "/tracker" });
      card.style.opacity = ".5";
      const r = await fetch(`/jobs/${card.dataset.id}/status`, { method: "POST", body, redirect: "manual" });
      card.style.opacity = "";
      if (r.type !== "opaqueredirect" && !r.ok) { alert("Couldn't move it. Try again."); return; }
      col.querySelector(".empty-col")?.remove();
      col.insertBefore(card, col.querySelector(".app-card"));
      col.classList.remove("is-empty");
      for (const c of [from, col]) {
        const n = c.querySelectorAll(".app-card").length;
        c.querySelector(".count").textContent = n;
        const link = document.querySelector(`.funnel a.stage-${c.dataset.stage} b`);
        if (link) link.textContent = n;
      }
      const sel = card.querySelector("select[name=status]");
      if (sel) sel.value = STATUS[col.dataset.stage];
    });
  });
})();
