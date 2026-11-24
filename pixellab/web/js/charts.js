// Small dependency-free charts: canvas histograms, SVG line / bar / scatter charts with hover.
import { cssVar, tooltip, esc } from "./util.js";

const NS = "http://www.w3.org/2000/svg";
const el = (tag, attrs = {}, parent) => {
  const e = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (parent) parent.appendChild(e);
  return e;
};

function niceTicks(lo, hi, n = 5) {
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return [0, 1];
  if (lo === hi) { lo -= 1; hi += 1; }
  const span = hi - lo, step0 = span / n, mag = 10 ** Math.floor(Math.log10(step0));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => span / s <= n) || 10 * mag;
  const ticks = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) ticks.push(+v.toFixed(10));
  return ticks;
}
const tickFmt = (v) => {
  const a = Math.abs(v);
  if (a === 0) return "0";
  if (a >= 1000) return (v / 1000).toFixed(a >= 10000 ? 0 : 1) + "k";
  if (a < 0.01) return v.toExponential(0);
  return String(+v.toPrecision(3));
};

/** Re-render a chart whenever its container changes width. */
function responsive(container, render) {
  render();
  if (container._ro) container._ro.disconnect();
  let w = container.clientWidth;
  container._ro = new ResizeObserver(() => { if (Math.abs(container.clientWidth - w) > 4) { w = container.clientWidth; render(); } });
  container._ro.observe(container);
}

function frame(container, { height, xDomain, yDomain, xLabel, yLabel, xTicks, xTickFmt, yTickFmt = tickFmt }) {
  container.innerHTML = "";
  const W = Math.max(container.clientWidth, 280), H = height;
  const m = { l: 52, r: 14, t: 10, b: xLabel ? 40 : 26 };
  const svg = el("svg", { class: "chart", width: W, height: H, viewBox: `0 0 ${W} ${H}` }, container);
  const iw = W - m.l - m.r, ih = H - m.t - m.b;
  const [x0, x1] = xDomain, [y0, y1] = yDomain;
  const sx = (v) => m.l + (x1 === x0 ? iw / 2 : (v - x0) / (x1 - x0) * iw);
  const sy = (v) => m.t + ih - (y1 === y0 ? ih / 2 : (v - y0) / (y1 - y0) * ih);
  const grid = el("g", { class: "grid" }, svg), axis = el("g", { class: "axis" }, svg);
  for (const t of niceTicks(y0, y1)) {
    if (t < y0 - 1e-12 || t > y1 + 1e-12) continue;
    el("line", { x1: m.l, x2: m.l + iw, y1: sy(t), y2: sy(t) }, grid);
    el("text", { x: m.l - 7, y: sy(t) + 4, "text-anchor": "end" }, axis).textContent = yTickFmt(t);
  }
  for (const t of (xTicks || niceTicks(x0, x1, 6))) {
    el("text", { x: sx(t), y: m.t + ih + 16, "text-anchor": "middle" }, axis).textContent = xTickFmt ? xTickFmt(t) : tickFmt(t);
  }
  el("line", { x1: m.l, x2: m.l + iw, y1: m.t + ih, y2: m.t + ih }, axis);
  if (xLabel) el("text", { x: m.l + iw / 2, y: H - 6, "text-anchor": "middle" }, axis).textContent = xLabel;
  if (yLabel) {
    const t = el("text", { x: 12, y: m.t + ih / 2, "text-anchor": "middle", transform: `rotate(-90 12 ${m.t + ih / 2})` }, axis);
    t.textContent = yLabel;
  }
  return { svg, sx, sy, m, iw, ih, W, H };
}

function extent(vals, pad = 0.06, includeZero = false) {
  const f = vals.filter(Number.isFinite);
  if (!f.length) return [0, 1];
  let lo = Math.min(...f), hi = Math.max(...f);
  if (includeZero) { lo = Math.min(lo, 0); hi = Math.max(hi, 0); }
  const span = hi - lo || Math.abs(hi) || 1;
  return [lo - span * pad * (includeZero && lo === 0 ? 0 : 1), hi + span * pad];
}

// ---------------------------------------------------------------------------
export function lineChart(container, { series, xLabel, yLabel, height = 250, xTicks, yFmt = (v) => (+v).toPrecision(4) }) {
  responsive(container, () => {
    const xs = series.flatMap((s) => s.points.map((p) => p.x)), ys = series.flatMap((s) => s.points.map((p) => p.y));
    const f = frame(container, { height, xDomain: extent(xs, 0.04), yDomain: extent(ys), xLabel, yLabel, xTicks });
    for (const s of series) {
      const pts = s.points.filter((p) => Number.isFinite(p.y));
      el("path", { d: pts.map((p, i) => `${i ? "L" : "M"}${f.sx(p.x)},${f.sy(p.y)}`).join(""), fill: "none",
        stroke: s.color, "stroke-width": 2, "stroke-dasharray": s.dash ? "6 4" : "", "stroke-linejoin": "round" }, f.svg);
      for (const p of pts) el("circle", { cx: f.sx(p.x), cy: f.sy(p.y), r: 4, fill: s.color, stroke: cssVar("--surface"), "stroke-width": 2 }, f.svg);
    }
    const cross = el("line", { y1: f.m.t, y2: f.m.t + f.ih, stroke: cssVar("--text-3"), "stroke-dasharray": "3 3", visibility: "hidden" }, f.svg);
    const hit = el("rect", { x: f.m.l, y: f.m.t, width: f.iw, height: f.ih, fill: "transparent" }, f.svg);
    const xsU = [...new Set(xs)].sort((a, b) => a - b);
    hit.addEventListener("mousemove", (e) => {
      const r = f.svg.getBoundingClientRect(), mx = e.clientX - r.left;
      const x = xsU.reduce((b, v) => Math.abs(f.sx(v) - mx) < Math.abs(f.sx(b) - mx) ? v : b, xsU[0]);
      cross.setAttribute("x1", f.sx(x)); cross.setAttribute("x2", f.sx(x)); cross.setAttribute("visibility", "visible");
      const rows = series.map((s) => { const p = s.points.find((q) => q.x === x); return p ? { s, p } : null; }).filter(Boolean);
      const head = rows[0]?.p.label ? `<b>${esc(rows[0].p.label)}</b><br>` : `<b>${x}</b><br>`;
      tooltip.show(head + rows.map(({ s, p }) => `<span class="sw" style="background:${s.color}"></span>${esc(s.name)}: <b>${yFmt(p.y)}</b>`).join("<br>"), e.clientX, e.clientY);
    });
    hit.addEventListener("mouseleave", () => { cross.setAttribute("visibility", "hidden"); tooltip.hide(); });
  });
}

// ---------------------------------------------------------------------------
export function barChart(container, { groups, series, height = 240, yLabel, valueFmt = (v) => (+v).toPrecision(3) }) {
  responsive(container, () => {
    const vals = series.flatMap((s) => s.values);
    const yd = extent(vals, 0.15, true);
    const f = frame(container, { height, xDomain: [0, groups.length], yDomain: yd, yLabel, xTicks: [] });
    const gw = f.iw / groups.length, bw = Math.min(46, (gw * 0.75) / series.length), gap = 3;
    groups.forEach((g, gi) => {
      const cx = f.m.l + gw * (gi + 0.5);
      el("text", { x: cx, y: f.m.t + f.ih + 17, "text-anchor": "middle" }, f.svg).textContent = g;
      series.forEach((s, si) => {
        const v = s.values[gi]; if (!Number.isFinite(v)) return;
        const x = cx - (series.length * (bw + gap) - gap) / 2 + si * (bw + gap);
        const y0 = f.sy(0), y1 = f.sy(v), top = Math.min(y0, y1), h = Math.max(Math.abs(y1 - y0), 1);
        const r = Math.min(4, bw / 2, h);
        const d = v >= 0
          ? `M${x},${y0}V${top + r}Q${x},${top} ${x + r},${top}H${x + bw - r}Q${x + bw},${top} ${x + bw},${top + r}V${y0}Z`
          : `M${x},${y0}V${top + h - r}Q${x},${top + h} ${x + r},${top + h}H${x + bw - r}Q${x + bw},${top + h} ${x + bw},${top + h - r}V${y0}Z`;
        const bar = el("path", { d, fill: s.color }, f.svg);
        el("text", { x: x + bw / 2, y: v >= 0 ? top - 4 : top + h + 12, "text-anchor": "middle", style: "font-size:10px" }, f.svg).textContent = valueFmt(v);
        bar.addEventListener("mousemove", (e) => tooltip.show(`<span class="sw" style="background:${s.color}"></span>${esc(s.name)} · ${esc(g)}<br><b>${(+v).toPrecision(4)}</b>`, e.clientX, e.clientY));
        bar.addEventListener("mouseleave", () => tooltip.hide());
      });
    });
    el("line", { x1: f.m.l, x2: f.m.l + f.iw, y1: f.sy(0), y2: f.sy(0), stroke: cssVar("--text-3") }, f.svg);
    // legend
    const lg = el("g", {}, f.svg); let lx = f.m.l + 4;
    for (const s of series) {
      el("rect", { x: lx, y: 2, width: 10, height: 10, rx: 2, fill: s.color }, lg);
      const t = el("text", { x: lx + 14, y: 11 }, lg); t.textContent = s.name;
      lx += 22 + s.name.length * 6.5;
    }
  });
}

// ---------------------------------------------------------------------------
export function scatter(container, { series, xLabel, yLabel, height = 420 }) {
  responsive(container, () => {
    const all = series.flatMap((s) => s.points);
    const f = frame(container, { height, xDomain: extent(all.map((p) => p.x)), yDomain: extent(all.map((p) => p.y)), xLabel, yLabel });
    const dots = [];
    for (const s of series) for (const p of s.points) {
      if (!Number.isFinite(p.x) || !Number.isFinite(p.y)) continue;
      const c = el("circle", { cx: f.sx(p.x), cy: f.sy(p.y), r: 4.5, fill: s.color, "fill-opacity": 0.8, stroke: cssVar("--surface"), "stroke-width": 1 }, f.svg);
      dots.push({ c, p, s });
    }
    const hit = el("rect", { x: f.m.l, y: f.m.t, width: f.iw, height: f.ih, fill: "transparent" }, f.svg);
    let last = null;
    hit.addEventListener("mousemove", (e) => {
      const r = f.svg.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top;
      let best = null, bd = 400;
      for (const d of dots) { const dd = (d.c.cx.baseVal.value - mx) ** 2 + (d.c.cy.baseVal.value - my) ** 2; if (dd < bd) { bd = dd; best = d; } }
      if (last && last !== best) last.c.setAttribute("r", 4.5);
      if (best) {
        best.c.setAttribute("r", 7); last = best;
        tooltip.show(`<span class="sw" style="background:${best.s.color}"></span><b>${esc(best.p.label || "")}</b><br>${esc(xLabel)}: ${(+best.p.x).toPrecision(4)}<br>${esc(yLabel)}: ${(+best.p.y).toPrecision(4)}`, e.clientX, e.clientY);
      } else tooltip.hide();
    });
    hit.addEventListener("mouseleave", () => { if (last) last.c.setAttribute("r", 4.5); tooltip.hide(); });
  });
}

// ---------------------------------------------------------------------------
/** RGB + luma histogram on a canvas, with hover readout and clipped-bin markers. */
export function histogram(canvas, h) {
  const draw = () => {
    const dpr = devicePixelRatio || 1, W = canvas.clientWidth, H = canvas.clientHeight || 170;
    canvas.width = W * dpr; canvas.height = H * dpr;
    const g = canvas.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H);
    const pad = { l: 6, r: 6, t: 6, b: 18 }, iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
    // robust y-scale: ignore the two end bins so a big clipped spike does not flatten everything
    const inner = (a) => a.slice(1, 255);
    const ymax = Math.max(...inner(h.luma), ...inner(h.r), ...inner(h.g), ...inner(h.b)) * 1.1 || 1;
    const X = (i) => pad.l + (i / 255) * iw, Y = (v) => pad.t + ih - Math.min(v / ymax, 1.04) * ih;
    g.strokeStyle = cssVar("--grid"); g.lineWidth = 1;
    for (const i of [64, 128, 192]) { g.beginPath(); g.moveTo(X(i), pad.t); g.lineTo(X(i), pad.t + ih); g.stroke(); }
    // luma fill
    g.beginPath(); g.moveTo(X(0), Y(0));
    h.luma.forEach((v, i) => g.lineTo(X(i), Y(v))); g.lineTo(X(255), Y(0)); g.closePath();
    g.fillStyle = "rgba(140,140,140,0.22)"; g.fill();
    for (const [k, c] of [["r", "#e5484d"], ["g", "#1baf7a"], ["b", "#3987e5"]]) {
      g.beginPath(); h[k].forEach((v, i) => (i ? g.lineTo(X(i), Y(v)) : g.moveTo(X(i), Y(v))));
      g.strokeStyle = c; g.lineWidth = 1.4; g.globalAlpha = 0.9; g.stroke(); g.globalAlpha = 1;
    }
    // clipped markers
    g.fillStyle = cssVar("--bad");
    if (h.clip_lo > 0.001) g.fillRect(X(0), pad.t, 3, ih);
    if (h.clip_hi > 0.001) g.fillRect(X(255) - 3, pad.t, 3, ih);
    g.fillStyle = cssVar("--text-3"); g.font = "10px system-ui"; g.textAlign = "center";
    for (const i of [0, 64, 128, 192, 255]) g.fillText(i, Math.min(Math.max(X(i), 8), W - 10), H - 4);
    canvas._map = { X, pad, iw };
  };
  canvas._hist = h; draw();
  if (!canvas._bound) {
    canvas._bound = true;
    new ResizeObserver(() => canvas._hist && histogram(canvas, canvas._hist)).observe(canvas);
    canvas.addEventListener("mousemove", (e) => {
      const m = canvas._map, hh = canvas._hist; if (!m) return;
      const r = canvas.getBoundingClientRect();
      const i = Math.round(Math.min(Math.max((e.clientX - r.left - m.pad.l) / m.iw, 0), 1) * 255);
      tooltip.show(`<b>Level ${i}</b><br><span class="sw" style="background:#e5484d"></span>R ${(hh.r[i] * 100).toFixed(2)}%
        <br><span class="sw" style="background:#1baf7a"></span>G ${(hh.g[i] * 100).toFixed(2)}%
        <br><span class="sw" style="background:#3987e5"></span>B ${(hh.b[i] * 100).toFixed(2)}%
        <br><span class="sw" style="background:#999"></span>Luma ${(hh.luma[i] * 100).toFixed(2)}%`, e.clientX, e.clientY);
    });
    canvas.addEventListener("mouseleave", () => tooltip.hide());
  }
}
