// Shared helpers: API calls, sliders, formatting, toasts, tooltips, downloads.

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];

export async function api(path, body, { method } = {}) {
  const opts = body === undefined ? { method: method || "GET" }
    : body instanceof FormData ? { method: "POST", body }
    : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  const res = await fetch(path, opts);
  if (!res.ok) {
    let msg = `${res.status} ${res.statusText}`;
    try { const j = await res.json(); msg = typeof j.detail === "string" ? j.detail : JSON.stringify(j.detail); } catch (e) {}
    throw new Error(msg);
  }
  return res.json();
}

/** Runs an async job with the newest arguments only; never more than one request in flight. */
export class LatestRunner {
  constructor(job, { onBusy } = {}) { this.job = job; this.onBusy = onBusy || (() => {}); this.running = false; this.next = null; }
  request(args) {
    this.next = args;
    if (!this.running) this._loop();
  }
  async _loop() {
    this.running = true; this.onBusy(true);
    while (this.next !== null) {
      const args = this.next; this.next = null;
      try { await this.job(args); } catch (e) { toast(e.message, true); console.error(e); }
    }
    this.running = false; this.onBusy(false);
  }
}

// ---------- number formatting ----------
export const fmt = {
  n: (v, d = 3) => (v === null || v === undefined || Number.isNaN(v)) ? "—" : Number(v).toFixed(d),
  pct: (v, d = 1) => (v === null || v === undefined) ? "—" : (v * 100).toFixed(d) + "%",
  ms: (v) => (v === null || v === undefined) ? "—" : (v < 10 ? v.toFixed(1) : Math.round(v)) + " ms",
  signed: (v, d = 3) => (v === null || v === undefined) ? "—" : (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(d),
};
export function niceValue(v, step) {
  const d = String(step).includes(".") ? String(step).split(".")[1].length : 0;
  return Number(v).toFixed(d);
}

// ---------- sliders ----------
/** Turns every <div class="slider" data-key=...> inside root into a labelled range control. */
export function buildSliders(root, onChange) {
  const state = {}, defaults = {}, inputs = {};
  for (const el of $$(".slider", root)) {
    const { key, min, max, step, value, label, fmt: f } = el.dataset;
    defaults[key] = state[key] = Number(value);
    el.innerHTML = `<div class="row"><span class="lbl">${label}</span>
      <span class="val" contenteditable="true" spellcheck="false" title="Click to type a value · double-click the slider to reset"></span></div>
      <input type="range" min="${min}" max="${max}" step="${step}" value="${value}" aria-label="${label}">`;
    const input = $("input", el), val = $(".val", el);
    inputs[key] = { el, input, val, step, f };
    const show = () => {
      const v = Number(input.value);
      val.textContent = f === "pct" ? (v * 100).toFixed(1) + "%" : niceValue(v, step);
      input.style.setProperty("--p", ((v - min) / (max - min) * 100) + "%");
      el.classList.toggle("changed", Math.abs(v - defaults[key]) > 1e-9);
    };
    const commit = () => { state[key] = Number(input.value); show(); onChange(key, state[key]); };
    input.addEventListener("input", commit);
    input.addEventListener("dblclick", () => { input.value = defaults[key]; commit(); });
    val.addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); val.blur(); } });
    val.addEventListener("blur", () => {
      let v = parseFloat(val.textContent.replace("%", ""));
      if (f === "pct") v /= 100;
      if (!Number.isNaN(v)) { input.value = Math.min(Math.max(v, Number(min)), Number(max)); commit(); } else show();
    });
    show();
  }
  return {
    state,
    set(values, silent = false) {
      for (const [k, v] of Object.entries(values)) {
        if (!inputs[k]) continue;
        inputs[k].input.value = v; state[k] = Number(inputs[k].input.value);
        inputs[k].input.dispatchEvent(new Event(silent ? "change" : "input"));
      }
      // refresh labels without firing callbacks when silent
      for (const k of Object.keys(values)) if (inputs[k]) {
        const { el, input, val, step, f } = inputs[k];
        val.textContent = f === "pct" ? (Number(input.value) * 100).toFixed(1) + "%" : niceValue(input.value, step);
        input.style.setProperty("--p", ((input.value - input.min) / (input.max - input.min) * 100) + "%");
        el.classList.toggle("changed", Math.abs(Number(input.value) - defaults[k]) > 1e-9);
      }
    },
    reset() { this.set(defaults, true); Object.assign(state, defaults); },
    defaults,
  };
}

// ---------- toast / tooltip ----------
let toastTimer;
export function toast(msg, err = false) {
  const t = $("#toast");
  t.textContent = msg; t.classList.toggle("err", err); t.classList.remove("hidden");
  clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.add("hidden"), err ? 5000 : 2200);
}
export const tooltip = {
  show(html, x, y) {
    const t = $("#tooltip"); t.innerHTML = html; t.classList.remove("hidden");
    const r = t.getBoundingClientRect();
    let left = x + 14, top = y + 14;
    if (left + r.width > innerWidth - 8) left = x - r.width - 14;
    if (top + r.height > innerHeight - 8) top = y - r.height - 14;
    t.style.left = left + "px"; t.style.top = top + "px";
  },
  hide() { $("#tooltip").classList.add("hidden"); },
};

// ---------- downloads ----------
export function downloadURL(url, name) {
  const a = document.createElement("a"); a.href = url; a.download = name; document.body.appendChild(a); a.click(); a.remove();
}
export function downloadText(text, name, type = "application/json") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  downloadURL(url, name); setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export function loadImage(src) {
  return new Promise((res, rej) => { const i = new Image(); i.onload = () => res(i); i.onerror = rej; i.src = src; });
}
export function cssVar(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }
export function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
