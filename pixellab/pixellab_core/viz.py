"""Turn metric maps into colour images for display (web dashboard and figures)."""
from __future__ import annotations

import base64

import cv2
import numpy as np

# fixed display ranges so colours mean the same thing from one edit to the next
VMAX = {"ssim_loss": 0.5, "overshoot_edges": 1.5, "halo": 0.15, "grad_decay": 1.0, "abs_error": 0.15}


def colorize(m: np.ndarray, key: str) -> np.ndarray:
    """Map -> RGB (inferno) or, for clipping, RGBA with transparent unclipped pixels."""
    if key == "clipping":
        h, w = m.shape[:2]
        rgba = np.zeros((h, w, 4), np.uint8)
        rgba[m > 0] = (255, 59, 48, 255)    # new highlight clipping
        rgba[m < 0] = (40, 120, 255, 255)   # new shadow clipping
        return rgba
    vmax = VMAX.get(key, max(float(m.max()), 1e-6))
    u8 = (np.clip(m / vmax, 0, 1) * 255).astype(np.uint8)
    return cv2.cvtColor(cv2.applyColorMap(u8, cv2.COLORMAP_INFERNO), cv2.COLOR_BGR2RGB)


def encode(img: np.ndarray, fmt: str = "jpg", quality: int = 90) -> bytes:
    if img.ndim == 3 and img.shape[2] == 4:
        bgr = cv2.cvtColor(img, cv2.COLOR_RGBA2BGRA)
        fmt = "png"
    elif img.ndim == 3:
        bgr = cv2.cvtColor(img, cv2.COLOR_RGB2BGR)
    else:
        bgr = img
    params = [cv2.IMWRITE_JPEG_QUALITY, quality] if fmt == "jpg" else [cv2.IMWRITE_PNG_COMPRESSION, 1]
    ok, buf = cv2.imencode("." + fmt, bgr, params)
    if not ok:
        raise ValueError("encode failed")
    return buf.tobytes()


def data_url(img: np.ndarray, fmt: str = "jpg", quality: int = 90) -> str:
    raw = encode(img, fmt, quality)
    mime = "image/png" if (fmt == "png" or (img.ndim == 3 and img.shape[2] == 4)) else "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(raw).decode()}"


def histograms(img: np.ndarray) -> dict:
    """Normalised 256-bin histograms for R, G, B and luma, plus clipped shares."""
    out = {}
    for i, name in enumerate("rgb"):
        h = cv2.calcHist([img], [i], None, [256], [0, 256]).ravel()
        out[name] = (h / h.sum()).round(6).tolist()
    luma = cv2.calcHist([cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)], [0], None, [256], [0, 256]).ravel()
    out["luma"] = (luma / luma.sum()).round(6).tolist()
    hi = cv2.inRange(img, (0, 0, 0), (254, 254, 254)) == 0
    lo = cv2.inRange(img, (1, 1, 1), (255, 255, 255)) == 0
    out["clip_hi"] = float(hi.mean())
    out["clip_lo"] = float(lo.mean())
    return out
