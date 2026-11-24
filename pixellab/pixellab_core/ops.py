"""Image operations studied by PixelLab.

Photometric:  brightness/contrast  I' = alpha * I + beta
Filtering:    unsharp masking (radius sigma, strength k), Gaussian blur (sigma)
Geometric:    2x3 affine matrices and 3x3 homographies (x' ~ H x),
              warped with nearest-neighbour, bilinear or bicubic interpolation.

All functions take and return uint8 RGB (or grayscale) numpy arrays.
"""
from __future__ import annotations

import cv2
import numpy as np

INTERPOLATIONS = {
    "nearest": cv2.INTER_NEAREST,
    "bilinear": cv2.INTER_LINEAR,
    "bicubic": cv2.INTER_CUBIC,
}


def _to_u8(x: np.ndarray) -> np.ndarray:
    return np.clip(np.rint(x), 0, 255).astype(np.uint8)


# --------------------------------------------------------------------------
# Point transformations
# --------------------------------------------------------------------------
def brightness_contrast(img: np.ndarray, alpha: float = 1.0, beta: float = 0.0) -> np.ndarray:
    """I' = alpha * I + beta  (beta in 0..255 units), then clipped to [0, 255]."""
    return _to_u8(img.astype(np.float32) * alpha + beta)


# --------------------------------------------------------------------------
# Spatial filtering
# --------------------------------------------------------------------------
def gaussian_blur(img: np.ndarray, sigma: float) -> np.ndarray:
    if sigma <= 0:
        return img.copy()
    return cv2.GaussianBlur(img, (0, 0), sigmaX=float(sigma), borderType=cv2.BORDER_REFLECT)


def unsharp_mask(img: np.ndarray, sigma: float = 1.0, k: float = 1.0) -> np.ndarray:
    """Sharpened = I + k * (I - G_sigma * I)."""
    if sigma <= 0 or k == 0:
        return img.copy()
    f = img.astype(np.float32)
    blurred = cv2.GaussianBlur(f, (0, 0), sigmaX=float(sigma), borderType=cv2.BORDER_REFLECT)
    return _to_u8(f + k * (f - blurred))


# --------------------------------------------------------------------------
# Geometric transformations
# --------------------------------------------------------------------------
def affine_matrix(shape, angle: float = 0.0, scale: float = 1.0,
                  tx: float = 0.0, ty: float = 0.0, shear: float = 0.0) -> np.ndarray:
    """2x3 affine: rotation `angle` (deg) and `scale` about the image centre,
    horizontal `shear`, then translation (tx, ty) in pixels."""
    h, w = shape[:2]
    c = (w / 2.0, h / 2.0)
    A = np.vstack([cv2.getRotationMatrix2D(c, angle, scale), [0, 0, 1]])
    S = np.array([[1, shear, -shear * c[1]], [0, 1, 0], [0, 0, 1]], dtype=np.float64)
    T = np.array([[1, 0, tx], [0, 1, ty], [0, 0, 1]], dtype=np.float64)
    return (T @ S @ A)[:2].astype(np.float64)


def homography_matrix(shape, angle: float = 0.0, scale: float = 1.0,
                      tilt_x: float = 0.0, tilt_y: float = 0.0) -> np.ndarray:
    """3x3 homography: a keystone/perspective warp composed with rotation+scale.

    tilt_x in [0, 0.4]: the top edge is pulled inwards by tilt_x * width on each side
    (camera tilted up/down).  tilt_y: the right edge is pulled inwards vertically
    (camera panned).  Negative values push the opposite edge.
    """
    h, w = shape[:2]
    src = np.float32([[0, 0], [w, 0], [w, h], [0, h]])
    dst = src.copy()  # TL, TR, BR, BL
    ax, ay = abs(tilt_x) * w, abs(tilt_y) * h
    if tilt_x > 0:    # shrink top edge
        dst[0, 0] += ax; dst[1, 0] -= ax
    elif tilt_x < 0:  # shrink bottom edge
        dst[3, 0] += ax; dst[2, 0] -= ax
    if tilt_y > 0:    # shrink right edge
        dst[1, 1] += ay; dst[2, 1] -= ay
    elif tilt_y < 0:  # shrink left edge
        dst[0, 1] += ay; dst[3, 1] -= ay
    P =cv2.getPerspectiveTransform(src, dst).astype(np.float64)
    A = np.vstack([affine_matrix(shape, angle, scale), [0, 0, 1]])
    H = A @ P
    return H / H[2, 2]


def as_3x3(M: np.ndarray) -> np.ndarray:
    return M if M.shape == (3, 3) else np.vstack([M, [0, 0, 1]])


def invert(M: np.ndarray) -> np.ndarray:
    if M.shape == (2, 3):
        return cv2.invertAffineTransform(M)
    Hi = np.linalg.inv(M)
    return Hi / Hi[2, 2]


def warp(img: np.ndarray, M: np.ndarray, interp: str = "bilinear", out_shape=None) -> np.ndarray:
    h, w = (out_shape or img.shape)[:2]
    flag = INTERPOLATIONS[interp]
    if M.shape == (2, 3):
        return cv2.warpAffine(img, M, (w, h), flags=flag,
                              borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    return cv2.warpPerspective(img, M, (w, h), flags=flag,
                               borderMode=cv2.BORDER_CONSTANT, borderValue=0)


def valid_roundtrip_mask(shape, M: np.ndarray, erode_px: int = 3) -> np.ndarray:
    """Pixels that survive warp -> inverse warp without touching the border."""
    h, w = shape[:2]
    ones = np.full((h, w), 255, np.uint8)
    fwd = warp(ones, M, "nearest")
    back = warp(fwd, invert(M), "nearest")
    mask = back == 255
    if erode_px > 0:
        k = np.ones((2 * erode_px + 1, 2 * erode_px + 1), np.uint8)
        mask = cv2.erode(mask.astype(np.uint8), k) > 0
    return mask


def roundtrip(img: np.ndarray, M: np.ndarray, interp: str):
    """Returns (forward-warped image, T^-1(T(I)) round-trip image)."""
    fwd = warp(img, M, interp)
    back = warp(fwd, invert(M), interp)
    return fwd, back
