// Entry point: routing, theme, server status, page initialisation.
import { $, $$, api, toast } from "./util.js";
import { initSource, source } from "./source.js";
import { initEditor, schedule as editSchedule } from "./editor.js";
import { initGeometry, ensureLoaded as geoLoad } from "./geometry.js";
import { initSweep } from "./sweep.js";
import { initResults, loadResults } from "./results.js";
import { initLabel, setActive as labelActive } from "./label.js";

const PAGES = ["editor", "geometry", "sweep", "results", "label", "methods"];
const WITH_SOURCE = new Set(["editor", "geometry", "sweep"]);
let editorStarted = false;

function route() {
  const page = PAGES.includes(location.hash.slice(1)) ? location.hash.slice(1) : "editor";
  document.body.dataset.page = page;
  $$(".page").forEach((p) => p.classList.toggle("on", p.id === "page-" + page));
  $$("#nav a").forEach((a) => a.classList.toggle("on", a.dataset.page === page));
  $("#sourcebar").classList.toggle("hidden", !WITH_SOURCE.has(page));
  labelActive(page === "label");
  if (page === "editor" && !editorStarted) { editorStarted = true; editSchedule(); }
  if (page === "geometry") geoLoad();
  if (page === "results") loadResults(true).catch((e) => toast(e.message, true));
  window.scrollTo({ top: 0 });
}

function initTheme() {
  $("#theme-toggle").addEventListener("click", () => {
    const cur = document.documentElement.dataset.theme
      || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
    const nxt = cur === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = nxt;
    try { localStorage.setItem("pl-theme", nxt); } catch (e) {}
    window.dispatchEvent(new Event("resize"));
  });
}

async function ping() {
  const s = $("#server-status");
  try {
    const r = await fetch("/api/experiment");
    s.className = "status " + (r.ok ? "ok" : "err");
    s.querySelector("span").textContent = r.ok ? "server connected" : "server error";
  } catch (e) {
    s.className = "status err"; s.querySelector("span").textContent = "server offline";
  }
}

async function main() {
  initTheme();
  try {
    await initSource();
  } catch (e) {
    toast("Cannot reach the PixelLab server. Start it with: python server.py", true);
    $("#server-status").className = "status err";
    return;
  }
  initEditor(); initGeometry(); initSweep(); initResults(); initLabel();
  source.onChange(() => { if (document.body.dataset.page !== "editor") editorStarted = false; });
  window.addEventListener("hashchange", route);
  route();
  ping(); setInterval(ping, 10000);
}
main();
