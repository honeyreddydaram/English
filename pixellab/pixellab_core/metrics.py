"""Degradation measures used by PixelLab.

Every map-producing function returns a float32 array the size of the image so
degradation can be *localized* (shown as a heatmap), plus a scalar summary.

Measures
--------
tenengrad            mean(Gx^2 + Gy^2) of the Sobel gradient       (Krotkov 1988)
laplacian_var        variance of the Laplacian                      (focus baseline)
ssim                 structural similarity + SSIM index map         (Wang et al. 2004)
gradient overshoot   local |grad I_sharp| / |grad I_orig|  on edges (haloing / ringing)
halo map             intensity overshoot beyond the original local min/max
clipping             share of pixels newly clipped to 0 or 255      (dynamic-range loss)
gradient decay       1 - local gradient energy ratio               (detail loss from blur)
"""
from __future__ import annotations

import time

import cv2
import numpy as np

EPS = 1e-6


def gray(img: np.ndarray) -> np.ndarray:
    """uint8 RGB/gray -> float32 luminance in [0, 1]."""
    if img.ndim == 3:
        img = cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)
    return img.astype(np.float32) * (1.0 / 255.0)


def sobel(g: np.ndarray):
    gx = cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)
    return gx, gy


def grad_mag(g: np.ndarray) -> np.ndarray:
    gx, gy = sobel(g)
    return cv2.magnitude(gx, gy)


def _box(x: np.ndarray, win: int) -> np.ndarray:
    return cv2.boxFilter(x, cv2.CV_32F, (win, win), borderType=cv2.BORDER_REFLECT)


# --------------------------------------------------------------------------
# Global focus / sharpness baselines
# --------------------------------------------------------------------------
def tenengrad(g: np.ndarray, mask: np.ndarray | None = None) -> float:
    gx, gy = sobel(g)
    e = gx * gx + gy * gy
    return float(e[mask].mean() if mask is not None else e.mean())


def laplacian_var(g: np.ndarray, mask: np.ndarray | None = None) -> float:
    lap = cv2.Laplacian(g, cv2.CV_32F, ksize=3)
    return float(lap[mask].var() if mask is not None else lap.var())


# --------------------------------------------------------------------------
# SSIM (Gaussian-window formulation of Wang et al. 2004, implemented with
# OpenCV filters so a full-resolution index map runs in a few milliseconds)
# --------------------------------------------------------------------------
_GK = cv2.getGaussianKernel(11, 1.5).astype(np.float32)


def _gauss_ssim(x: np.ndarray) -> np.ndarray:
    return cv2.sepFilter2D(x, -1, _GK, _GK, borderType=cv2.BORDER_REFLECT)


def ssim(a: np.ndarray, b: np.ndarray, mask: np.ndarray | None = None):
    """a, b: float32 gray in [0,1].  Returns (mean SSIM, SSIM map)."""
    C1, C2 = (0.01) ** 2, (0.03) ** 2
    bl = _gauss_ssim
    mu_a, mu_b = bl(a), bl(b)
    mab = cv2.multiply(mu_a, mu_b)
    ma2 = cv2.multiply(mu_a, mu_a)
    mb2 = cv2.multiply(mu_b, mu_b)
    cov = cv2.subtract(bl(cv2.multiply(a, b)), mab)
    va = cv2.subtract(bl(cv2.multiply(a, a)), ma2)
    vb = cv2.subtract(bl(cv2.multiply(b, b)), mb2)
    num = cv2.multiply(cv2.add(cv2.multiply(mab, 2.0), C1), cv2.add(cv2.multiply(cov, 2.0), C2))
    den = cv2.multiply(cv2.add(cv2.add(ma2, mb2), C1), cv2.add(cv2.add(va, vb), C2))
    smap = cv2.divide(num, den)
    # ignore a 5-px border, as in the reference implementation
    if mask is None:
        return float(cv2.mean(smap[5:-5, 5:-5])[0]), smap
    inner = np.zeros(smap.shape, np.uint8)
    inner[5:-5, 5:-5] = 1
    inner &= mask.astype(np.uint8)
    return float(cv2.mean(smap, mask=inner)[0]), smap


def mse(a: np.ndarray, b: np.ndarray, mask: np.ndarray | None = None) -> float:
    """MSE in 0..255 units (a, b uint8)."""
    ch = a.shape[2] if a.ndim == 3 else 1
    if mask is None:
        return float(cv2.norm(a, b, cv2.NORM_L2SQR)) / (a.shape[0] * a.shape[1] * ch)
    m8 = mask.astype(np.uint8)
    cnt = cv2.countNonZero(m8)
    return float(cv2.norm(a, b, cv2.NORM_L2SQR, mask=m8)) / max(cnt * ch, 1)


def psnr(m: float) -> float:
    return float("inf") if m <= 0 else float(10 * np.log10(255.0 ** 2 / m))


# --------------------------------------------------------------------------
# Haloing / ringing
# --------------------------------------------------------------------------
def edge_mask(g_orig: np.ndarray, pct: float = 90.0) -> np.ndarray:
    G = grad_mag(g_orig)
    thr = max(np.percentile(G, pct), 0.02)
    return G >= thr


def gradient_overshoot(g_orig: np.ndarray, g_proc: np.ndarray, win: int = 7,
                       mask: np.ndarray | None = None):
    """Local Sobel gradient overshoot ratio |grad I_sharp| / |grad I_orig|.

    Returns (mean ratio over edge pixels, ratio map).  1.0 = unchanged,
    >1 = edges amplified (haloing), <1 = edges attenuated (blur)."""
    Go, Gp = grad_mag(g_orig), grad_mag(g_proc)
    ratio = (_box(Gp, win) + 0.01) / (_box(Go, win) + 0.01)
    edges = edge_mask(g_orig)
    if mask is not None:
        edges &= mask
    score = float(ratio[edges].mean()) if edges.any() else 1.0
    return score, ratio.astype(np.float32)


def halo_map(g_orig: np.ndarray, g_proc: np.ndarray, win: int = 5):
    """Intensity overshoot: how far the processed image rises above the original
    local maximum or falls below the original local minimum (bright/dark halos).
    Returns (share of pixels with halo > 2/255, mean halo on edges, map in [0,1])."""
    k = np.ones((win, win), np.uint8)
    lmax = cv2.dilate(g_orig, k)
    lmin = cv2.erode(g_orig, k)
    h = np.maximum(g_proc - lmax, 0) + np.maximum(lmin - g_proc, 0)
    edges = edge_mask(g_orig)
    return (float((h > 2 / 255).mean()),
            float(h[edges].mean() * 255) if edges.any() else 0.0,
            h.astype(np.float32))


# --------------------------------------------------------------------------
# Dynamic range
# --------------------------------------------------------------------------
def clipped_pixels(img: np.ndarray):
    if img.ndim == 3:
        hi = cv2.inRange(img, (0, 0, 0), (254, 254, 254)) == 0   # some channel at 255
        lo = cv2.inRange(img, (1, 1, 1), (255, 255, 255)) == 0   # some channel at 0
    else:
        hi, lo = img >= 255, img <= 0
    return hi, lo


def clipping(orig: np.ndarray, proc: np.ndarray):
    """Share of pixels that are clipped in `proc` but were not in `orig`.
    Returns (total share, highlight share, shadow share, map where
    +1 = new highlight clip, -1 = new shadow clip)."""
    if orig.ndim == 3:
        # 255 where NOT clipped (all channels inside the range)
        nhi_o = cv2.inRange(orig, (0, 0, 0), (254, 254, 254))
        nlo_o = cv2.inRange(orig, (1, 1, 1), (255, 255, 255))
        nhi_p = cv2.inRange(proc, (0, 0, 0), (254, 254, 254))
        nlo_p = cv2.inRange(proc, (1, 1, 1), (255, 255, 255))
    else:
        nhi_o, nlo_o = cv2.inRange(orig, 0, 254), cv2.inRange(orig, 1, 255)
        nhi_p, nlo_p = cv2.inRange(proc, 0, 254), cv2.inRange(proc, 1, 255)
    new_hi = cv2.bitwise_and(nhi_o, cv2.bitwise_not(nhi_p))   # clipped now, not before
    new_lo = cv2.bitwise_and(nlo_o, cv2.bitwise_not(nlo_p))
    n = new_hi.size
    nh, nl = cv2.countNonZero(new_hi), cv2.countNonZero(new_lo)
    cmap = cv2.subtract(new_hi, new_lo, dtype=cv2.CV_32F) / 255.0
    return (float((nh + nl) / n), float(nh / n), float(nl / n), cmap)


# --------------------------------------------------------------------------
# Detail loss
# --------------------------------------------------------------------------
def gradient_decay(g_orig: np.ndarray, g_proc: np.ndarray, win: int = 15,
                   mask: np.ndarray | None = None):
    """Local gradient-energy decay  1 - E_proc / E_orig,  E = box(|grad I|^2).
    Returns (global decay, map clipped to [-1, 1]).  0 = no loss, 1 = all detail gone."""
    Go, Gp = grad_mag(g_orig), grad_mag(g_proc)
    Eo, Ep = Go * Go, Gp * Gp
    if mask is not None:
        glob = 1.0 - float(Ep[mask].sum() / (Eo[mask].sum() + EPS))
    else:
        glob = 1.0 - float(Ep.sum() / (Eo.sum() + EPS))
    lo, lp = _box(Eo, win), _box(Ep, win)
    local = 1.0 - lp / (lo + 1e-4)
    # flat regions carry no detail to lose: fade the map there
    weight = np.clip(lo / (np.percentile(lo, 75) + EPS), 0, 1)
    return glob, np.clip(local * weight, -1, 1).astype(np.float32)


def high_freq_energy(g: np.ndarray, mask: np.ndarray | None = None, cutoff: float = 0.25) -> float:
    """Share of spectral energy above `cutoff` x Nyquist (radial), inside mask."""
    x = g.copy()
    if mask is not None:
        x = np.where(mask, x, x[mask].mean() if mask.any() else 0)
    x = x - x.mean()
    F = np.fft.fftshift(np.abs(np.fft.fft2(x)) ** 2)
    h, w = g.shape
    yy, xx = np.ogrid[-(h // 2):h - h // 2, -(w // 2):w - w // 2]
    r = np.sqrt((yy / (h / 2)) ** 2 + (xx / (w / 2)) ** 2)
    return float(F[r > cutoff].sum() / (F.sum() + EPS))


# --------------------------------------------------------------------------
# One-call analysis of a photometric / filtering edit (optimised fast path:
# gradients are computed once and all reductions use OpenCV)
# --------------------------------------------------------------------------
def _fast_edges(G: np.ndarray, pct: float = 90.0) -> np.ndarray:
    thr = max(float(np.percentile(G[::4, ::4], pct)), 0.02)  # subsampled percentile
    return (G >= thr).astype(np.uint8)


def analyze(orig: np.ndarray, proc: np.ndarray, with_maps: bool = True) -> dict:
    """Full localized degradation analysis of `proc` against `orig` (same size,
    pixel-aligned).  Returns scalar metrics, maps and the analysis latency."""
    t0 = time.perf_counter()
    go, gp = gray(orig), gray(proc)
    gxo, gyo = sobel(go)
    gxp, gyp = sobel(gp)
    Go, Gp = cv2.magnitude(gxo, gyo), cv2.magnitude(gxp, gyp)
    Eo, Ep = cv2.multiply(Go, Go), cv2.multiply(Gp, Gp)
    edges = _fast_edges(Go)
    n_edges = cv2.countNonZero(edges)

    # SSIM map
    s, smap = ssim(go, gp)

    # gradient overshoot ratio (haloing) on edges
    bGo = _box(Go, 7)
    ovmap = cv2.divide(cv2.add(_box(Gp, 7), 0.01), cv2.add(bGo, 0.01))
    ov = cv2.mean(ovmap, mask=edges)[0] if n_edges else 1.0

    # intensity halo
    k = np.ones((5, 5), np.uint8)
    hmap = cv2.add(cv2.max(cv2.subtract(gp, cv2.dilate(go, k)), 0.0),
                   cv2.max(cv2.subtract(cv2.erode(go, k), gp), 0.0))
    halo_share = cv2.countNonZero((hmap > 2 / 255).astype(np.uint8)) / hmap.size
    halo_edge = cv2.mean(hmap, mask=edges)[0] * 255 if n_edges else 0.0

    # clipping
    clip_tot, clip_hi, clip_lo, cmap = clipping(orig, proc)

    # gradient-energy decay
    so, sp = cv2.sumElems(Eo)[0], cv2.sumElems(Ep)[0]
    dec = 1.0 - sp / (so + EPS)
    lo, lp = _box(Eo, 15), _box(Ep, 15)
    # local decay 1 - lp/lo, faded in flat regions (they have no detail to lose)
    p75 = float(np.percentile(lo[::4, ::4], 75)) + EPS
    weight = cv2.min(cv2.multiply(lo, 1.0 / p75), 1.0)
    dmap = cv2.subtract(1.0, cv2.divide(lp, cv2.add(lo, 1e-4)))
    dmap = cv2.max(cv2.min(cv2.multiply(dmap, weight), 1.0), -1.0)

    # focus baselines
    n = go.size
    ten_o, ten_p = so / n, sp / n
    lap_o = cv2.meanStdDev(cv2.Laplacian(go, cv2.CV_32F, ksize=3))[1][0, 0] ** 2
    lap_p = cv2.meanStdDev(cv2.Laplacian(gp, cv2.CV_32F, ksize=3))[1][0, 0] ** 2
    m = mse(orig, proc)
    latency = (time.perf_counter() - t0) * 1000
    out = {
        "ssim": s,
        "mse": m,
        "psnr": psnr(m),
        "overshoot_ratio": float(ov),
        "halo_share": float(halo_share),
        "halo_edge_mean": float(halo_edge),
        "clip_new": clip_tot,
        "clip_highlight": clip_hi,
        "clip_shadow": clip_lo,
        "grad_decay": dec,
        "tenengrad_orig": ten_o,
        "tenengrad_proc": ten_p,
        "tenengrad_ratio": ten_p / (ten_o + EPS),
        "lapvar_orig": float(lap_o),
        "lapvar_proc": float(lap_p),
        "lapvar_ratio": float(lap_p / (lap_o + EPS)),
        "latency_ms": latency,
    }
    if with_maps:
        out["maps"] = {
            "ssim_loss": cv2.max(cv2.subtract(1.0, smap), 0.0),
            "overshoot": ovmap,
            # display version: |ratio - 1| emphasised where the original has structure
            "overshoot_edges": cv2.multiply(
                cv2.min(cv2.absdiff(ovmap, 1.0), 2.0),
                cv2.min(cv2.multiply(bGo, 1.0 / (float(np.percentile(bGo[::4, ::4], 90)) + EPS)), 1.0)),
            "halo": hmap,
            "clipping": cmap,
            "grad_decay": dmap.astype(np.float32),
        }
    return out


def analyze_roundtrip(orig: np.ndarray, back: np.ndarray, mask: np.ndarray) -> dict:
    """Cycle-drift analysis of T^-1(T(I)) against I inside the valid mask."""
    go, gb = gray(orig), gray(back)
    m = mse(orig, back, mask)
    s, smap = ssim(go, gb, mask)
    hf_o = high_freq_energy(go, mask)
    hf_b = high_freq_energy(gb, mask)
    edges = edge_mask(go) & mask
    Go, Gb = grad_mag(go), grad_mag(gb)
    edge_att = 1.0 - float(Gb[edges].mean() / (Go[edges].mean() + EPS)) if edges.any() else 0.0
    err = np.abs(go - gb)
    err[~mask] = 0
    return {
        "cycle_mse": m,
        "cycle_psnr": psnr(m),
        "cycle_ssim": s,
        "hf_loss": 1.0 - hf_b / (hf_o + EPS),
        "edge_attenuation": edge_att,
        "tenengrad_ratio": tenengrad(gb, mask) / (tenengrad(go, mask) + EPS),
        "maps": {"abs_error": err.astype(np.float32),
                 "ssim_loss": np.where(mask, np.clip(1 - smap, 0, 1), 0).astype(np.float32)},
    }


def analyze_scaled(orig: np.ndarray, proc: np.ndarray, scale: float = 0.5,
                   with_maps: bool = True) -> dict:
    """Fast mode: run the same analysis on an area-downsampled copy.
    Latency includes the resampling. Maps are returned at the reduced size."""
    if scale >= 1:
        return analyze(orig, proc, with_maps)
    t0 = time.perf_counter()
    h, w = orig.shape[:2]
    size = (max(1, round(w * scale)), max(1, round(h * scale)))
    o = cv2.resize(orig, size, interpolation=cv2.INTER_AREA)
    p = cv2.resize(proc, size, interpolation=cv2.INTER_AREA)
    out = analyze(o, p, with_maps)
    # clipping must be judged at full resolution (area-averaging hides clipped pixels)
    out["clip_new"], out["clip_highlight"], out["clip_shadow"], cmap = clipping(orig, proc)
    if with_maps:
        out["maps"]["clipping"] = cv2.resize(cmap, size, interpolation=cv2.INTER_NEAREST)
    out["latency_ms"] = (time.perf_counter() - t0) * 1000
    return out
