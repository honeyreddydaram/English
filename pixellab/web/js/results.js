// Results page: batch experiment figures, tables and an interactive trial explorer.
import { $, $$, api, fmt, cssVar, esc } from "./util.js";
import { scatter } from "./charts.js";

const OPS = { brightness_contrast: "Brightness / contrast", unsharp_mask: "Unsharp mask", gaussian_blur: "Gaussian blur", geometric_warp: "Geometric warp" };
const OPCOL = { brightness_contrast: "--s1", unsharp_mask: "--s2", gaussian_blur: "--s3", geometric_warp: "--s4" };
const TABLE_TITLES = { sensitivity: "Sensitivity (means over images)", interpolation: "Interpolation (RQ2)", correlations: "Metric correlations (RQ1)",
  roc_auc: "Warning detectors: ROC / AUC vs visual labels", latency: "Latency (RQ3)", failure_modes: "Failure modes: clipping warnings by category (%)" };
let R = null, loaded = false, ops = new Set(Object.keys(OPS)), sets = new Set(["kodak", "edge"]);

export async function loadResults(force = false) {
  if (loaded && !force) return;
  R = await api("/api/results");
  loaded = true;
  $("#results-empty").classList.toggle("hidden", R.available);
  $("#results-body").classList.toggle("hidden", !R.available);
  if (!R.available) return;
  $("#results-kpis").innerHTML = [
    ["Trials", R.n_trials, "6 steps × 4 operations × images"],
    ["Images", R.n_images, `${R.n_images - R.n_edge} Kodak · ${R.n_edge} edge cases`],
    ["Geometric round trips", R.n_geometric, "2 warp models × 3 interpolations"],
    ["Visually labelled", R.n_labels, R.n_labels ? "used for ROC / AUC" : "label some in “Label trials”"],
  ].map(([k, v, d]) => `<div class="metric"><div class="k">${k}</div><div class="v">${v}</div><div class="d">${d}</div></div>`).join("");

  $("#rt-figures").innerHTML = R.figures.length
    ? `<div class="figgrid">${R.figures.map((f) => `<div class="card" data-src="${f.url}"><div class="chart-title">${esc(f.name.replace(/_/g, " ").replace(/^fig(\d)/, "Figure $1 ·"))}</div><img src="${f.url}" alt="${esc(f.name)}" loading="lazy"></div>`).join("")}</div>`
    : `<div class="card empty">Run <code>python scripts/make_figures.py</code> to create the figures.</div>`;
  $$("#rt-figures [data-src]").forEach((c) => c.addEventListener("click", () => {
    const lb = $("#lightbox"); lb.querySelector("img").src = c.dataset.src; lb.classList.remove("hidden");
  }));

  $("#rt-tables").innerHTML = Object.entries(R.tables).map(([name, rows]) => {
    if (!rows.length) return "";
    const cols = Object.keys(rows[0]);
    return `<div class="card"><div class="chart-title">${TABLE_TITLES[name] || name}</div><div class="tablewrap"><table class="table">
      <thead><tr>${cols.map((c) => `<th>${esc(c)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r) => `<tr>${cols.map((c) => `<td>${typeof r[c] === "number" ? (Number.isInteger(r[c]) ? r[c] : (Math.abs(r[c]) < 1e-3 && r[c] !== 0 ? r[c].toExponential(2) : r[c].toFixed(4))) : esc(r[c] ?? "")}</td>`).join("")}</tr>`).join("")}</tbody>
      </table></div></div>`;
  }).join("") || `<div class="card empty">No tables yet — run <code>python scripts/make_figures.py</code>.</div>`;

  const opt = (c) => `<option value="${c}">${c}</option>`;
  $("#ex-x").innerHTML = R.numeric_columns.map(opt).join("");
  $("#ex-y").innerHTML = R.numeric_columns.map(opt).join("");
  $("#ex-x").value = R.numeric_columns.includes("grad_decay") ? "grad_decay" : R.numeric_columns[0];
  $("#ex-y").value = R.numeric_columns.includes("ssim") ? "ssim" : R.numeric_columns[1];
  $("#ex-ops").innerHTML = Object.entries(OPS).map(([k, v]) => `<button class="chip on" data-op="${k}"><span class="sw" style="display:inline-block;width:8px;height:8px;border-radius:50%;background:var(${OPCOL[k]});margin-right:5px"></span>${v}</button>`).join("");
  $("#ex-sets").innerHTML = `<button class="chip on" data-set="kodak">Kodak</button><button class="chip on" data-set="edge">Edge cases</button>`;
  $$("#ex-ops .chip").forEach((c) => c.addEventListener("click", () => { toggle(ops, c.dataset.op); c.classList.toggle("on"); explore(); }));
  $$("#ex-sets .chip").forEach((c) => c.addEventListener("click", () => { toggle(sets, c.dataset.set); c.classList.toggle("on"); explore(); }));
  $("#ex-x").onchange = explore; $("#ex-y").onchange = explore;
}

const toggle = (s, v) => (s.has(v) ? s.delete(v) : s.add(v));

function pearson(xs, ys) {
  const n = xs.length; if (n < 3) return null;
  const mx = xs.reduce((a, b) => a + b, 0) / n, my = ys.reduce((a, b) => a + b, 0) / n;
  let sxy = 0, sxx = 0, syy = 0;
  for (let i = 0; i < n; i++) { const dx = xs[i] - mx, dy = ys[i] - my; sxy += dx * dy; sxx += dx * dx; syy += dy * dy; }
  return sxy / Math.sqrt(sxx * syy);
}

export function explore() {
  if (!R || !R.available) return;
  const x = $("#ex-x").value, y = $("#ex-y").value;
  const rows = R.trials.filter((t) => ops.has(t.op) && sets.has(t.set) && Number.isFinite(t[x]) && Number.isFinite(t[y]));
  const r = pearson(rows.map((t) => t[x]), rows.map((t) => t[y]));
  $("#ex-title").textContent = `${y} vs ${x}  ·  Pearson r = ${r === null ? "—" : r.toFixed(3)}  (n = ${rows.length})`;
  scatter($("#ex-plot"), {
    xLabel: x, yLabel: y,
    series: Object.keys(OPS).filter((o) => ops.has(o)).map((o) => ({
      name: OPS[o], color: cssVar(OPCOL[o]),
      points: rows.filter((t) => t.op === o).map((t) => ({ x: t[x], y: t[y], label: `${t.image} · ${OPS[o]} · step ${t.step} (${t.params})` })),
    })),
  });
}

export function initResults() {
  $$("#results-tabs button").forEach((b) => b.addEventListener("click", () => {
    $$("#results-tabs button").forEach((x) => x.classList.toggle("on", x === b));
    $$(".rtab").forEach((t) => t.classList.add("hidden"));
    $("#rt-" + b.dataset.t).classList.remove("hidden");
    if (b.dataset.t === "explore") explore();
  }));
  $("#lightbox").addEventListener("click", () => $("#lightbox").classList.add("hidden"));
}
