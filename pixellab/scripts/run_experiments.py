"""Run the full PixelLab experiment: 6 steps x 4 operations x N images.

    python scripts/run_experiments.py                 # data/kodak + data/edge_cases
    python scripts/run_experiments.py --limit 3       # quick smoke test

Writes
  results/trials.csv     one row per trial (816 with 24 Kodak + 10 edge images)
  results/geometric.csv  one row per (trial, warp type, interpolation): cycle drift etc.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pixellab_core import experiment as E  # noqa: E402
from pixellab_core import metrics as M  # noqa: E402
from pixellab_core import ops  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kodak", default=str(E.DATA / "kodak"))
    ap.add_argument("--edge", default=str(E.DATA / "edge_cases"))
    ap.add_argument("--out", default=str(E.RESULTS))
    ap.add_argument("--limit", type=int, default=0, help="use only the first N images")
    args = ap.parse_args()

    items = E.list_images(args.kodak, args.edge)
    if args.limit:
        items = items[:args.limit]
    if not items:
        sys.exit("No images found. Run scripts/download_kodak.py and add your edge-case "
                 "photos to data/edge_cases/ first.")
    n_k = sum(i["set"] == "kodak" for i in items)
    n_e = len(items) - n_k
    total = len(items) * len(E.OPERATIONS) * 6
    print(f"{n_k} Kodak + {n_e} edge-case images -> {total} trials")

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    rows, geo_rows = [], []
    t_start = time.time()
    done = 0
    for item in items:
        img = E.load_image(item)
        h, w = img.shape[:2]
        hi0, lo0 = M.clipped_pixels(img)
        orig_clip = float((hi0 | lo0).mean())
        mean_luma = float(M.gray(img).mean())
        for op in E.OPERATIONS:
            for step, p in enumerate(E.STEPS[op], start=1):
                trial_id = f"{item['id']}|{op}|{step}"
                base = dict(trial_id=trial_id, image=item["id"], set=item["set"],
                            category=item["category"], width=w, height=h,
                            orig_clip_share=orig_clip, mean_luma=mean_luma,
                            op=op, step=step, params=E.describe(op, p))
                if op != "geometric_warp":
                    t0 = time.perf_counter()
                    proc = E.apply(img, op, p)
                    op_ms = (time.perf_counter() - t0) * 1000
                    r = M.analyze(img, proc, with_maps=False)
                    base.update({k: v for k, v in r.items()})
                    base["op_ms"] = op_ms
                else:
                    mats = E.geometric_matrices(img.shape, p)
                    for kind, Mx in mats.items():
                        mask = ops.valid_roundtrip_mask(img.shape, Mx)
                        for interp in ops.INTERPOLATIONS:
                            t0 = time.perf_counter()
                            _, back = ops.roundtrip(img, Mx, interp)
                            warp_ms = (time.perf_counter() - t0) * 1000 / 2
                            r = M.analyze_roundtrip(img, back, mask)
                            r.pop("maps")
                            geo_rows.append(dict(trial_id=trial_id, image=item["id"],
                                                 set=item["set"], category=item["category"],
                                                 step=step, params=E.describe(op, p),
                                                 transform=kind, interp=interp,
                                                 valid_area=float(mask.mean()),
                                                 warp_ms=warp_ms, **r))
                            if kind == "homography" and interp == "bilinear":
                                # primary row: full analysis of the bilinear projective round trip
                                a = M.analyze(img, back, with_maps=False)
                                base.update(a)
                                base.update({f"geo_{k}": v for k, v in r.items()})
                    base["op_ms"] = float("nan")
                rows.append(base)
                done += 1
            print(f"  [{done:4d}/{total}] {item['id']:<20s} {op:<20s} "
                  f"({time.time() - t_start:5.1f}s)", flush=True)

    trials = pd.DataFrame(rows)
    geo = pd.DataFrame(geo_rows)
    trials.to_csv(out / "trials.csv", index=False)
    geo.to_csv(out / "geometric.csv", index=False)
    print(f"\nSaved {len(trials)} trials -> {out / 'trials.csv'}")
    print(f"Saved {len(geo)} geometric measurements -> {out / 'geometric.csv'}")
    print(f"Total time {time.time() - t_start:.1f}s")


if __name__ == "__main__":
    main()
