"""Correctness tests for PixelLab.   Run:  python -m pytest -q"""
import sys
from pathlib import Path

import numpy as np
import pytest
from skimage import data
from skimage.metrics import structural_similarity

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pixellab_core import experiment as E  # noqa: E402
from pixellab_core import metrics as M  # noqa: E402
from pixellab_core import ops  # noqa: E402


@pytest.fixture(scope="module")
def img():
    return data.astronaut()


def test_ssim_matches_scikit_image(img):
    a, b = M.gray(img), M.gray(ops.gaussian_blur(img, 2))
    ref = structural_similarity(a, b, data_range=1, gaussian_weights=True, sigma=1.5,
                                use_sample_covariance=False)
    assert abs(M.ssim(a, b)[0] - ref) < 1e-4


def test_identity_is_no_degradation(img):
    r = M.analyze(img, img.copy())
    assert r["ssim"] == pytest.approx(1.0, abs=1e-6)
    assert r["overshoot_ratio"] == pytest.approx(1.0, abs=1e-6)
    assert r["clip_new"] == 0
    assert r["grad_decay"] == pytest.approx(0.0, abs=1e-6)
    assert r["mse"] == 0


def test_clipping_detects_new_clipped_pixels():
    x = np.full((10, 10, 3), 200, np.uint8)
    x[:5] = 100
    out = ops.brightness_contrast(x, 1.0, 60)         # 200 -> 255 (clipped), 100 -> 160
    tot, hi, lo, cmap = M.clipping(x, out)
    assert tot == pytest.approx(0.5) and hi == pytest.approx(0.5) and lo == 0
    assert (cmap[5:] == 1).all() and (cmap[:5] == 0).all()
    # pixels that were already clipped are not counted again
    assert M.clipping(out, ops.brightness_contrast(out, 1.0, 10))[0] < 0.5 + 1e-9


def test_blur_decay_is_monotonic(img):
    decays = [M.analyze(img, ops.gaussian_blur(img, s), False)["grad_decay"] for s in (1, 3, 9)]
    assert 0 < decays[0] < decays[1] < decays[2] < 1


def test_unsharp_overshoot_grows_with_strength(img):
    ov = [M.analyze(img, ops.unsharp_mask(img, 2, k), False)["overshoot_ratio"] for k in (0.5, 1, 3)]
    assert 1 < ov[0] < ov[1] < ov[2]
    assert M.analyze(img, ops.gaussian_blur(img, 2), False)["overshoot_ratio"] < 1


def test_homography_inverse_roundtrips_points(img):
    H = ops.homography_matrix(img.shape, 20, 0.9, 0.15, -0.1)
    pts = np.array([[10, 20, 1], [300, 400, 1]], float).T
    back = ops.invert(H) @ (H @ pts)
    assert np.allclose(back[:2] / back[2], pts[:2], atol=1e-6)


def test_identity_warp_has_zero_drift(img):
    I = ops.affine_matrix(img.shape, 0, 1)
    for interp in ops.INTERPOLATIONS:
        back = ops.roundtrip(img, I, interp)[1]
        mask = ops.valid_roundtrip_mask(img.shape, I)
        assert M.mse(img, back, mask) < 1e-6


def test_bicubic_drifts_less_than_nearest(img):
    H = ops.homography_matrix(img.shape, 30, 0.8, 0.16, 0.08)
    mask = ops.valid_roundtrip_mask(img.shape, H)
    mse = {i: M.mse(img, ops.roundtrip(img, H, i)[1], mask) for i in ops.INTERPOLATIONS}
    assert mse["bicubic"] < mse["bilinear"] < mse["nearest"]


def test_experiment_design_has_816_trials():
    assert all(len(v) == 6 for v in E.STEPS.values())
    assert 6 * len(E.OPERATIONS) * 34 == 816


def test_fast_mode_close_to_full(img):
    out = ops.unsharp_mask(img, 2, 2)
    full, half = M.analyze(img, out, False), M.analyze_scaled(img, out, 0.5, False)
    assert half["clip_new"] == full["clip_new"]
    assert abs(half["ssim"] - full["ssim"]) < 0.1
