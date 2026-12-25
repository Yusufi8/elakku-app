// The welcome wizard (app/templates/welcome.html): copy buttons, and the local AI model's download progress.
(function () {
  document.querySelectorAll("button.copy").forEach(function (b) {
    b.addEventListener("click", function () {
      var text = b.getAttribute("data-copy").split("   (")[0];
      (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject()).then(function () {
        b.textContent = "Copied";
      }, function () { b.textContent = "Select and copy it"; });
    });
  });
  var pull = document.getElementById("pull"), out = document.getElementById("pull-progress");
  if (!pull) return;
  function show(d) {
    if (d.state === "downloading") {
      var pct = d.total ? Math.round(100 * d.done / d.total) : 0;
      out.innerHTML = '<progress max="100" value="' + pct + '"></progress> ' +
        (d.total ? pct + "% of " + (d.total / 1e9).toFixed(1) + " GB" : "Starting…");
      pull.disabled = true; pull.textContent = "Downloading…";
      setTimeout(poll, 1500);
    } else if (d.state === "ready") {
      out.textContent = "✓ The local AI is ready. Elakku uses it from now on.";
      pull.hidden = true;
    } else if (d.state === "failed") {
      out.textContent = "Didn't work: " + d.error + ". Is Ollama running? Open it once, then try again.";
      pull.disabled = false; pull.textContent = "Try again";
    }
  }
  function poll() { fetch("/welcome/ai/pull").then(function (r) { return r.json(); }).then(show); }
  pull.addEventListener("click", function () {
    fetch("/welcome/ai/pull", {method: "POST"}).then(function () { show({state: "downloading", done: 0, total: 0}); });
  });
  if (pull.getAttribute("data-state") === "downloading") poll();
})();
