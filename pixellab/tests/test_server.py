"""API tests for the PixelLab web server.   Run:  python -m pytest -q"""
import io
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import server  # noqa: E402

client = TestClient(server.app)


def test_index_and_images():
    assert client.get("/").status_code == 200
    ims = client.get("/api/images").json()["images"]
    assert any(i["id"] == "sample:astronaut" for i in ims)


def test_identity_edit_has_no_degradation():
    r = client.post("/api/edit", json={"image_id": "sample:astronaut", "max_side": 512}).json()
    m = r["metrics"]
    assert m["ssim"] == pytest.approx(1.0, abs=1e-6) and m["clip_new"] == 0
    assert m["psnr"] is None                      # infinite PSNR is sent as null
    assert set(r["heatmaps"]) == {"ssim_loss", "overshoot_edges", "halo", "clipping", "grad_decay"}
    assert len(r["hist"]["edited"]["luma"]) == 256 and r["original"].startswith("data:image/jpeg")


def test_edit_matches_core_library():
    from pixellab_core import experiment as E, metrics as M, ops
    body = {"image_id": "sample:coffee", "max_side": 512, "us_sigma": 2, "us_k": 2, "with_original": False}
    r = client.post("/api/edit", json=body).json()
    img = E.fit(server._load_full("sample:coffee"), 512)
    ref = M.analyze(img, ops.unsharp_mask(img, 2, 2), with_maps=False)
    assert r["original"] is None
    assert r["metrics"]["overshoot_ratio"] == pytest.approx(ref["overshoot_ratio"], rel=1e-6)
    assert r["metrics"]["ssim"] == pytest.approx(ref["ssim"], rel=1e-6)


@pytest.mark.parametrize("model", ["affine", "homography"])
def test_geometry(model):
    r = client.post("/api/geometry", json={"image_id": "sample:astronaut", "max_side": 512, "model": model}).json()
    assert len(r["matrix"]) == (2 if model == "affine" else 3)
    mse = {k: v["metrics"]["cycle_mse"] for k, v in r["interps"].items()}
    assert mse["bicubic"] < mse["nearest"]
    assert 0 <= r["focus"][0] <= 1 and 0 <= r["focus"][1] <= 1


def test_sweep_has_six_steps():
    r = client.post("/api/sweep", json={"image_id": "sample:astronaut", "max_side": 256, "op": "gaussian_blur"}).json()
    assert [row["step"] for row in r["rows"]] == [1, 2, 3, 4, 5, 6] and len(r["thumbs"]) == 6
    assert client.post("/api/sweep", json={"image_id": "sample:astronaut", "op": "nope"}).status_code == 400


def test_upload_roundtrip():
    img = np.zeros((40, 60, 3), np.uint8); img[:, 30:] = 200
    ok, buf = cv2.imencode(".png", img)
    up = client.post("/api/upload", files={"file": ("t.png", io.BytesIO(buf.tobytes()), "image/png")}).json()
    assert up["width"] == 60 and up["height"] == 40
    r = client.post("/api/edit", json={"image_id": up["id"], "beta": 80})
    assert r.status_code == 200 and r.json()["metrics"]["clip_new"] > 0.4
    bad = client.post("/api/upload", files={"file": ("x.txt", io.BytesIO(b"hello"), "text/plain")})
    assert bad.status_code == 400


def test_unknown_image_is_404():
    assert client.post("/api/edit", json={"image_id": "sample:nope"}).status_code == 404
    assert client.post("/api/edit", json={"image_id": "upload:missing"}).status_code == 404
