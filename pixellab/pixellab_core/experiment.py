"""Experiment design shared by the batch runner, the labelling page and the app.

6 parameter steps x 4 operations x 34 images (24 Kodak + 10 edge cases) = 816 trials.
"""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from . import ops

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RESULTS = ROOT / "results"
IMG_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}

OPERATIONS = ["brightness_contrast", "unsharp_mask", "gaussian_blur", "geometric_warp"]

# Six severity steps per operation (step 1 = mild ... step 6 = severe)
STEPS = {
    "brightness_contrast": [dict(alpha=a, beta=b) for a, b in
                            [(1.1, 5), (1.25, 10), (1.4, 20), (1.6, 30), (1.8, 40), (2.0, 50)]],
    "unsharp_mask": [dict(sigma=s, k=k) for s, k in
                     [(1, 0.5), (1, 1.0), (2, 1.0), (2, 2.0), (3, 2.0), (3, 3.0)]],
    "gaussian_blur": [dict(sigma=s) for s in [1, 2, 3, 5, 7, 9]],
    # each geometric step is run as an affine AND a projective warp, with all 3 interpolations
    "geometric_warp": [dict(angle=a, scale=sc, tilt=t) for a, sc, t in
                       [(5, 0.95, 0.05), (10, 0.9, 0.08), (15, 0.85, 0.12),
                        (30, 0.8, 0.16), (45, 0.75, 0.2), (60, 0.7, 0.25)]],
}

EDGE_CATEGORIES = ("snow", "specular", "dark", "highkey", "lowkey")


def describe(op: str, p: dict) -> str:
    if op == "brightness_contrast":
        return f"alpha={p['alpha']}, beta={p['beta']}"
    if op == "unsharp_mask":
        return f"sigma={p['sigma']}, k={p['k']}"
    if op == "gaussian_blur":
        return f"sigma={p['sigma']}"
    return f"angle={p['angle']}, scale={p['scale']}, tilt={p['tilt']}"


def geometric_matrices(shape, p: dict) -> dict:
    return {
        "affine": ops.affine_matrix(shape, p["angle"], p["scale"]),
        "homography": ops.homography_matrix(shape, p["angle"], p["scale"], p["tilt"], p["tilt"] / 2),
    }


def apply(img: np.ndarray, op: str, p: dict, interp: str = "bilinear",
          kind: str = "homography") -> np.ndarray:
    """Apply one experimental operation. For geometric warps returns the round trip
    T^-1(T(I)) so the output is pixel-aligned with the input."""
    if op == "brightness_contrast":
        return ops.brightness_contrast(img, p["alpha"], p["beta"])
    if op == "unsharp_mask":
        return ops.unsharp_mask(img, p["sigma"], p["k"])
    if op == "gaussian_blur":
        return ops.gaussian_blur(img, p["sigma"])
    if op == "geometric_warp":
        M = geometric_matrices(img.shape, p)[kind]
        return ops.roundtrip(img, M, interp)[1]
    raise ValueError(op)


def read_rgb(path) -> np.ndarray:
    data = np.fromfile(str(path), dtype=np.uint8)
    bgr = cv2.imdecode(data, cv2.IMREAD_COLOR)
    if bgr is None:
        raise IOError(f"cannot read {path}")
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


def fit(img: np.ndarray, max_side: int) -> np.ndarray:
    h, w = img.shape[:2]
    s = max_side / max(h, w)
    if s >= 1:
        return img
    return cv2.resize(img, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)


def edge_category(name: str) -> str:
    n = name.lower()
    for c in EDGE_CATEGORIES:
        if n.startswith(c):
            return c
    return "other"


def list_images(kodak_dir=None, edge_dir=None, edge_max_side: int = 768):
    """Returns list of dicts {id, set, category, path} for the dataset."""
    kodak_dir = Path(kodak_dir or DATA / "kodak")
    edge_dir = Path(edge_dir or DATA / "edge_cases")
    items = []
    for p in sorted(kodak_dir.glob("*")):
        if p.suffix.lower() in IMG_EXT:
            items.append(dict(id=p.stem, set="kodak", category="kodak", path=p))
    for p in sorted(edge_dir.glob("*")):
        if p.suffix.lower() in IMG_EXT:
            items.append(dict(id=p.stem, set="edge", category=edge_category(p.stem), path=p))
    return items


def load_image(item: dict, edge_max_side: int = 768) -> np.ndarray:
    img = read_rgb(item["path"])
    # phone photos are large: bring edge cases to Kodak scale so trials are comparable
    return fit(img, edge_max_side) if item["set"] == "edge" else img
