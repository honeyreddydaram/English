"""PixelLab web server: exposes the tested pixellab_core code to the HTML/JS dashboard.

    python server.py                # http://127.0.0.1:8000  (opens your browser)
    python server.py --port 9000 --no-browser
"""
from __future__ import annotations

import argparse
import math
import random
import threading
import time
import uuid
import webbrowser
from collections import OrderedDict
from datetime import datetime
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from pixellab_core import experiment as E
from pixellab_core import metrics as M
from pixellab_core import ops
from pixellab_core import viz

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
LABELS = E.RESULTS / "labels.csv"
SAMPLES = ["astronaut", "coffee", "chelsea", "rocket"]

app = FastAPI(title="PixelLab", version="1.0")
_uploads: "OrderedDict[str, np.ndarray]" = OrderedDict()
_lock = threading.Lock()


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
def clean(x):
    """Make numpy / NaN / inf values JSON-safe."""
    if isinstance(x, dict):
        return {k: clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    if isinstance(x, (np.floating, float)):
        x = float(x)
        return x if math.isfinite(x) else None
    if isinstance(x, np.integer):
        return int(x)
    if isinstance(x, np.ndarray):
        return clean(x.tolist())
    return x


@lru_cache(maxsize=1)
def dataset_items() -> tuple:
    return tuple(E.list_images())


def image_list() -> list[dict]:
    items = [dict(id=f"{i['set']}:{i['id']}", label=i["id"], group="Kodak" if i["set"] == "kodak"
                  else f"Edge case ({i['category']})") for i in dataset_items()]
    items += [dict(id=f"sample:{n}", label=n, group="Built-in samples") for n in SAMPLES]
    return items


@lru_cache(maxsize=48)
def _load_full(image_id: str) -> np.ndarray:
    kind, name = image_id.split(":", 1)
    if kind == "sample":
        from skimage import data
        img = getattr(data, name)()
        return img if img.ndim == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)
    for it in dataset_items():
        if it["set"] == kind and it["id"] == name:
            return E.load_image(it)
    raise KeyError(image_id)


def get_image(image_id: str, max_side: int) -> np.ndarray:
    if image_id.startswith("upload:"):
        with _lock:
            img = _uploads.get(image_id)
        if img is None:
            raise HTTPException(404, "Upload expired - please upload the image again.")
    else:
        try:
            img = _load_full(image_id)
        except (KeyError, AttributeError, ValueError):
            raise HTTPException(404, f"Unknown image {image_id}")
    return E.fit(img, max_side)


# ---------------------------------------------------------------------------
# request models
# ---------------------------------------------------------------------------
class EditReq(BaseModel):
    image_id: str
    max_side: int = Field(1024, ge=128, le=4096)
    alpha: float = Field(1.0, ge=0.1, le=5)
    beta: float = Field(0.0, ge=-255, le=255)
    us_sigma: float = Field(0.0, ge=0, le=20)
    us_k: float = Field(1.0, ge=0, le=10)
    blur_sigma: float = Field(0.0, ge=0, le=20)
    fast: bool = False
    with_original: bool = True      # the page caches the original after the first request


class GeoReq(BaseModel):
    image_id: str
    max_side: int = Field(1024, ge=128, le=4096)
    model: str = "affine"           # affine | homography
    angle: float = 15.0
    scale: float = Field(0.85, gt=0.05, le=4)
    tx: float = 0.0
    ty: float = 0.0
    shear: float = 0.0
    tilt_x: float = 0.12
    tilt_y: float = 0.06


class SweepReq(BaseModel):
    image_id: str
    max_side: int = Field(768, ge=128, le=2048)
    op: str


class LabelReq(BaseModel):
    trial_id: str
    label: str                      # acceptable | degraded


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------
@app.get("/api/images")
def api_images():
    return {"images": image_list(), "dataset_size": len(dataset_items())}


@app.post("/api/upload")
async def api_upload(file: UploadFile = File(...)):
    raw = await file.read()
    bgr = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if bgr is None:
        raise HTTPException(400, "Could not read that file as an image (use JPG, PNG, BMP, TIFF or WebP).")
    img = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
    iid = f"upload:{uuid.uuid4().hex[:12]}"
    with _lock:
        _uploads[iid] = img
        while len(_uploads) > 8:
            _uploads.popitem(last=False)
    return {"id": iid, "label": file.filename, "width": img.shape[1], "height": img.shape[0]}


@app.post("/api/edit")
def api_edit(r: EditReq):
    img = get_image(r.image_id, r.max_side)
    t0 = time.perf_counter()
    out = ops.brightness_contrast(img, r.alpha, r.beta)
    out = ops.unsharp_mask(out, r.us_sigma, r.us_k)
    out = ops.gaussian_blur(out, r.blur_sigma)
    edit_ms = (time.perf_counter() - t0) * 1000
    res = M.analyze_scaled(img, out, 0.5) if r.fast else M.analyze(img, out)
    maps = res.pop("maps")
    t1 = time.perf_counter()
    payload = {
        "width": img.shape[1], "height": img.shape[0],
        "original": viz.data_url(img) if r.with_original else None,
        "edited": viz.data_url(out, quality=92),
        "heatmaps": {k: viz.data_url(viz.colorize(maps[k], k), quality=85)
                     for k in ["ssim_loss", "overshoot_edges", "halo", "clipping", "grad_decay"]},
        "hist": {"original": viz.histograms(img), "edited": viz.histograms(out)},
        "metrics": res, "edit_ms": edit_ms,
        "params": r.model_dump(),
    }
    payload["encode_ms"] = (time.perf_counter() - t1) * 1000
    return clean(payload)


@app.post("/api/geometry")
def api_geometry(r: GeoReq):
    img = get_image(r.image_id, r.max_side)
    if r.model == "homography":
        Mx = ops.homography_matrix(img.shape, r.angle, r.scale, r.tilt_x, r.tilt_y)
    else:
        Mx = ops.affine_matrix(img.shape, r.angle, r.scale, r.tx, r.ty, r.shear)
    try:
        Minv = ops.invert(Mx)
    except np.linalg.LinAlgError:
        raise HTTPException(400, "This transformation is not invertible.")
    mask = ops.valid_roundtrip_mask(img.shape, Mx)
    interps = {}
    for name in ops.INTERPOLATIONS:
        t0 = time.perf_counter()
        fwd = ops.warp(img, Mx, name)
        warp_ms = (time.perf_counter() - t0) * 1000
        back = ops.warp(fwd, Minv, name)
        res = M.analyze_roundtrip(img, back, mask)
        maps = res.pop("maps")
        interps[name] = {
            "metrics": {**res, "warp_ms": warp_ms},
            "warped": viz.data_url(fwd),
            "roundtrip": viz.data_url(back, "png"),          # lossless so the zoom shows real pixels
            "error": viz.data_url(viz.colorize(maps["abs_error"], "abs_error"), quality=85),
        }
    # suggest a detailed region (max local gradient energy) as the default zoom crop
    G = M.grad_mag(M.gray(img))
    k = max(9, min(img.shape[:2]) // 12) | 1
    E_ = cv2.boxFilter(G * G, cv2.CV_32F, (k, k))
    E_[~mask] = 0
    fy, fx = np.unravel_index(int(np.argmax(E_)), E_.shape)
    H3 = ops.as_3x3(Mx)
    return clean({
        "focus": [fx / img.shape[1], fy / img.shape[0]],
        "width": img.shape[1], "height": img.shape[0],
        "original": viz.data_url(img, "png"),
        "matrix": Mx.tolist(), "model": r.model,
        "det": float(np.linalg.det(H3[:2, :2]) if r.model == "affine" else np.linalg.det(H3)),
        "valid_area": float(mask.mean()),
        "interps": interps,
    })


@app.post("/api/sweep")
def api_sweep(r: SweepReq):
    if r.op not in E.OPERATIONS:
        raise HTTPException(400, f"op must be one of {E.OPERATIONS}")
    img = get_image(r.image_id, r.max_side)
    rows, thumbs = [], []
    for step, p in enumerate(E.STEPS[r.op], start=1):
        desc = E.describe(r.op, p)
        if r.op == "geometric_warp":
            for kind, Mx in E.geometric_matrices(img.shape, p).items():
                mask = ops.valid_roundtrip_mask(img.shape, Mx)
                for interp in ops.INTERPOLATIONS:
                    back = ops.roundtrip(img, Mx, interp)[1]
                    res = M.analyze_roundtrip(img, back, mask)
                    res.pop("maps")
                    rows.append(dict(step=step, params=desc, series=f"{interp} · {kind}", **res))
                    if kind == "homography" and interp == "bilinear":
                        thumbs.append(dict(params=desc, src=viz.data_url(E.fit(back, 360), quality=80)))
        else:
            proc = E.apply(img, r.op, p)
            res = M.analyze(img, proc, with_maps=False)
            rows.append(dict(step=step, params=desc, series="image", **res))
            thumbs.append(dict(params=desc, src=viz.data_url(E.fit(proc, 360), quality=80)))
    return clean({"op": r.op, "rows": rows, "thumbs": thumbs})


@app.get("/api/results")
def api_results():
    R = E.RESULTS
    if not (R / "trials.csv").exists():
        return {"available": False}
    t = pd.read_csv(R / "trials.csv")
    tables = {}
    for name in ["sensitivity", "interpolation", "correlations", "roc_auc", "latency", "failure_modes"]:
        p = R / "tables" / f"{name}.csv"
        if p.exists():
            tables[name] = pd.read_csv(p).to_dict(orient="records")
    figs = sorted((R / "figures").glob("*.png")) if (R / "figures").exists() else []
    labels = pd.read_csv(LABELS) if LABELS.exists() else pd.DataFrame()
    num = [c for c in t.columns if pd.api.types.is_numeric_dtype(t[c]) and c not in ("width", "height")]
    return clean({
        "available": True,
        "n_trials": len(t), "n_images": int(t.image.nunique()),
        "n_edge": int((t.drop_duplicates("image").set == "edge").sum()),
        "n_geometric": int(len(pd.read_csv(R / "geometric.csv"))) if (R / "geometric.csv").exists() else 0,
        "n_labels": len(labels),
        "figures": [dict(name=f.stem, url=f"/results/figures/{f.name}?v={int(f.stat().st_mtime)}") for f in figs],
        "tables": tables,
        "numeric_columns": num,
        "trials": t[["trial_id", "image", "set", "category", "op", "step", "params"] + num].to_dict(orient="records"),
    })


# ----- labelling --------------------------------------------------------------
def _labels() -> pd.DataFrame:
    if LABELS.exists():
        return pd.read_csv(LABELS)
    return pd.DataFrame(columns=["trial_id", "label", "timestamp"])


@lru_cache(maxsize=1)
def _label_queue() -> tuple:
    rng = random.Random(7)
    ids = [f"{i['id']}|{op}|{s}" for i in dataset_items() for op in E.OPERATIONS for s in range(1, 7)]
    rng.shuffle(ids)
    by_op = {op: [x for x in ids if x.split("|")[1] == op] for op in E.OPERATIONS}
    return tuple(x for grp in zip(*by_op.values()) for x in grp)   # interleave the 4 operations


def _label_stats(lab: pd.DataFrame) -> dict:
    if lab.empty:
        return {"total": 0, "by_op": {}}
    ops_ = lab.trial_id.str.split("|").str[1]
    tab = pd.crosstab(ops_, lab.label)
    return {"total": len(lab), "by_op": {op: tab.loc[op].to_dict() for op in tab.index}}


@app.get("/api/label/next")
def api_label_next(skip: str = ""):
    if not dataset_items():
        return {"available": False}
    lab = _labels()
    done = set(lab.trial_id) | set(filter(None, skip.split(",")))
    queue = [q for q in _label_queue() if q not in done]
    base = {"available": True, "stats": _label_stats(lab), "total_trials": len(_label_queue())}
    if not queue:
        return clean({**base, "trial": None})
    tid = queue[0]
    im_id, op, step = tid.split("|")
    item = next(i for i in dataset_items() if i["id"] == im_id)
    img = E.load_image(item)
    p = E.STEPS[op][int(step) - 1]
    proc = E.apply(img, op, p)
    return clean({**base, "trial": {
        "id": tid, "image": im_id, "op": op, "step": int(step), "params": E.describe(op, p),
        "original": viz.data_url(img, quality=92), "edited": viz.data_url(proc, quality=92)}})


@app.post("/api/label")
def api_label(r: LabelReq):
    if r.label not in ("acceptable", "degraded"):
        raise HTTPException(400, "label must be 'acceptable' or 'degraded'")
    lab = _labels()
    lab = lab[lab.trial_id != r.trial_id]
    new = pd.DataFrame([dict(trial_id=r.trial_id, label=r.label, timestamp=datetime.now().isoformat())])
    E.RESULTS.mkdir(parents=True, exist_ok=True)
    lab = pd.concat([lab, new], ignore_index=True)
    lab.to_csv(LABELS, index=False)
    return clean({"ok": True, "stats": _label_stats(lab)})


@app.post("/api/label/undo")
def api_label_undo():
    lab = _labels()
    if not lab.empty:
        lab = lab.iloc[:-1]
        lab.to_csv(LABELS, index=False)
    return clean({"ok": True, "stats": _label_stats(lab)})


@app.get("/api/experiment")
def api_experiment():
    return {"operations": E.OPERATIONS,
            "steps": {op: [E.describe(op, p) for p in E.STEPS[op]] for op in E.OPERATIONS}}


# ---------------------------------------------------------------------------
# static files
# ---------------------------------------------------------------------------
E.RESULTS.mkdir(parents=True, exist_ok=True)
app.mount("/results", StaticFiles(directory=str(E.RESULTS)), name="results")
app.mount("/static", StaticFiles(directory=str(WEB)), name="static")


@app.get("/")
def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)


def main():
    import uvicorn
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--no-browser", action="store_true")
    a = ap.parse_args()
    url = f"http://{'localhost' if a.host in ('0.0.0.0', '127.0.0.1') else a.host}:{a.port}"
    print(f"\n  PixelLab is running at {url}   (Ctrl+C to stop)\n")
    if not a.no_browser:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
