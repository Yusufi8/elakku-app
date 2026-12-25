const $ = (id) => document.getElementById(id);
chrome.storage.local.get({ server: "http://127.0.0.1:8000", key: "" }, (s) => { $("server").value = s.server; $("key").value = s.key; });

$("save").onclick = async () => {
  const server = $("server").value.trim().replace(/\/+$/, "") || "http://127.0.0.1:8000";
  const key = $("key").value.trim();
  if (!/^https?:\/\//.test(server)) return ($("msg").textContent = "The address must start with http:// or https://");
  // Addresses other than this laptop need your permission once.
  if (!/^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/.test(server)) {
    const ok = await chrome.permissions.request({ origins: [server + "/*"] });
    if (!ok) return ($("msg").textContent = "Permission not given, so the extension can't reach that address.");
  }
  await chrome.storage.local.set({ server, key });
  chrome.runtime.sendMessage({ type: "ping" }, (r) => {
    $("msg").textContent = r.error ? r.error : `Connected${r.name ? " as " + r.name : ""}. You can close this tab.`;
  });
};
