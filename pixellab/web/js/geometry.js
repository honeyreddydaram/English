// Geometry page: affine / homography warps and the three interpolation methods.
import { $, $$, api, buildSliders, LatestRunner, fmt, loadImage, cssVar } from "./util.js";
import { barChart } from "./charts.js";
import { source } from "./source.js";

const INTERPS = ["nearest", "bilinear", "bicubic"];
const COLOR = { nearest: "--s1", bilinear: "--s2", bicubic: "--s3" };
let sliders, runner, model = "affine", shown = "bilinear", last = null, imgs = {}, crop = { x: 0.5, y: 0.42 }, userCrop = false, cropFor = null;

export function initGeometry() {
  sliders = buildSliders($("#page-geometry .controls"), (key) => (key === "zoom" ? drawZooms() : schedule()));
  runner = new LatestRunner(run, { onBusy: (b) => $("#geo-busy").classList.toggle("on", b) });
  $$("#geo-model button").forEach((b) => b.addEventListener("click", () => {
    model = b.dataset.model;
    $$("#geo-model button").forEach((x) => x.classList.toggle("on", x === b));
    $("#affine-controls").classList.toggle("hidden", model !== "affine");
    $("#homography-controls").classList.toggle("hidden", model !== "homography");
    schedule();
  }));
  $$("#geo-interp button").forEach((b) => b.addEventListener("click", () => {
    shown = b.dataset.i;
    $$("#geo-interp button").forEach((x) => x.classList.toggle("on", x === b));
    showSelected();
  }));
  $("#reset-geo").addEventListener("click", () => {
    sliders.set({ angle: 15, scale: 0.85, shear: 0, tx: 0, ty: 0, tilt_x: 0.12, tilt_y: 0.06 }, true); schedule();
  });
  // crop selection on the original
  const wrap = $("#lens-wrap");
  let drag = false;
  const pick = (e) => {
    const r = $("#geo-orig").getBoundingClientRect();
    crop = { x: Math.min(Math.max((e.clientX - r.left) / r.width, 0), 1), y: Math.min(Math.max((e.clientY - r.top) / r.height, 0), 1) };
    drawZooms();
  };
  wrap.addEventListener("pointerdown", (e) => { drag = true; userCrop = true; wrap.setPointerCapture(e.pointerId); pick(e); });
  wrap.addEventListener("pointermove", (e) => drag && pick(e));
  wrap.addEventListener("pointerup", () => (drag = false));
  $("#zooms").innerHTML = ["original", ...INTERPS].map((k) =>
    `<figure><canvas data-k="${k}"></canvas><figcaption><b>${k === "original" ? "Original" : k}</b> <span data-cap="${k}" class="dim"></span></figcaption></figure>`).join("");
  source.onChange(() => { if (document.body.dataset.page === "geometry") schedule(); else last = null; });
  new ResizeObserver(() => drawLens()).observe($("#geo-orig"));
}

export function schedule() {
  if (!source.id) return;
  const s = sliders.state;
  runner.request({ image_id: source.id, max_side: source.maxSide, model, angle: s.angle, scale: s.scale,
    tx: s.tx, ty: s.ty, shear: s.shear, tilt_x: s.tilt_x, tilt_y: s.tilt_y });
}
export function ensureLoaded() { if (!last) schedule(); }

async function run(body) {
  const r = await api("/api/geometry", body);
  const loaded = await Promise.all([loadImage(r.original), ...INTERPS.map((i) => loadImage(r.interps[i].roundtrip))]);
  imgs = { original: loaded[0], nearest: loaded[1], bilinear: loaded[2], bicubic: loaded[3] };
  const key = body.image_id + "@" + body.max_side;
  if (cropFor !== key) { cropFor = key; userCrop = false; }
  if (!userCrop && r.focus) crop = { x: r.focus[0], y: r.focus[1] };
  last = r;
  render(r);
}

function render(r) {
  // matrix
  const M = r.matrix, rows = M.length;
  $("#matrix-title").innerHTML = r.model === "affine"
    ? "Affine matrix A <span class='dim'>(x′ = A·[x, y, 1]ᵀ)</span>"
    : "Homography H <span class='dim'>(x′ ∼ H·x, homogeneous coordinates)</span>";
  const mx = $("#matrix");
  mx.style.gridTemplateColumns = "repeat(3, auto)";
  mx.innerHTML = M.flatMap((row, i) => row.map((v, j) =>
    `<span class="${rows === 3 && i === 2 && j < 2 ? "persp" : ""}">${Math.abs(v) < 1e-3 && v !== 0 ? v.toExponential(2) : v.toFixed(4)}</span>`)).join("");
  $("#matrix-note").innerHTML = r.model === "affine"
    ? `det(A<sub>2×2</sub>) = ${fmt.n(r.det, 4)} → area scale. Parallel lines stay parallel.`
    : `det(H) = ${fmt.n(r.det, 4)} · <span style="color:var(--accent)">h₃₁, h₃₂</span> are the perspective terms that make parallel lines converge.`;
  $("#valid-area").textContent = `· valid area ${fmt.pct(r.valid_area, 0)} of the frame`;

  // table
  const rowsDef = [
    ["Cycle MSE", "cycle_mse", 3, "min"], ["PSNR (dB)", "cycle_psnr", 2, "max"], ["SSIM", "cycle_ssim", 4, "max"],
    ["Edge attenuation", "edge_attenuation", 4, "min"], ["HF energy loss", "hf_loss", 4, null],
    ["Tenengrad ratio", "tenengrad_ratio", 3, null], ["Warp time", "warp_ms", 2, "min"],
  ];
  const th = INTERPS.map((i) => `<th><span class="sw" style="background:var(${COLOR[i]})"></span>${i}</th>`).join("");
  $("#geo-table").innerHTML = `<thead><tr><th>Measure</th>${th}</tr></thead><tbody>` + rowsDef.map(([name, k, d, best]) => {
    const vals = INTERPS.map((i) => r.interps[i].metrics[k]);
    const target = best === "min" ? Math.min(...vals) : best === "max" ? Math.max(...vals) : null;
    return `<tr><td>${name}${best ? (best === "min" ? " ↓" : " ↑") : ""}</td>` + vals.map((v) =>
      `<td class="${target !== null && v === target ? "best" : ""}">${k === "warp_ms" ? fmt.ms(v) : fmt.n(v, d)}</td>`).join("") + "</tr>";
  }).join("") + "</tbody>";

  $("#geo-orig").src = r.original;
  showSelected();
  drawZooms();

  const col = (i) => cssVar(COLOR[i]);
  barChart($("#geo-bar-mse"), { groups: ["Cycle-drift MSE", "Warp time (ms)"],
    series: INTERPS.map((i) => ({ name: i, color: col(i), values: [r.interps[i].metrics.cycle_mse, r.interps[i].metrics.warp_ms] })) });
  barChart($("#geo-bar-loss"), { groups: ["Edge attenuation", "HF energy loss"],
    series: INTERPS.map((i) => ({ name: i, color: col(i), values: [r.interps[i].metrics.edge_attenuation, r.interps[i].metrics.hf_loss] })) });
}

function showSelected() {
  if (!last) return;
  $("#geo-warped").src = last.interps[shown].warped;
  $("#geo-error").src = last.interps[shown].error;
}

function cropRect() {
  const o = imgs.original; if (!o) return null;
  // crop side so that the crop shown in a ~quarter-width panel is magnified ≈ zoom×
  const z = sliders.state.zoom, cs = Math.max(8, Math.round(Math.min(o.width, o.height) / (z * 2.2)));
  const x = Math.round(Math.min(Math.max(crop.x * o.width - cs / 2, 0), o.width - cs));
  const y = Math.round(Math.min(Math.max(crop.y * o.height - cs / 2, 0), o.height - cs));
  return { x, y, cs, W: o.width, H: o.height };
}

function drawZooms() {
  const c = cropRect(); if (!c) return;
  for (const cv of $$("#zooms canvas")) {
    const k = cv.dataset.k, im = imgs[k]; if (!im) continue;
    cv.width = c.cs; cv.height = c.cs;
    const g = cv.getContext("2d"); g.imageSmoothingEnabled = false;
    g.drawImage(im, c.x, c.y, c.cs, c.cs, 0, 0, c.cs, c.cs);
    const cap = $(`[data-cap="${k}"]`);
    if (k !== "original" && last) cap.textContent = `· MSE ${fmt.n(last.interps[k].metrics.cycle_mse, 1)}`;
    else cap.textContent = `· ${c.cs}×${c.cs} px crop`;
  }
  drawLens();
}

function drawLens() {
  const c = cropRect(), img = $("#geo-orig"), lens = $("#lens");
  if (!c || !img.clientWidth) return;
  const s = img.clientWidth / c.W;
  Object.assign(lens.style, { left: c.x * s + "px", top: c.y * s + "px", width: c.cs * s + "px", height: c.cs * s + "px" });
}
