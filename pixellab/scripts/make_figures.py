"""Turn experiment results into paper figures, tables and a summary.

    python scripts/make_figures.py

Reads   results/trials.csv, results/geometric.csv,
        results/latency.csv (optional, from benchmark_latency.py),
        results/labels.csv  (optional, from the "Label trials" page of the app)
Writes  results/figures/*.png    (300 dpi, ready for the paper)
        results/tables/*.csv
        results/summary.md       (every number the Results section needs)
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from scipy import stats  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pixellab_core import experiment as E  # noqa: E402
from pixellab_core import metrics as M  # noqa: E402
from pixellab_core import ops  # noqa: E402

# validated categorical palette (first three slots are CVD-safe for all pairs)
BLUE, ORANGE, AQUA = "#2a78d6", "#eb6834", "#1baf7a"
INK, INK2, GRID = "#0b0b0b", "#52514e", "#e4e3df"
INTERP_COLOR = {"nearest": BLUE, "bilinear": ORANGE, "bicubic": AQUA}
SET_COLOR = {"kodak": BLUE, "edge": ORANGE}
SET_LABEL = {"kodak": "Kodak (24)", "edge": "Edge cases (10)"}
OP_TITLE = {"brightness_contrast": "Brightness / contrast", "unsharp_mask": "Unsharp masking",
            "gaussian_blur": "Gaussian blur", "geometric_warp": "Geometric warp (round trip)"}

plt.rcParams.update({
    "font.size": 9, "axes.titlesize": 10, "axes.labelsize": 9,
    "axes.edgecolor": INK2, "axes.labelcolor": INK, "xtick.color": INK2, "ytick.color": INK2,
    "axes.spines.top": False, "axes.spines.right": False, "axes.grid": True,
    "grid.color": GRID, "grid.linewidth": 0.6, "legend.frameon": False,
    "lines.linewidth": 2, "lines.markersize": 5, "figure.dpi": 110, "savefig.dpi": 300,
    "savefig.bbox": "tight",
})

# primary "warning" detector per operation, plus the baselines it is compared with.
# (column, sign): sign=+1 means larger value => more degraded
DETECTORS = {
    "brightness_contrast": {"New clipping share (ours)": ("clip_new", 1),
                            "1 - SSIM": ("ssim", -1),
                            "MSE": ("mse", 1)},
    "unsharp_mask": {"Gradient overshoot ratio (ours)": ("overshoot_ratio", 1),
                     "Halo intensity on edges (ours)": ("halo_edge_mean", 1),
                     "1 - SSIM": ("ssim", -1),
                     "Tenengrad ratio": ("tenengrad_ratio", 1),
                     "Laplacian-variance ratio": ("lapvar_ratio", 1)},
    "gaussian_blur": {"Gradient-energy decay (ours)": ("grad_decay", 1),
                      "1 - SSIM": ("ssim", -1),
                      "1 - Tenengrad ratio": ("tenengrad_ratio", -1),
                      "1 - Laplacian-variance ratio": ("lapvar_ratio", -1)},
    "geometric_warp": {"Cycle-drift MSE (ours)": ("geo_cycle_mse", 1),
                       "Edge attenuation (ours)": ("geo_edge_attenuation", 1),
                       "1 - SSIM": ("geo_cycle_ssim", -1)},
}
PRIMARY = {"brightness_contrast": ("clip_new", "New clipping share"),
           "unsharp_mask": ("overshoot_ratio", "Gradient overshoot ratio"),
           "gaussian_blur": ("grad_decay", "Gradient-energy decay"),
           "geometric_warp": ("geo_cycle_mse", "Cycle-drift MSE (bilinear, H)")}


def save(fig, out, name):
    fig.savefig(out / f"{name}.png")
    plt.close(fig)
    print(f"  figure  {name}.png")


def md_table(df: pd.DataFrame, floatfmt=3) -> str:
    df = df.copy()
    for c in df.columns:
        if pd.api.types.is_float_dtype(df[c]):
            df[c] = df[c].map(lambda v: "" if pd.isna(v) else f"{v:.{floatfmt}f}")
    cols = [str(c) for c in df.columns]
    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    for _, r in df.iterrows():
        lines.append("| " + " | ".join(str(v) for v in r.values) + " |")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
def fig_sensitivity(t, out):
    for s_ in ["kodak", "edge"]:
        SET_LABEL[s_] = f"{'Kodak' if s_ == 'kodak' else 'Edge cases'} ({t[t.set == s_].image.nunique()})"
    fig, axes = plt.subplots(4, 3, figsize=(9.5, 10))
    for r, op in enumerate(E.OPERATIONS):
        d = t[t.op == op]
        pcol, plabel = PRIMARY[op]
        ssim_col = "geo_cycle_ssim" if op == "geometric_warp" else "ssim"
        ten_col = "geo_tenengrad_ratio" if op == "geometric_warp" else "tenengrad_ratio"
        panels = [(ssim_col, "SSIM"), (pcol, plabel), (ten_col, "Tenengrad ratio (proc / orig)")]
        for c, (col, lab) in enumerate(panels):
            ax = axes[r, c]
            for s in ["kodak", "edge"]:
                g = d[d.set == s].groupby("step")[col]
                if g.ngroups == 0:
                    continue
                m, sd = g.mean(), g.std().fillna(0)
                ax.plot(m.index, m.values, "-o", color=SET_COLOR[s], label=SET_LABEL[s])
                lo = (m - sd).clip(lower=d[col].min())
                hi = (m + sd).clip(upper=d[col].max())
                ax.fill_between(m.index, lo, hi, color=SET_COLOR[s], alpha=0.15, lw=0)
            ax.set_xticks(range(1, 7))
            ax.set_ylabel(lab)
            if r == 3:
                ax.set_xlabel("Parameter step (1 = mild, 6 = severe)")
            if c == 0:
                ax.set_title(OP_TITLE[op], loc="left", fontweight="bold")
    axes[0, 2].legend(loc="best")
    fig.suptitle("Sensitivity curves: mean ± 1 SD across images", x=0.01, ha="left", fontsize=11)
    fig.tight_layout()
    save(fig, out, "fig1_sensitivity_curves")


def fig_interpolation(g, out):
    fig, axes = plt.subplots(2, 2, figsize=(9.5, 7))
    ax = axes[0, 0]
    for interp, col in INTERP_COLOR.items():
        for kind, ls in [("affine", "-"), ("homography", "--")]:
            m = g[(g.interp == interp) & (g["transform"] == kind)].groupby("step").cycle_mse.mean()
            ax.plot(m.index, m.values, ls, marker="o", color=col,
                    label=f"{interp} · {'affine' if kind == 'affine' else 'homography'}")
    ax.set(title="Cycle drift MSE(I, T⁻¹(T(I)))", xlabel="Parameter step", ylabel="MSE (8-bit units²)")
    ax.legend(fontsize=7, ncol=1)
    ax.set_xticks(range(1, 7))

    summ = g.groupby(["transform", "interp"]).agg(
        cycle_mse=("cycle_mse", "mean"), hf_loss=("hf_loss", "mean"),
        edge_att=("edge_attenuation", "mean"), warp_ms=("warp_ms", "mean")).reset_index()
    for ax, col, title in [(axes[0, 1], "edge_att", "Edge attenuation (1 - edge gradient ratio)"),
                           (axes[1, 0], "hf_loss", "High-frequency energy loss"),
                           (axes[1, 1], "warp_ms", "Warp time per frame (ms)")]:
        x = np.arange(2)
        wbar = 0.26
        for i, (interp, c) in enumerate(INTERP_COLOR.items()):
            vals = [summ[(summ["transform"] == k) & (summ.interp == interp)][col].mean()
                    for k in ["affine", "homography"]]
            bars = ax.bar(x + (i - 1) * (wbar + 0.02), vals, wbar, color=c, label=interp)
            ax.bar_label(bars, fmt="%.3g", fontsize=7, color=INK2, padding=2)
        ax.set_xticks(x, ["Affine (2×3)", "Homography (3×3)"])
        ax.set_title(title)
        ax.axhline(0, color=INK2, lw=0.8)
    axes[0, 1].legend()
    fig.suptitle("Interpolation trade-offs under affine and projective round trips",
                 x=0.01, ha="left", fontsize=11)
    fig.tight_layout()
    save(fig, out, "fig2_interpolation_tradeoffs")
    return summ


def fig_correlations(t, out):
    pairs = [
        ("gaussian_blur", "grad_decay", "ssim", "Gradient-energy decay", "SSIM"),
        ("gaussian_blur", "grad_decay", "tenengrad_ratio", "Gradient-energy decay", "Tenengrad ratio"),
        ("unsharp_mask", "overshoot_ratio", "ssim", "Gradient overshoot ratio", "SSIM"),
        ("unsharp_mask", "overshoot_ratio", "tenengrad_ratio", "Gradient overshoot ratio", "Tenengrad ratio"),
        ("unsharp_mask", "overshoot_ratio", "lapvar_ratio", "Gradient overshoot ratio", "Laplacian-variance ratio"),
        ("unsharp_mask", "halo_edge_mean", "ssim", "Halo intensity on edges (8-bit)", "SSIM"),
    ]
    rows = []
    fig, axes = plt.subplots(2, 3, figsize=(10, 6.3))
    for ax, (op, x, y, xl, yl) in zip(axes.flat, pairs):
        d = t[t.op == op][[x, y, "set"]].dropna()
        for s in ["kodak", "edge"]:
            dd = d[d.set == s]
            ax.scatter(dd[x], dd[y], s=14, color=SET_COLOR[s], alpha=0.75,
                       edgecolors="white", linewidths=0.4, label=SET_LABEL[s])
        if len(d) > 2:
            r, p = stats.pearsonr(d[x], d[y])
            rho, prho = stats.spearmanr(d[x], d[y])
            rows.append(dict(operation=op, x=xl, y=yl, n=len(d), pearson_r=r, p_value=p,
                             spearman_rho=rho))
            ax.set_title(f"{OP_TITLE[op]}\nPearson r = {r:.3f}  (n = {len(d)})", fontsize=9)
        ax.set(xlabel=xl, ylabel=yl)
    axes[0, 0].legend(fontsize=7)
    fig.suptitle("How our local measures track SSIM and focus baselines", x=0.01, ha="left", fontsize=11)
    fig.tight_layout()
    save(fig, out, "fig3_metric_correlations")
    return pd.DataFrame(rows)


def roc_points(y, score):
    from sklearn.metrics import roc_auc_score, roc_curve
    fpr, tpr, thr = roc_curve(y, score)
    auc = roc_auc_score(y, score)
    j = int(np.argmax(tpr - fpr))
    return fpr, tpr, thr, auc, j


def fig_roc(t, labels, out):
    lab = labels.copy()
    lab["y"] = (lab.label.str.lower() == "degraded").astype(int)
    d = t.merge(lab[["trial_id", "y"]], on="trial_id")
    rows = []
    fig, axes = plt.subplots(2, 2, figsize=(9, 8))
    colors = [BLUE, ORANGE, AQUA, "#eda100", "#6250d6"]
    for ax, op in zip(axes.flat, E.OPERATIONS):
        dd = d[d.op == op]
        ax.plot([0, 1], [0, 1], ":", color=INK2, lw=1)
        ax.set(title=f"{OP_TITLE[op]}  (n = {len(dd)})", xlabel="False-positive rate",
               ylabel="True-positive rate", xlim=(0, 1), ylim=(0, 1.02))
        if dd.y.nunique() < 2:
            ax.text(0.5, 0.5, "need both 'acceptable' and\n'degraded' labels here",
                    ha="center", va="center", color=INK2)
            continue
        for (name, (col, sign)), c in zip(DETECTORS[op].items(), colors):
            sub = dd[[col, "y"]].dropna()
            if sub.y.nunique() < 2:
                continue
            fpr, tpr, thr, auc, j = roc_points(sub.y, sign * sub[col])
            ax.plot(fpr, tpr, color=c, lw=2 if "ours" in name else 1.4,
                    ls="-" if "ours" in name else "--", label=f"{name}: AUC {auc:.3f}")
            ax.plot(fpr[j], tpr[j], "o", color=c, ms=6, mec="white")
            rows.append(dict(operation=op, detector=name, n=len(sub), positives=int(sub.y.sum()),
                             auc=auc, best_threshold_tau=float(sign * thr[j]) if np.isfinite(thr[j]) else np.nan,
                             tpr_at_tau=tpr[j], fpr_at_tau=fpr[j]))
        ax.legend(fontsize=7, loc="lower right")
    fig.suptitle("ROC of warning detectors vs visual labels (dot = Youden-optimal τ)",
                 x=0.01, ha="left", fontsize=11)
    fig.tight_layout()
    save(fig, out, "fig4_roc_curves")
    return pd.DataFrame(rows)


def fig_latency(lat, out):
    an = lat[lat.task == "analysis"]
    summ = an.groupby(["device", "resolution", "mode"]).ms.agg(
        median="median", p95=lambda s: s.quantile(0.95),
        under_100=lambda s: 100 * (s < 100).mean()).reset_index()
    devices = list(summ.device.unique())
    fig, ax = plt.subplots(figsize=(6.5, 3.6))
    labels, x = [], 0
    xs = []
    for dev in devices:
        for res in ["720p", "1080p"]:
            for mode, c in [("full", BLUE), ("half", AQUA)]:
                r = summ[(summ.device == dev) & (summ.resolution == res) & (summ["mode"] == mode)]
                if r.empty:
                    continue
                b = ax.bar(x, r["median"].iloc[0], 0.7, color=c,
                           label={"full": "Full-resolution analysis", "half": "Half-resolution (fast mode)"}[mode])
                ax.errorbar(x, r["median"].iloc[0], yerr=[[0], [r.p95.iloc[0] - r["median"].iloc[0]]],
                            color=INK2, capsize=3, lw=1)
                ax.bar_label(b, fmt="%.0f ms", fontsize=7, color=INK2, padding=2)
                xs.append(x)
                labels.append(f"{res}\n{dev}" if len(devices) > 1 else res)
                x += 1
            x += 0.4
    ax.axhline(100, color="#e34948", lw=1.2, ls="--")
    ax.text(x - 0.6, 102, "100 ms real-time budget", ha="right", va="bottom", fontsize=7, color=INK2)
    ax.set_xticks(xs, labels, fontsize=7)
    ax.set_ylabel("Median latency per frame (ms)  [bar to p95]")
    h, lab = ax.get_legend_handles_labels()
    uniq = dict(zip(lab, h))
    ax.legend(uniq.values(), uniq.keys(), fontsize=7, loc="upper left")
    ax.set_title("Localized degradation analysis latency", loc="left")
    fig.tight_layout()
    save(fig, out, "fig5_latency")
    return summ


def fig_failure_modes(t, out, tau):
    d = t[t.op == "brightness_contrast"].copy()
    d["warn"] = d.clip_new > tau
    by = d.groupby(["category", "step"]).warn.mean().unstack(0) * 100
    fig, axes = plt.subplots(1, 2, figsize=(9.5, 3.6))
    palette = [BLUE, ORANGE, AQUA, "#eda100", "#e87ba4", "#008300"]
    for (cat, c) in zip(by.columns, palette):
        axes[0].plot(by.index, by[cat], "-o", color=c, label=cat)
    axes[0].set(title=f"Clipping warnings (τ = {tau:.1%} new clipped pixels)",
                xlabel="Brightness/contrast step", ylabel="Trials flagged (%)", ylim=(-3, 103))
    axes[0].set_xticks(range(1, 7))
    axes[0].legend(fontsize=7)
    img = t.drop_duplicates("image")
    for (cat, c) in zip(sorted(img.category.unique()), palette):
        s = img[img.category == cat]
        axes[1].scatter(s.mean_luma, s.orig_clip_share * 100, color=c, s=28, label=cat,
                        edgecolors="white", linewidths=0.5)
    axes[1].set(title="Scene key vs pre-existing clipping", xlabel="Mean luminance (0-1)",
                ylabel="Already-clipped pixels in original (%)")
    fig.tight_layout()
    save(fig, out, "fig6_failure_modes")
    return by


def fig_example(img_path, out):
    img = E.read_rgb(img_path)
    edits = [("Brightness/contrast\nα=1.6, β=30", ops.brightness_contrast(img, 1.6, 30), "clipping", "bwr"),
             ("Unsharp mask\nσ=2, k=2", ops.unsharp_mask(img, 2, 2), "overshoot", "magma"),
             ("Gaussian blur\nσ=3", ops.gaussian_blur(img, 3), "grad_decay", "viridis")]
    fig, axes = plt.subplots(2, 4, figsize=(12, 4.6))
    axes[0, 0].imshow(img)
    axes[0, 0].set_title("Original")
    axes[1, 0].axis("off")
    for i, (title, proc, key, cmap) in enumerate(edits, start=1):
        r = M.analyze(img, proc)
        axes[0, i].imshow(proc)
        axes[0, i].set_title(title)
        m = r["maps"][key]
        if key == "clipping":
            im = axes[1, i].imshow(m, cmap=cmap, vmin=-1, vmax=1)
            sub = f"new clipping {r['clip_new']:.1%}"
        elif key == "overshoot":
            im = axes[1, i].imshow(m, cmap=cmap, vmin=0, vmax=3)
            sub = f"overshoot ratio {r['overshoot_ratio']:.2f}"
        else:
            im = axes[1, i].imshow(m, cmap=cmap, vmin=0, vmax=1)
            sub = f"gradient decay {r['grad_decay']:.2f}"
        axes[1, i].set_title(f"{key.replace('_', ' ')} map · {sub}\nSSIM {r['ssim']:.3f}", fontsize=8)
        fig.colorbar(im, ax=axes[1, i], fraction=0.035, pad=0.02)
    for ax in axes.flat:
        ax.set_xticks([])
        ax.set_yticks([])
        ax.grid(False)
    fig.tight_layout()
    save(fig, out, "fig7_example_heatmaps")


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default=str(E.RESULTS))
    ap.add_argument("--tau", type=float, default=0.01, help="clipping warning threshold")
    ap.add_argument("--example", default=None, help="image for the heatmap example figure")
    args = ap.parse_args()
    R = Path(args.results)
    figs, tabs = R / "figures", R / "tables"
    figs.mkdir(parents=True, exist_ok=True)
    tabs.mkdir(parents=True, exist_ok=True)

    t = pd.read_csv(R / "trials.csv")
    g = pd.read_csv(R / "geometric.csv")
    md = ["# PixelLab - results summary", "",
          f"Trials: **{len(t)}** ({(t.set == 'kodak').sum()} Kodak, {(t.set == 'edge').sum()} edge-case) "
          f"on {t.image.nunique()} images; {len(g)} geometric round-trip measurements.", ""]

    # 1. sensitivity
    fig_sensitivity(t, figs)
    sens = []
    for op in E.OPERATIONS:
        pcol, plabel = PRIMARY[op]
        scol = "geo_cycle_ssim" if op == "geometric_warp" else "ssim"
        d = t[t.op == op].groupby(["step", "params"]).agg(
            SSIM=(scol, "mean"), primary=(pcol, "mean"),
            tenengrad_ratio=("geo_tenengrad_ratio" if op == "geometric_warp" else "tenengrad_ratio", "mean"),
            lapvar_ratio=("lapvar_ratio", "mean")).reset_index()
        d.insert(0, "operation", op)
        d["primary_metric"] = plabel
        sens.append(d)
    sens = pd.concat(sens)
    sens.to_csv(tabs / "sensitivity.csv", index=False)
    md += ["## Sensitivity (means over all images)", "",
           md_table(sens[["operation", "step", "params", "SSIM", "primary_metric", "primary",
                          "tenengrad_ratio", "lapvar_ratio"]]), ""]

    # 2. interpolation
    summ = fig_interpolation(g, figs)
    it = g.groupby(["transform", "interp"]).agg(
        cycle_mse=("cycle_mse", "mean"), cycle_mse_sd=("cycle_mse", "std"),
        cycle_psnr=("cycle_psnr", "mean"), cycle_ssim=("cycle_ssim", "mean"),
        hf_loss=("hf_loss", "mean"), edge_attenuation=("edge_attenuation", "mean"),
        warp_ms=("warp_ms", "mean")).reset_index()
    it.to_csv(tabs / "interpolation.csv", index=False)
    # paired test: is bicubic drift lower than bilinear on the same trials?
    piv = g.pivot_table(index=["trial_id", "transform"], columns="interp", values="cycle_mse")
    tests = []
    for a, b in [("bicubic", "bilinear"), ("bilinear", "nearest"), ("bicubic", "nearest")]:
        w = stats.wilcoxon(piv[a], piv[b])
        tests.append(f"- {a} vs {b}: median MSE {piv[a].median():.2f} vs {piv[b].median():.2f}, "
                     f"{a} lower in {(piv[a] < piv[b]).mean():.0%} of round trips, "
                     f"Wilcoxon p = {w.pvalue:.2e}")
    md += ["## Interpolation (RQ2)", "", md_table(it), "", *tests, ""]

    # 3. correlations
    corr = fig_correlations(t, figs)
    corr.to_csv(tabs / "correlations.csv", index=False)
    md += ["## Metric correlations (RQ1)", "", md_table(corr), ""]

    # 4. ROC
    lab_path = R / "labels.csv"
    if lab_path.exists():
        labels = pd.read_csv(lab_path)
        roc = fig_roc(t, labels, figs)
        roc.to_csv(tabs / "roc_auc.csv", index=False)
        md += ["## Warning thresholds - ROC/AUC vs visual labels", "",
               f"{len(labels)} visually labelled trials "
               f"({(labels.label == 'degraded').sum()} degraded).", "", md_table(roc), ""]
        best = roc[roc.detector.str.contains("ours")]
        if not best.empty:
            tau_row = best[best.operation == "brightness_contrast"]
            if not tau_row.empty and np.isfinite(tau_row.best_threshold_tau.iloc[0]):
                args.tau = float(tau_row.best_threshold_tau.iloc[0])
    else:
        md += ["## Warning thresholds - ROC/AUC", "",
               "_No labels yet: open the app, go to **Label trials**, label ~120 trials, "
               "then re-run this script._", ""]

    # 5. latency
    lat_path = R / "latency.csv"
    if lat_path.exists():
        lsum = fig_latency(pd.read_csv(lat_path), figs)
        lsum.to_csv(tabs / "latency.csv", index=False)
        md += ["## Latency (RQ3)", "", md_table(lsum, 1), ""]
    else:
        md += ["## Latency (RQ3)", "", "_Run scripts/benchmark_latency.py first._", ""]

    # 6. failure modes
    by = fig_failure_modes(t, figs, args.tau)
    by.round(1).to_csv(tabs / "failure_modes.csv")
    md += [f"## Failure modes - clipping warnings at τ = {args.tau:.2%}", "",
           "Percentage of brightness/contrast trials flagged, by image category and step:", "",
           md_table(by.reset_index(), 1), ""]

    # 7. example
    ex = args.example
    if ex is None:
        cands = [i["path"] for i in E.list_images() if i["set"] == "kodak"]
        ex = cands[min(22, len(cands) - 1)] if cands else None
    if ex:
        fig_example(ex, figs)

    (R / "summary.md").write_text("\n".join(md))
    print(f"\nSummary written to {R / 'summary.md'}")


if __name__ == "__main__":
    main()
