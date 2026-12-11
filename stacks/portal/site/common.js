// Shared by every portal page (Status, NOC): small helpers, the live clock,
// the Dark/Light switch and the refresh timer. Plain JS, no library.

// ---- small helpers ----
const $ = id => document.getElementById(id);
const hhmmss = d => d.toLocaleTimeString([], { hour12: false });       // always 24 h
// Text from the backend comes from other systems: escape it before using it in HTML.
const esc = s => String(s).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));

// ---- live clock, every second ----
function tick() { $("clock").textContent = hhmmss(new Date()); }
tick();
setInterval(tick, 1000);

// ---- theme switch: dark by default, "light" is remembered ----
function applyTheme(theme) {
  document.documentElement.dataset.theme = theme;
  document.querySelector(`#theme input[value="${theme}"]`).checked = true;
}
$("theme").addEventListener("change", e => {
  try { localStorage.setItem("theme", e.target.value); } catch (err) { /* storage blocked: lasts until reload */ }
  applyTheme(e.target.value);
});
applyTheme(document.documentElement.dataset.theme === "light" ? "light" : "dark");

// ---- refresh: run now, every `everyMs`, and when "Refresh now" is clicked ----
function startRefresh(refresh, everyMs) {
  $("refresh-now").addEventListener("click", async e => {
    e.currentTarget.disabled = true;
    try { await refresh(); } finally { $("refresh-now").disabled = false; }
  });
  refresh();
  setInterval(refresh, everyMs);
}

// ---- GET one portal API; returns parsed JSON or throws with a short reason ----
async function getJson(url) {
  const r = await fetch(url, { signal: AbortSignal.timeout(15000) });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}
