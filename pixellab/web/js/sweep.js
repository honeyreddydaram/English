// Sweep page: run the six experimental steps of one operation on the current image.
import { $, $$, api, fmt, toast, cssVar, downloadText, esc } from "./util.js";
import { lineChart } from "./charts.js";
import { source } from "./source.js";

const OPS = { brightness_contrast: "Brightness / contrast", unsharp_mask: "Unsharp mask", gaussian_blur: "Gaussian blur", geometric_warp: "Geometric warp" };
const MEASURES = {
  photometric: { ssim: "SSIM", psnr: "PSNR (dB)", clip_new: "New clipping share", overshoot_ratio: "Gradient overshoot ratio",
    halo_edge_mean: "Halo on edges (levels)", grad_decay: "Gradient-energy decay", tenengrad_ratio: "Tenengrad ratio", lapvar_ratio: "Laplacian-variance ratio" },
  geometric_warp: { cycle_mse: "Cycle-drift MSE", cycle_psnr: "Cycle PSNR (dB)", cycle_ssim: "Cycle SSIM",
    edge_attenuation: "Edge attenuation", hf_loss: "HF energy loss", tenengrad_ratio: "Tenengrad ratio" },
};
const DEFAULT_PICK = {
  brightness_contrast: ["ssim", "clip_new", "psnr", "tenengrad_ratio"],
  unsharp_mask: ["ssim", "overshoot_ratio", "halo_edge_mean", "tenengrad_ratio"],
  gaussian_blur: ["ssim", "grad_decay", "tenengrad_ratio", "lapvar_ratio"],
  geometric_warp: ["cycle_mse", "edge_attenuation", "cycle_ssim", "hf_loss"],
};
let op = "unsharp_mask", data = null, picked = new Set(DEFAULT_PICK[op]);

export function initSweep() {
  $("#sweep-op").innerHTML = Object.entries(OPS).map(([k, v]) => `<button data-op="${k}" class="${k === op ? "on" : ""}">${v}</button>`).join("");
  $$("#sweep-op button").forEach((b) => b.addEventListener("click", () => {
    op = b.dataset.op; picked = new Set(DEFAULT_PICK[op]);
    $$("#sweep-op button").forEach((x) => x.classList.toggle("on", x === b));
    run();
  }));
  $("#run-sweep").addEventListener("click", run);
  $("#dl-sweep").addEventListener("click", () => {
    if (!data) return;
    const cols = Object.keys(data.rows[0]);
    const csv = [cols.join(","), ...data.rows.map((r) => cols.map((c) => JSON.stringify(r[c] ?? "")).join(","))].join("\n");
    downloadText(csv, `sweep_${data.op}.csv`, "text/csv");
  });
}

async function run() {
  if (!source.id) return;
  const btn = $("#run-sweep"); btn.disabled = true; btn.textContent = "Running…";
  try {
    data = await api("/api/sweep", { image_id: source.id, max_side: Math.min(source.maxSide, 1024), op });
    render();
  } catch (e) { toast(e.message, true); }
  btn.disabled = false; btn.textContent = "▶ Run sweep";
}

function render() {
  $("#sweep-thumbs").innerHTML = data.thumbs.map((t, i) =>
    `<figure><img src="${t.src}" alt="step ${i + 1}"><figcaption>Step ${i + 1} · ${esc(t.params)}</figcaption></figure>`).join("");
  const defs = data.op === "geometric_warp" ? MEASURES.geometric_warp : MEASURES.photometric;
  $("#sweep-measures").innerHTML = Object.entries(defs).map(([k, v]) => `<button class="chip ${picked.has(k) ? "on" : ""}" data-m="${k}">${v}</button>`).join("");
  $$("#sweep-measures .chip").forEach((c) => c.addEventListener("click", () => {
    picked.has(c.dataset.m) ? picked.delete(c.dataset.m) : picked.add(c.dataset.m); render();
  }));
  const groups = {};
  for (const r of data.rows) (groups[r.series] ||= []).push(r);
  const colorFor = (name) => {
    const interp = name.split(" · ")[0];
    return cssVar({ nearest: "--s1", bilinear: "--s2", bicubic: "--s3" }[interp] || "--accent");
  };
  const box = $("#sweep-charts"); box.innerHTML = "";
  for (const k of Object.keys(defs).filter((k) => picked.has(k))) {
    const card = document.createElement("div"); card.className = "card chart-card";
    card.innerHTML = `<div class="chart-title">${defs[k]}</div><div class="plot"></div>`;
    box.appendChild(card);
    lineChart(card.querySelector(".plot"), {
      xLabel: "Parameter step (1 = mild → 6 = severe)", xTicks: [1, 2, 3, 4, 5, 6], height: 240,
      series: Object.entries(groups).map(([name, rows]) => ({
        name: name === "image" ? defs[k] : name, color: colorFor(name), dash: name.includes("homography"),
        points: rows.map((r) => ({ x: r.step, y: r[k], label: `Step ${r.step}: ${r.params}` })),
      })),
    });
  }
  $("#dl-sweep").classList.remove("hidden");
}
