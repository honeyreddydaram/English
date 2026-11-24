# PixelLab

**An interactive framework for quantifying photometric and geometric image degradation.**

PixelLab detects, localizes and measures the damage that common edits do to an image:
dynamic-range clipping, edge haloing, structural detail loss, and resampling blur. It has
an interactive web dashboard and a batch experiment pipeline (816 trials) that writes
every figure and table the paper needs.

---

## 1. Install (once, about 5 minutes)

You need **Python 3.9 or newer** (on Windows, tick "Add Python to PATH" in the installer).

```bash
cd pixellab
python -m venv .venv
# Windows:      .venv\Scripts\activate
# macOS/Linux:  source .venv/bin/activate
pip install -r requirements.txt
```

## 2. Launch the dashboard

```bash
python server.py
```

Your browser opens at http://localhost:8000. If it doesn't, open that address yourself.
Stop the server with Ctrl+C. Pick a dataset image at the top, or click **Upload photo** to
use your own.

The dashboard is a custom HTML/CSS/JavaScript page (`web/`) served by a small FastAPI
server (`server.py`). Every number it shows comes from the same tested `pixellab_core`
Python code that produces the paper's batch results. It needs no internet connection and
has light and dark themes.

| Page | What it does |
|------|--------------|
| **Editor** | Brightness/contrast (I′ = αI + β), unsharp masking (σ, k) and Gaussian blur, stacked live. Views: a drag-to-compare before/after slider, a heatmap overlay with an opacity control, and side by side. Five degradation maps (SSIM loss, gradient overshoot, halo intensity, clipping, detail loss) and nine metric cards that turn red past your thresholds τ. Also warnings, live RGB and brightness histograms with hover readout, presets, and downloads (edited image, heatmap overlay PNG, JSON report). You can type a slider value directly; double-click a slider to reset it. |
| **Geometry** | Affine 2×3 or homography 3×3 warps with the live matrix (perspective terms highlighted). Compares nearest, bilinear and bicubic on cycle drift MSE(I, T⁻¹(T(I))), PSNR, SSIM, edge attenuation, high-frequency loss and warp time, with the best value highlighted. Shows error maps and four zoomed crops; click the original image to move the crop. |
| **Sensitivity sweep** | Runs the 6 experimental steps of any operation on the current image, with a chart for each measure and CSV export. |
| **Results** | The batch figures (click to enlarge), every summary table, and a scatter explorer of all trials with Pearson r. |
| **Label trials** | One-click or keyboard (**A** acceptable, **D** degraded, **S** skip, **U** undo) visual labels for the ROC/AUC analysis. |
| **Methods** | All formulas and references. |

## 3. Run the experiment (the 816 trials)

**Step 1. Get the data.**

```bash
python scripts/download_kodak.py           # 24 Kodak images -> data/kodak/
```

Then copy your **10 challenging photos** into `data/edge_cases/`. The filename prefix sets
the category: `snow_01.jpg`, `specular_01.jpg`, `dark_01.jpg` and so on. See
`data/edge_cases/README.md`.

**Step 2. Run everything.**

```bash
python scripts/run_all.py
```

This runs `run_experiments.py`, which takes about 2 minutes:
6 steps × 4 operations × 34 images = **816 trials**, plus 4,896 geometric round trips
(2 warp models × 3 interpolations). It then runs `benchmark_latency.py`
(720p and 1080p, full and half resolution) and `make_figures.py`.

**Step 3. Label about 120 trials** on the dashboard's **Label trials** page (about 10 minutes
with the keyboard),
then run `python scripts/make_figures.py` again. This adds the ROC curves, AUC and the
best warning threshold τ.

**Outputs**

```
results/trials.csv          one row per trial, all metrics
results/geometric.csv       cycle drift per interpolation / warp model
results/latency.csv         timing samples
results/labels.csv          your visual labels
results/summary.md          every number for the Results section
results/tables/*.csv        sensitivity, interpolation, correlations, ROC/AUC, latency, failure modes
results/figures/            300-dpi PNGs:
   fig1_sensitivity_curves      metric vs parameter step, Kodak vs edge cases
   fig2_interpolation_tradeoffs cycle drift, edge attenuation, HF loss, warp time
   fig3_metric_correlations     gradient decay / overshoot vs SSIM, Tenengrad, LapVar (Pearson r)
   fig4_roc_curves              our detectors vs SSIM/Tenengrad baselines (AUC, Youden τ)
   fig5_latency                 720p / 1080p vs the 100 ms budget
   fig6_failure_modes           clipping false alarms on high-key / low-key scenes
   fig7_example_heatmaps        qualitative example
```

## 4. Methods (how each research question is answered)

| RQ | Measure (ours) | Baselines | Where |
|----|----------------|-----------|-------|
| 1. Haloing & structural loss | Local Sobel gradient-overshoot ratio, mean(box(\|∇I_sharp\|)/box(\|∇I_orig\|)) on edge pixels; halo intensity beyond the original local min/max; local gradient-energy decay 1 − E_proc/E_orig | SSIM (Wang 2004), Tenengrad (Krotkov 1988), Laplacian variance | fig1, fig3, fig4, `correlations.csv` |
| 2. Interpolation loss | Cycle drift MSE(I, T⁻¹(T(I))) on the valid mask, edge attenuation, high-frequency spectral energy loss | nearest vs bilinear vs bicubic, affine vs homography; Wilcoxon paired tests | fig2, `interpolation.csv` |
| 3. Real-time feasibility | Full localized analysis (5 maps + 8 scalars) timed per frame | 100 ms budget; full vs half resolution | fig5, `latency.csv` |

Dynamic-range loss is the share of pixels that are clipped (0 or 255) after the edit but
were not clipped before. Because pixels already clipped in the original are not counted,
high-key and low-key scenes do not raise false alarms; fig6 tests this.

SSIM uses the Gaussian-window formulation (11×11, σ = 1.5), implemented with OpenCV filters.
It matches scikit-image to within 1e-6 (see the tests) and runs in about 11 ms at 1080p.

## 5. Tests

```bash
python -m pytest -q
```

The 18 tests check that SSIM matches scikit-image, that an identity edit gives no
degradation, clipping accounting, that blur decay rises monotonically, that overshoot grows
with strength, homography inversion, zero drift for an identity warp, interpolation
ordering and the experiment size. They also cover every web API endpoint, including that
the dashboard's numbers equal the core library's, uploads, and error handling.

## 6. Optional: Jetson Nano latency

To add an embedded-device row to the latency results, copy the `pixellab` folder to the
Jetson, run `pip install numpy pandas scikit-image`, use the Jetson's own OpenCV, and run:

```bash
python3 scripts/benchmark_latency.py --device jetson-nano
```

Copy the resulting `results/latency.csv` back to your laptop and run `make_figures.py`.
fig5 will then compare both devices.

## Project layout

```
pixellab/
├── server.py                 FastAPI server: JSON API over pixellab_core + serves the page
├── web/                      dashboard front end (no build step, no external libraries)
│   ├── index.html  styles.css
│   └── js/  main · source · editor · geometry · sweep · results · label · charts · compare · util
├── pixellab_core/
│   ├── ops.py                point ops, unsharp mask, blur, affine / homography warps
│   ├── metrics.py            SSIM, overshoot, halo, clipping, gradient decay, Tenengrad, LapVar, cycle drift
│   ├── experiment.py         the 6 × 4 experimental design, dataset loading
│   └── viz.py                heatmap colouring, image encoding, histograms
├── scripts/
│   ├── download_kodak.py
│   ├── run_experiments.py
│   ├── benchmark_latency.py
│   ├── make_figures.py
│   └── run_all.py
├── tests/                    test_pixellab.py (metrics) · test_server.py (API)
├── data/kodak/  data/edge_cases/
└── results/
```

## References

1. R. Hartley and A. Zisserman, *Multiple View Geometry in Computer Vision*, 2nd ed., Cambridge University Press, 2003.
2. R. Szeliski, *Computer Vision: Algorithms and Applications*, 2nd ed., Springer, 2022.
3. Z. Wang, A. C. Bovik, H. R. Sheikh and E. P. Simoncelli, "Image quality assessment: From error visibility to structural similarity," *IEEE Trans. Image Processing*, 13(4), 600–612, 2004.
4. E. Krotkov, "Focusing," *International Journal of Computer Vision*, 1(3), 223–237, 1988.
