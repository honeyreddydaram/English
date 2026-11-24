// Label page: one-click visual labels (acceptable / degraded) for the ROC / AUC analysis.
import { $, api, toast, esc } from "./util.js";

const OPS = { brightness_contrast: "Brightness / contrast", unsharp_mask: "Unsharp mask", gaussian_blur: "Gaussian blur", geometric_warp: "Geometric warp" };
let trial = null, skipped = [], busy = false, active = false;

function target() {
  let v = 120; try { v = Number(localStorage.getItem("pl-label-target")) || 120; } catch (e) {}
  return v;
}

export function initLabel() {
  $("#label-target").value = target();
  $("#label-target").addEventListener("change", (e) => { try { localStorage.setItem("pl-label-target", e.target.value); } catch (er) {} progress(lastStats); });
  $("#lb-ok").addEventListener("click", () => submit("acceptable"));
  $("#lb-bad").addEventListener("click", () => submit("degraded"));
  $("#lb-skip").addEventListener("click", () => { if (trial) { skipped.push(trial.id); next(); } });
  $("#lb-undo").addEventListener("click", async () => {
    const r = await api("/api/label/undo", {}); toast("Last label removed"); progress(r.stats); skipped = []; next();
  });
  document.addEventListener("keydown", (e) => {
    if (!active || e.target.matches("input, select, [contenteditable]")) return;
    const k = e.key.toLowerCase();
    if (k === "a") submit("acceptable");
    else if (k === "d") submit("degraded");
    else if (k === "s") $("#lb-skip").click();
    else if (k === "u") $("#lb-undo").click();
  });
}

export function setActive(on) { active = on; if (on && !trial) next(); }

let lastStats = { total: 0, by_op: {} };
function progress(stats) {
  lastStats = stats;
  const t = Number($("#label-target").value) || 120;
  $("#label-bar").style.width = Math.min(stats.total / t * 100, 100) + "%";
  $("#label-count").textContent = `${stats.total} / ${t} labelled`;
  const rows = Object.keys(OPS).map((op) => {
    const s = stats.by_op[op] || {};
    return `<tr><td>${OPS[op]}</td><td>${s.acceptable || 0}</td><td>${s.degraded || 0}</td><td>${(s.acceptable || 0) + (s.degraded || 0)}</td></tr>`;
  }).join("");
  $("#label-stats").innerHTML = `<thead><tr><th>Operation</th><th>Acceptable</th><th>Degraded</th><th>Total</th></tr></thead><tbody>${rows}</tbody>`;
}

async function next() {
  const r = await api("/api/label/next?skip=" + encodeURIComponent(skipped.join(",")));
  $("#label-empty").classList.toggle("hidden", r.available);
  $("#label-body").classList.toggle("hidden", !r.available);
  if (!r.available) return;
  progress(r.stats);
  trial = r.trial;
  if (!trial) {
    $("#trial-meta").innerHTML = `<span class="pill accent">All ${r.total_trials} trials are labelled 🎉</span>`;
    return;
  }
  $("#trial-meta").innerHTML = `<span class="pill accent">${OPS[trial.op]}</span><span class="pill">step ${trial.step} / 6</span>
    <span class="pill">${esc(trial.params)}</span><span class="pill">${esc(trial.image)}</span><code class="dim">${esc(trial.id)}</code>`;
  $("#label-orig").src = trial.original;
  $("#label-edit").src = trial.edited;
  $("#label-edit-cap").textContent = trial.op === "geometric_warp" ? "Edited (round trip T⁻¹(T(I)), bilinear homography)" : "Edited";
}

async function submit(label) {
  if (!trial || busy) return;
  busy = true;
  try {
    const r = await api("/api/label", { trial_id: trial.id, label });
    progress(r.stats);
    toast(label === "acceptable" ? "✓ Acceptable" : "✕ Degraded");
    await next();
  } catch (e) { toast(e.message, true); }
  busy = false;
}
