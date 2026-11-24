// Drag-to-compare before/after viewer (mouse, touch and arrow keys).

export function fitBox(box, w, h, maxVh = 70) {
  box.style.aspectRatio = `${w} / ${h}`;
  box.style.width = `min(100%, calc(${maxVh}vh * ${w / h}))`;
}

export function createCompare(container, { left = "Original", right = "Edited" } = {}) {
  container.innerHTML = `
    <div class="compare" tabindex="0" role="slider" aria-label="Before / after position" aria-valuemin="0" aria-valuemax="100" aria-valuenow="50">
      <img class="after" alt="${right}">
      <div class="clip"><img class="before" alt="${left}"></div>
      <div class="handle"></div>
      <span class="tag l">${left}</span><span class="tag r">${right}</span>
    </div>`;
  const box = container.querySelector(".compare");
  const before = box.querySelector(".before"), after = box.querySelector(".after");
  const clip = box.querySelector(".clip"), handle = box.querySelector(".handle");
  let pos = 50;
  const setPos = (p) => {
    pos = Math.min(Math.max(p, 0), 100);
    clip.style.clipPath = `inset(0 ${100 - pos}% 0 0)`;
    handle.style.left = pos + "%";
    box.setAttribute("aria-valuenow", Math.round(pos));
  };
  const fromEvent = (e) => { const r = box.getBoundingClientRect(); setPos((e.clientX - r.left) / r.width * 100); };
  let drag = false;
  box.addEventListener("pointerdown", (e) => { drag = true; box.setPointerCapture(e.pointerId); fromEvent(e); });
  box.addEventListener("pointermove", (e) => drag && fromEvent(e));
  box.addEventListener("pointerup", () => (drag = false));
  box.addEventListener("keydown", (e) => {
    if (e.key === "ArrowLeft") { setPos(pos - 5); e.preventDefault(); }
    if (e.key === "ArrowRight") { setPos(pos + 5); e.preventDefault(); }
  });
  setPos(50);
  return {
    box,
    set(beforeSrc, afterSrc, w, h) {
      if (beforeSrc && before.src !== beforeSrc) before.src = beforeSrc;
      if (afterSrc) after.src = afterSrc;
      if (w && h) fitBox(box, w, h);
    },
  };
}
