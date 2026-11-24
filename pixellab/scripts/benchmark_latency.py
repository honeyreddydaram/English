"""Research question 3: can localized degradation analysis run in < 100 ms per frame?

Times the full analysis (SSIM map, gradient-overshoot map, halo map, clipping map,
gradient-decay map, Tenengrad, Laplacian variance) at 720p and 1080p, at full and
half analysis resolution, plus each operation and each interpolation's warp time.

    python scripts/benchmark_latency.py            # uses data/kodak images
    python scripts/benchmark_latency.py --repeats 50

Writes results/latency.csv  (also works on a Jetson Nano: copy the folder and run it there,
then pass --device jetson so both machines can be compared in the paper).
"""
from __future__ import annotations

import argparse
import platform
import sys
import time
from pathlib import Path

import cv2
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pixellab_core import experiment as E  # noqa: E402
from pixellab_core import metrics as M  # noqa: E402
from pixellab_core import ops  # noqa: E402

RESOLUTIONS = {"720p": (1280, 720), "1080p": (1920, 1080)}


def timeit(fn, repeats):
    fn()  # warm-up
    ts = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        ts.append((time.perf_counter() - t0) * 1000)
    return ts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repeats", type=int, default=30)
    ap.add_argument("--images", type=int, default=5, help="number of source images to use")
    ap.add_argument("--device", default=platform.node() or "laptop")
    ap.add_argument("--out", default=str(E.RESULTS / "latency.csv"))
    args = ap.parse_args()

    items = [i for i in E.list_images() if i["set"] == "kodak"][:args.images] or E.list_images()[:args.images]
    if not items:
        from skimage import data
        sources = [data.astronaut(), data.coffee(), data.chelsea()]
        print("No dataset found - using scikit-image sample images.")
    else:
        sources = [E.load_image(i) for i in items]

    print(f"Device: {args.device} | {platform.processor() or platform.machine()} | "
          f"OpenCV {cv2.__version__} | threads {cv2.getNumThreads()}")
    rows = []
    for res, (w, h) in RESOLUTIONS.items():
        for si, src in enumerate(sources):
            img = cv2.resize(src, (w, h), interpolation=cv2.INTER_CUBIC)
            edits = {
                "brightness_contrast": ops.brightness_contrast(img, 1.4, 20),
                "unsharp_mask": ops.unsharp_mask(img, 2, 2),
                "gaussian_blur": ops.gaussian_blur(img, 3),
            }
            for op, proc in edits.items():
                for mode, scale in [("full", 1.0), ("half", 0.5)]:
                    ts = timeit(lambda: M.analyze_scaled(img, proc, scale), args.repeats)
                    rows += [dict(device=args.device, resolution=res, image=si, task="analysis",
                                  variant=f"{op}/{mode}", mode=mode, ms=t) for t in ts]
            # cost of the edit itself
            for op, fn in [("brightness_contrast", lambda: ops.brightness_contrast(img, 1.4, 20)),
                           ("unsharp_mask", lambda: ops.unsharp_mask(img, 2, 2)),
                           ("gaussian_blur", lambda: ops.gaussian_blur(img, 3))]:
                rows += [dict(device=args.device, resolution=res, image=si, task="operation",
                              variant=op, mode="-", ms=t) for t in timeit(fn, args.repeats)]
            H = ops.homography_matrix(img.shape, 15, 0.85, 0.12, 0.06)
            A = ops.affine_matrix(img.shape, 15, 0.85)
            for kind, Mx in [("affine", A), ("homography", H)]:
                for interp in ops.INTERPOLATIONS:
                    ts = timeit(lambda: ops.warp(img, Mx, interp), args.repeats)
                    rows += [dict(device=args.device, resolution=res, image=si, task="warp",
                                  variant=f"{kind}/{interp}", mode="-", ms=t) for t in ts]
        print(f"  {res} done")

    df = pd.DataFrame(rows)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    if out.exists():  # append other devices' runs, replace this device's
        old = pd.read_csv(out)
        df = pd.concat([old[old.device != args.device], df], ignore_index=True)
    df.to_csv(out, index=False)

    me = df[df.device == args.device]
    an = me[me.task == "analysis"].groupby(["resolution", "mode"]).ms
    summary = pd.DataFrame({"median_ms": an.median(), "p95_ms": an.quantile(0.95),
                            "under_100ms_%": an.apply(lambda s: 100 * (s < 100).mean())})
    print("\nLocalized analysis latency (all three edit types pooled):")
    print(summary.round(1).to_string())
    print(f"\nSaved {out}")


if __name__ == "__main__":
    main()
