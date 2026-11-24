// Editor page: photometric / filtering pipeline, degradation maps, metrics, histograms.
import { $, $$, api, buildSliders, LatestRunner, fmt, toast, downloadURL, downloadText, loadImage } from "./util.js";
import { createCompare, fitBox } from "./compare.js";
import { histogram } from "./charts.js";
import { source } from "./source.js";

const MAPS = {
  ssim_loss: { name: "SSIM loss", desc: "1 − SSIM: where local structure changed (Wang et al. 2004)", lo: "0", hi: "≥ 0.5" },
  overshoot_edges: { name: "Gradient overshoot", desc: "|∇I_edit| / |∇I_orig| far from 1 on edges: halos & ringing, or softening", lo: "ratio 1", hi: "±1.5" },
  halo: { name: "Halo intensity", desc: "Overshoot beyond the original local min / max (bright and dark halos)", lo: "0", hi: "≥ 38 levels" },
  clipping: { name: "Clipping", desc: "Pixels newly clipped by the edit", clip: true },
  grad_decay: { name: "Detail loss", desc: "Local gradient-energy decay: detail removed by smoothing", lo: "none", hi: "all detail gone" },
};
const PRESETS = {
  overexpose: { alpha: 1.6, beta: 40, us_sigma: 0, us_k: 1, blur_sigma: 0 },
  crush: { alpha: 1.5, beta: -70, us_sigma: 0, us_k: 1, blur_sigma: 0 },
  oversharpen: { alpha: 1, beta: 0, us_sigma: 3, us_k: 3, blur_sigma: 0 },
  blur: { alpha: 1, beta: 0, us_sigma: 0, us_k: 1, blur_sigma: 5 },
};

let sliders, compare, runner, last = null, currentMap = "ssim_loss", origCache = {};
const EDIT_KEYS = ["alpha", "beta", "us_sigma", "us_k", "blur_sigma"];

export function initEditor() {
  sliders = buildSliders($("#page-editor .controls"), (key) => {
    if (key.startsWith("tau_")) { if (last) renderMetrics(last); } else schedule();
  });
  compare = createCompare($("#compare"));
  runner = new LatestRunner(run, { onBusy: (b) => $("#edit-busy").classList.toggle("on", b) });

  // view modes
  $$("#view-mode button").forEach((b) => b.addEventListener("click", () => {
    $$("#view-mode button").forEach((x) => x.classList.toggle("on", x === b));
    $$("#viewer .view").forEach((v) => v.classList.remove("on"));
    $({ compare: "#compare", heatmap: "#heatmap-view", side: "#side-view" }[b.dataset.view]).classList.add("on");
  }));
  // map chips
  $("#map-chips").innerHTML = Object.entries(MAPS).map(([k, m]) => `<button class="chip" data-map="${k}" title="${m.desc}">${m.name}</button>`).join("");
  $$("#map-chips .chip").forEach((c) => c.addEventListener("click", () => selectMap(c.dataset.map, true)));
  $("#heat-opacity").addEventListener("input", (e) => { $("#heat-top").style.opacity = e.target.value; });
  $("#heat-top").style.opacity = $("#heat-opacity").value;
  selectMap(currentMap);

  $("#reset-edit").addEventListener("click", () => { sliders.set({ alpha: 1, beta: 0, us_sigma: 0, us_k: 1, blur_sigma: 0 }, true); schedule(); });
  $$("[data-preset]").forEach((b) => b.addEventListener("click", () => { sliders.set(PRESETS[b.dataset.preset], true); schedule(); }));

  $("#dl-edited").addEventListener("click", () => last && downloadURL(last.edited, "pixellab_edited.jpg"));
  $("#dl-overlay").addEventListener("click", downloadOverlay);
  $("#dl-report").addEventListener("click", () => {
    if (!last) return;
    const report = { image: source.label(), width: last.width, height: last.height, params: last.params,
      metrics: last.metrics, warnings: warnings(last.metrics).map((w) => w.replace(/<[^>]+>/g, "")),
      edit_ms: last.edit_ms, generated: new Date().toISOString() };
    downloadText(JSON.stringify(report, null, 2), "pixellab_report.json");
  });
  source.onChange(() => schedule());
}

export function schedule() {
  if (!source.id) return;
  const params = Object.fromEntries(EDIT_KEYS.map((k) => [k, sliders.state[k]]));
  runner.request({ ...params, image_id: source.id, max_side: source.maxSide, fast: source.fast });
}

async function run(body) {
  const ck = `${body.image_id}@${body.max_side}`;
  const t0 = performance.now();
  const r = await api("/api/edit", { ...body, with_original: !origCache[ck] });
  if (r.original) origCache[ck] = r.original;
  r.original = origCache[ck];
  r.roundtrip_ms = performance.now() - t0;
  last = r;
  render(r);
}

function render(r) {
  compare.set(r.original, r.edited, r.width, r.height);
  fitBox($("#heat-stack"), r.width, r.height);
  $("#heat-base").src = r.edited;
  $("#side-orig").src = r.original; $("#side-edit").src = r.edited;
  selectMap(currentMap);
  $("#map-thumbs").innerHTML = Object.entries(MAPS).map(([k, m]) =>
    `<div class="thumb ${k === currentMap ? "on" : ""}" data-map="${k}"><img src="${r.heatmaps[k]}" alt="${m.name}" style="background:#000"><div>${m.name}</div></div>`).join("");
  $$("#map-thumbs .thumb").forEach((t) => t.addEventListener("click", () => selectMap(t.dataset.map, true)));
  renderMetrics(r);
  histogram($("#hist-o"), r.hist.original);
  histogram($("#hist-e"), r.hist.edited);
  $("#hist-o-clip").textContent = `· clipped ▲${fmt.pct(r.hist.original.clip_hi)} ▼${fmt.pct(r.hist.original.clip_lo)}`;
  $("#hist-e-clip").textContent = `· clipped ▲${fmt.pct(r.hist.edited.clip_hi)} ▼${fmt.pct(r.hist.edited.clip_lo)}`;
  const lat = r.metrics.latency_ms, el = $("#edit-latency");
  el.textContent = `analysis ${fmt.ms(lat)} · round trip ${fmt.ms(r.roundtrip_ms)}`;
  el.className = "latency " + (lat < 100 ? "ok" : "slow");
}

function selectMap(key, switchView = false) {
  currentMap = key;
  $$("#map-chips .chip").forEach((c) => c.classList.toggle("on", c.dataset.map === key));
  $$("#map-thumbs .thumb").forEach((t) => t.classList.toggle("on", t.dataset.map === key));
  const m = MAPS[key];
  $("#legend-bar").innerHTML = m.clip
    ? `<span><span class="sw" style="background:#ff3b30"></span>new highlight clipping (255)</span>
       <span><span class="sw" style="background:#2878ff"></span>new shadow clipping (0)</span><span class="dim">· ${m.desc}</span>`
    : `<span>${m.lo}</span><span class="ramp"></span><span>${m.hi}</span><span class="dim">· ${m.desc}</span>`;
  if (last) {
    $("#heat-top").src = last.heatmaps[key];
    $("#side-heat").src = last.heatmaps[key];
    $("#side-heat").style.background = "#000";
  }
  $("#side-heat-cap").textContent = m.name;
  // the clipping map is transparent where nothing clipped: show the image at full brightness beneath it
  $("#heat-base").style.filter = m.clip ? "none" : "";
  if (switchView) $('#view-mode button[data-view="heatmap"]').click();
}

function warnings(m) {
  const t = sliders.state, out = [];
  if (m.clip_new > t.tau_clip) out.push(`<b>Dynamic-range loss</b> — ${fmt.pct(m.clip_new)} of pixels newly clipped (${fmt.pct(m.clip_highlight)} highlights, ${fmt.pct(m.clip_shadow)} shadows).`);
  if (m.overshoot_ratio > t.tau_over) out.push(`<b>Haloing / ringing</b> — edge gradients amplified ${fmt.n(m.overshoot_ratio, 2)}× (τ = ${t.tau_over}).`);
  if (m.grad_decay > t.tau_decay) out.push(`<b>Detail loss</b> — ${fmt.pct(m.grad_decay, 0)} of gradient energy removed (τ = ${t.tau_decay}).`);
  if (m.ssim < t.tau_ssim) out.push(`<b>Structural change</b> — SSIM ${fmt.n(m.ssim, 3)} is below ${t.tau_ssim}.`);
  return out;
}

function card(k, v, d = "", cls = "", info = "") {
  return `<div class="metric ${cls}"><div class="k">${k}${info ? `<span class="info" title="${info}">ⓘ</span>` : ""}</div><div class="v">${v}</div><div class="d">${d}</div></div>`;
}

function renderMetrics(r) {
  const m = r.metrics, t = sliders.state;
  const dec = m.grad_decay;
  $("#metrics").innerHTML = [
    card("SSIM", fmt.n(m.ssim, 4), fmt.signed(m.ssim - 1, 4), m.ssim < t.tau_ssim ? "alert" : "", "Structural similarity (Wang et al. 2004), Gaussian window 11×11, σ = 1.5"),
    card("PSNR", m.psnr === null ? "∞" : fmt.n(m.psnr, 1) + " dB", `MSE ${fmt.n(m.mse, 1)}`),
    card("New clipping", fmt.pct(m.clip_new, 2), `▲ ${fmt.pct(m.clip_highlight)} · ▼ ${fmt.pct(m.clip_shadow)}`, m.clip_new > t.tau_clip ? "alert" : "", "Share of pixels clipped to 0 or 255 by the edit that were not clipped before"),
    card("Gradient overshoot", fmt.n(m.overshoot_ratio, 3) + "×", fmt.signed(m.overshoot_ratio - 1, 3), m.overshoot_ratio > t.tau_over ? "alert" : "", "Mean local |∇I_edit| / |∇I_orig| on edge pixels; > 1 = haloing"),
    card("Halo on edges", fmt.n(m.halo_edge_mean, 2), `${fmt.pct(m.halo_share)} of pixels`, "", "Mean intensity overshoot beyond the original local min/max, 8-bit levels"),
    card("Gradient decay", (dec >= 0 ? "" : "−") + fmt.n(Math.abs(dec), 3), Math.abs(dec) < 0.005 ? "no change" : dec > 0 ? "detail lost" : "detail amplified", dec > t.tau_decay ? "alert" : "", "1 − Σ|∇I_edit|² / Σ|∇I_orig|²"),
    card("Tenengrad ratio", fmt.n(m.tenengrad_ratio, 3) + "×", "focus baseline", "", "Krotkov (1988): mean Gx² + Gy², edited / original"),
    card("Laplacian-var ratio", fmt.n(m.lapvar_ratio, 3) + "×", "focus baseline", "", "Variance of the Laplacian, edited / original"),
    card("Analysis latency", fmt.ms(m.latency_ms), m.latency_ms < 100 ? "real-time ✓ (< 100 ms)" : "over 100 ms budget", m.latency_ms < 100 ? "good" : "alert",
      `${r.width}×${r.height} px · edit ${fmt.ms(r.edit_ms)} · ${source.fast ? "half-resolution" : "full-resolution"} analysis`),
  ].join("");
  const w = warnings(m);
  $("#warnings").innerHTML = w.length ? w.map((x) => `<div class="warn">⚠ ${x}</div>`).join("")
    : `<div class="okmsg">✓ No degradation warnings at the current thresholds.</div>`;
}

async function downloadOverlay() {
  if (!last) return;
  try {
    const [base, heat] = await Promise.all([loadImage(last.edited), loadImage(last.heatmaps[currentMap])]);
    const c = document.createElement("canvas"); c.width = base.width; c.height = base.height;
    const g = c.getContext("2d");
    if (!MAPS[currentMap].clip) g.filter = "brightness(0.55) saturate(0.6)";
    g.drawImage(base, 0, 0); g.filter = "none";
    g.globalAlpha = Number($("#heat-opacity").value);
    g.drawImage(heat, 0, 0, base.width, base.height);
    downloadURL(c.toDataURL("image/png"), `pixellab_${currentMap}.png`);
  } catch (e) { toast("Could not build the overlay image", true); }
}
