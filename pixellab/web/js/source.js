// Shared image source: dataset / sample picker, uploads, working size, fast mode.
import { $, api, toast, esc } from "./util.js";

const listeners = [];
export const source = {
  id: null, maxSide: 1024, fast: false, labels: {},
  label() { return this.labels[this.id] || this.id; },
  onChange(fn) { listeners.push(fn); },
};
const emit = () => listeners.forEach((fn) => fn());

function store(key, val) { try { localStorage.setItem(key, val); } catch (e) {} }
function recall(key) { try { return localStorage.getItem(key); } catch (e) { return null; } }

export async function initSource() {
  const sel = $("#image-select");
  const { images } = await api("/api/images");
  const groups = {};
  for (const im of images) { (groups[im.group] ||= []).push(im); source.labels[im.id] = im.label; }
  sel.innerHTML = Object.entries(groups).map(([g, ims]) =>
    `<optgroup label="${esc(g)}">${ims.map((i) => `<option value="${esc(i.id)}">${esc(i.label)}</option>`).join("")}</optgroup>`).join("");
  const saved = recall("pl-image");
  if (saved && images.some((i) => i.id === saved)) sel.value = saved;
  source.id = sel.value;
  const ms = recall("pl-maxside"); if (ms) $("#max-side").value = ms;
  source.maxSide = Number($("#max-side").value);

  sel.addEventListener("change", () => { source.id = sel.value; store("pl-image", sel.value); emit(); });
  $("#max-side").addEventListener("change", (e) => { source.maxSide = Number(e.target.value); store("pl-maxside", e.target.value); emit(); });
  $("#fast-mode").addEventListener("change", (e) => { source.fast = e.target.checked; emit(); });
  $("#upload").addEventListener("change", async (e) => {
    const f = e.target.files[0]; if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    try {
      toast(`Uploading ${f.name}…`);
      const r = await api("/api/upload", fd);
      source.labels[r.id] = r.label;
      let og = sel.querySelector('optgroup[label="Your uploads"]');
      if (!og) { og = document.createElement("optgroup"); og.label = "Your uploads"; sel.prepend(og); }
      const o = document.createElement("option"); o.value = r.id; o.textContent = r.label; og.prepend(o);
      sel.value = r.id; source.id = r.id;
      toast(`Loaded ${r.label} (${r.width}×${r.height})`);
      emit();
    } catch (err) { toast(err.message, true); }
    e.target.value = "";
  });
}

export function setImageInfo(w, h) {
  $("#image-info").textContent = w ? `${w} × ${h} px working copy` : "";
}
