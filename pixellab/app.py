"""PixelLab - interactive dashboard for quantifying photometric and geometric image degradation.

    streamlit run app.py
"""
from __future__ import annotations

import base64
import io
import json
import random
import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import streamlit.components.v1 as components

from pixellab_core import experiment as E
from pixellab_core import metrics as M
from pixellab_core import ops

st.set_page_config(page_title="PixelLab", page_icon="🔬", layout="wide",
                   initial_sidebar_state="expanded")

st.markdown("""
<style>
.block-container {padding-top: 1.6rem; padding-bottom: 2rem;}
div[data-testid="stMetric"] {background: rgba(127,127,127,0.07); border-radius: 10px;
    padding: 10px 14px; border: 1px solid rgba(127,127,127,0.18);}
div[data-testid="stMetricLabel"] p {font-size: 0.78rem;}
.pl-warn {border-left: 4px solid #e34948; background: rgba(227,73,72,0.08);
    padding: 8px 12px; border-radius: 6px; margin: 4px 0;}
.pl-ok {border-left: 4px solid #1baf7a; background: rgba(27,175,122,0.08);
    padding: 8px 12px; border-radius: 6px; margin: 4px 0;}
.pl-hero h1 {margin-bottom: 0;}
.pl-sub {opacity: 0.75; margin-top: -6px;}
</style>
""", unsafe_allow_html=True)

INTERP_COLOR = {"nearest": "#2a78d6", "bilinear": "#eb6834", "bicubic": "#1baf7a"}

MAP_INFO = {
    "SSIM loss (1 - SSIM)": ("ssim_loss", "Where structure changed (Wang et al. 2004)."),
    "Gradient overshoot (haloing)": ("overshoot_edges", "|∇I_edit| / |∇I_orig| far from 1 on edges: halos/ringing (high) or softening."),
    "Halo intensity": ("halo", "How far pixels overshoot the original local min/max: bright & dark halos."),
    "Clipping (red = highlights, blue = shadows)": ("clipping", "Pixels newly clipped to 255 or 0: lost dynamic range."),
    "Gradient-energy decay (detail loss)": ("grad_decay", "Local loss of gradient energy: detail removed by smoothing."),
}


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def sample_images() -> dict:
    out = {}
    for item in E.list_images():
        out[f"{item['set']}: {item['id']}"] = str(item["path"])
    if not out:
        from skimage import data
        for n in ["astronaut", "coffee", "chelsea", "rocket"]:
            out[f"sample: {n}"] = n
    return out


@st.cache_data(show_spinner=False)
def load_named(key: str) -> np.ndarray:
    if Path(key).exists():
        return E.read_rgb(key)
    from skimage import data
    img = getattr(data, key)()
    return img if img.ndim == 3 else cv2.cvtColor(img, cv2.COLOR_GRAY2RGB)


@st.cache_data(show_spinner=False)
def decode_upload(data: bytes) -> np.ndarray:
    arr = np.frombuffer(data, np.uint8)
    bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


def colorize(m: np.ndarray, key: str, shape) -> np.ndarray:
    h, w = shape[:2]
    if m.shape[:2] != (h, w):
        m = cv2.resize(m, (w, h), interpolation=cv2.INTER_NEAREST)
    if key == "clipping":
        rgb = np.zeros((h, w, 3), np.uint8)
        rgb[m > 0] = (235, 40, 40)
        rgb[m < 0] = (40, 110, 255)
        return rgb
    vmax = {"ssim_loss": 0.5, "overshoot_edges": 1.5, "halo": 0.15, "grad_decay": 1.0,
            "abs_error": 0.15}.get(key, max(float(m.max()), 1e-6))
    u8 = (np.clip(m / vmax, 0, 1) * 255).astype(np.uint8)
    return cv2.cvtColor(cv2.applyColorMap(u8, cv2.COLORMAP_INFERNO), cv2.COLOR_BGR2RGB)


def overlay(base: np.ndarray, heat: np.ndarray, key: str, alpha: float) -> np.ndarray:
    if key == "clipping":
        mask = heat.any(axis=2, keepdims=True)
        out = base.astype(np.float32)
        out = np.where(mask, (1 - alpha) * out + alpha * heat, out * (1 - 0.35 * alpha))
        return out.astype(np.uint8)
    dim = (base.astype(np.float32) * 0.55).astype(np.uint8)
    return cv2.addWeighted(dim, 1 - alpha, heat, alpha, 0)


def to_b64(img: np.ndarray, quality: int = 88) -> str:
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(img, cv2.COLOR_RGB2BGR),
                           [cv2.IMWRITE_JPEG_QUALITY, quality])
    return base64.b64encode(buf).decode()


def png_bytes(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
    return buf.tobytes()


def compare_slider(left: np.ndarray, right: np.ndarray, left_label="Original",
                   right_label="Edited", height: int = 520, key: str = "cmp"):
    """Drag-to-compare before/after viewer (fits the image inside a fixed-height frame)."""
    h, w = left.shape[:2]
    a, b = to_b64(left), to_b64(right)
    html = f"""
    <style>html,body{{margin:0;padding:0;overflow:hidden}}</style>
    <div id="wrap" style="width:100%;height:{height - 6}px;display:flex;justify-content:center;align-items:flex-start">
    <div id="{key}" style="position:relative;overflow:hidden;border-radius:10px;cursor:ew-resize;
         user-select:none;touch-action:none;background:#111">
      <img src="data:image/jpeg;base64,{b}" draggable="false" style="position:absolute;inset:0;width:100%;height:100%">
      <div class="clip" style="position:absolute;top:0;left:0;bottom:0;width:50%;overflow:hidden">
        <img src="data:image/jpeg;base64,{a}" draggable="false" style="position:absolute;top:0;left:0;height:100%">
      </div>
      <div class="bar" style="position:absolute;top:0;bottom:0;left:50%;width:2px;margin-left:-1px;background:#fff;
           box-shadow:0 0 6px rgba(0,0,0,.6)">
        <div style="position:absolute;top:50%;left:-15px;width:32px;height:32px;margin-top:-16px;
             border-radius:50%;background:#fff;color:#111;font:bold 15px sans-serif;display:flex;
             align-items:center;justify-content:center;box-shadow:0 1px 6px rgba(0,0,0,.5)">&#8646;</div>
      </div>
      <span style="position:absolute;left:10px;top:8px;color:#fff;font:600 12px sans-serif;
            background:rgba(0,0,0,.55);padding:3px 8px;border-radius:6px">{left_label}</span>
      <span style="position:absolute;right:10px;top:8px;color:#fff;font:600 12px sans-serif;
            background:rgba(0,0,0,.55);padding:3px 8px;border-radius:6px">{right_label}</span>
    </div></div>
    <script>
    (function(){{
      const R={h / w:.6f}, H={height - 6};
      const wrap=document.getElementById("wrap"), root=document.getElementById("{key}"),
            clip=root.querySelector(".clip"), bar=root.querySelector(".bar"), inner=clip.querySelector("img");
      function fit(){{ const W=Math.min(wrap.clientWidth, H/R);
        root.style.width=W+"px"; root.style.height=(W*R)+"px"; inner.style.width=W+"px"; }}
      function move(x){{ const r=root.getBoundingClientRect();
        const p=Math.min(Math.max((x-r.left)/r.width,0),1)*100;
        clip.style.width=p+"%"; bar.style.left=p+"%"; }}
      let drag=false;
      root.addEventListener("pointerdown",e=>{{drag=true;move(e.clientX);root.setPointerCapture(e.pointerId);}});
      root.addEventListener("pointermove",e=>{{if(drag)move(e.clientX);}});
      root.addEventListener("pointerup",()=>drag=false);
      window.addEventListener("resize",fit); fit();
    }})();
    </script>"""
    components.html(html, height=height)


def histogram_fig(img: np.ndarray, title: str) -> go.Figure:
    fig = go.Figure()
    for i, (name, col) in enumerate([("R", "#e34948"), ("G", "#1baf7a"), ("B", "#2a78d6")]):
        hst = cv2.calcHist([img], [i], None, [256], [0, 256]).ravel()
        fig.add_trace(go.Scatter(x=np.arange(256), y=hst / hst.sum(), name=name, mode="lines",
                                 line=dict(color=col, width=1.5),
                                 hovertemplate=f"{name} %{{x}}: %{{y:.2%}}<extra></extra>"))
    luma = cv2.calcHist([cv2.cvtColor(img, cv2.COLOR_RGB2GRAY)], [0], None, [256], [0, 256]).ravel()
    fig.add_trace(go.Scatter(x=np.arange(256), y=luma / luma.sum(), name="Luma", mode="lines",
                             fill="tozeroy", line=dict(color="rgba(120,120,120,0.9)", width=1),
                             fillcolor="rgba(120,120,120,0.18)",
                             hovertemplate="Luma %{x}: %{y:.2%}<extra></extra>"))
    hi, lo = M.clipped_pixels(img)
    fig.update_layout(
        title=dict(text=f"{title}  ·  clipped: {hi.mean():.1%} highlights, {lo.mean():.1%} shadows",
                   font=dict(size=13)),
        height=230, margin=dict(l=10, r=10, t=40, b=10), hovermode="x unified",
        legend=dict(orientation="h", y=-0.25), xaxis=dict(range=[0, 255]),
        yaxis=dict(tickformat=".1%"))
    return fig


def fmt_ms(ms: float) -> str:
    return f"{ms:.0f} ms"


# ---------------------------------------------------------------------------
# sidebar: image source + global settings
# ---------------------------------------------------------------------------
with st.sidebar:
    st.markdown("## 🔬 PixelLab")
    st.caption("Detect, localize and quantify image degradation in real time.")
    src = st.radio("Image source", ["Upload", "Dataset / samples"], horizontal=True, index=1)
    if src == "Upload":
        up = st.file_uploader("Upload a photo", type=["png", "jpg", "jpeg", "bmp", "tif", "tiff", "webp"])
        if up is None:
            st.info("Upload an image, or switch to Dataset / samples.")
            base_img, img_name = load_named(list(sample_images().values())[0]), list(sample_images())[0]
        else:
            base_img, img_name = decode_upload(up.getvalue()), up.name
    else:
        opts = sample_images()
        choice = st.selectbox("Image", list(opts))
        base_img, img_name = load_named(opts[choice]), choice

    max_side = st.select_slider("Working resolution (max side)", [512, 768, 1024, 1280, 1920],
                                value=1024)
    img = E.fit(base_img, max_side)
    fast = st.toggle("Fast analysis (half resolution)", value=False,
                     help="Runs the degradation analysis on a 2× downsampled copy. "
                          "Clipping is still measured at full resolution.")
    st.caption(f"Image: **{img.shape[1]}×{img.shape[0]}** px")
    st.divider()
    st.markdown("**Warning thresholds τ**")
    tau_clip = st.slider("New clipping >", 0.0, 0.10, 0.01, 0.005, format="%.3f")
    tau_over = st.slider("Gradient overshoot ratio >", 1.0, 3.0, 1.5, 0.05)
    tau_decay = st.slider("Gradient-energy decay >", 0.0, 1.0, 0.5, 0.05)
    tau_ssim = st.slider("SSIM <", 0.5, 1.0, 0.90, 0.01)

st.markdown('<div class="pl-hero"><h1>PixelLab</h1></div>', unsafe_allow_html=True)
st.markdown('<p class="pl-sub">An interactive framework for quantifying photometric and '
            'geometric image degradation</p>', unsafe_allow_html=True)

tab_edit, tab_geo, tab_sweep, tab_results, tab_label, tab_about = st.tabs(
    ["🎛️ Editor & degradation maps", "📐 Geometry & interpolation lab", "📈 Live sensitivity sweep",
     "📊 Experiment results", "🏷️ Label trials", "📘 Methods"])

# ---------------------------------------------------------------------------
# 1. Editor
# ---------------------------------------------------------------------------
with tab_edit:
    ctrl, view = st.columns([1, 3.2], gap="large")
    with ctrl:
        st.markdown("#### Edit pipeline")
        if st.button("↺ Reset all", width="stretch"):
            for k in ["alpha", "beta", "us_sigma", "us_k", "blur_sigma"]:
                st.session_state.pop(k, None)
        st.markdown("**① Point transform** · I′ = αI + β")
        alpha = st.slider("Contrast α", 0.3, 3.0, 1.0, 0.05, key="alpha")
        beta = st.slider("Brightness β", -120, 120, 0, 1, key="beta")
        st.markdown("**② Unsharp masking** · I + k(I − G_σ∗I)")
        us_sigma = st.slider("Radius σ", 0.0, 8.0, 0.0, 0.25, key="us_sigma")
        us_k = st.slider("Strength k", 0.0, 5.0, 1.0, 0.1, key="us_k")
        st.markdown("**③ Gaussian smoothing**")
        blur_sigma = st.slider("Blur σ", 0.0, 9.0, 0.0, 0.25, key="blur_sigma")
        st.divider()
        map_name = st.selectbox("Degradation heatmap", list(MAP_INFO))
        alpha_ov = st.slider("Heatmap opacity", 0.0, 1.0, 0.75, 0.05)

    t0 = time.perf_counter()
    edited = ops.brightness_contrast(img, alpha, beta)
    edited = ops.unsharp_mask(edited, us_sigma, us_k)
    edited = ops.gaussian_blur(edited, blur_sigma)
    edit_ms = (time.perf_counter() - t0) * 1000
    res = M.analyze_scaled(img, edited, 0.5) if fast else M.analyze(img, edited)
    key, desc = MAP_INFO[map_name]
    heat = colorize(res["maps"][key], key, img.shape)

    with view:
        frame_h = int(np.clip(560 * img.shape[0] / img.shape[1] / 0.667, 380, 620))
        v1, v2, v3 = st.tabs(["⇆ Before / after slider", "🔥 Degradation heatmap", "▦ Side by side"])
        with v1:
            compare_slider(img, edited, key="cmp_edit", height=frame_h)
        with v2:
            st.caption(f"**{map_name}** — {desc}")
            hc = st.columns([1, 6, 1])[1] if img.shape[0] > img.shape[1] else st.container()
            hc.image(overlay(edited, heat, key, alpha_ov), width="stretch")
        with v3:
            s1, s2, s3 = st.columns(3)
            s1.image(img, caption="Original", width="stretch")
            s2.image(edited, caption="Edited", width="stretch")
            s3.image(heat, caption=map_name, width="stretch")

        m = st.columns(5)
        m[0].metric("SSIM", f"{res['ssim']:.4f}", f"{res['ssim'] - 1:+.4f}", delta_color="normal")
        m[1].metric("PSNR", "∞" if not np.isfinite(res["psnr"]) else f"{res['psnr']:.1f} dB")
        m[2].metric("New clipping", f"{res['clip_new']:.2%}",
                    f"▲{res['clip_highlight']:.1%} ▼{res['clip_shadow']:.1%}", delta_color="off",
                    help="▲ highlights clipped to 255, ▼ shadows clipped to 0")
        m[3].metric("Gradient overshoot", f"{res['overshoot_ratio']:.3f}×",
                    f"{res['overshoot_ratio'] - 1:+.3f}", delta_color="inverse")
        m[4].metric("Halo on edges", f"{res['halo_edge_mean']:.2f}",
                    f"{res['halo_share']:.1%} of px", delta_color="off")
        m = st.columns(5)
        m[0].metric("Gradient-energy decay", f"{res['grad_decay']:+.3f}",
                    "no change" if abs(res["grad_decay"]) < 0.005 else
                    ("detail lost" if res["grad_decay"] > 0 else "detail amplified"), delta_color="off")
        m[1].metric("Tenengrad ratio", f"{res['tenengrad_ratio']:.3f}×")
        m[2].metric("Laplacian-var ratio", f"{res['lapvar_ratio']:.3f}×")
        m[3].metric("MSE", f"{res['mse']:.2f}")
        lat = res["latency_ms"]
        m[4].metric("Analysis latency", fmt_ms(lat),
                    "real-time ✓" if lat < 100 else "over 100 ms budget",
                    delta_color="normal" if lat < 100 else "inverse")

        warns = []
        if res["clip_new"] > tau_clip:
            warns.append(f"⚠️ **Dynamic-range loss** — {res['clip_new']:.1%} of pixels newly clipped "
                         f"({res['clip_highlight']:.1%} highlights, {res['clip_shadow']:.1%} shadows).")
        if res["overshoot_ratio"] > tau_over:
            warns.append(f"⚠️ **Haloing / ringing** — edge gradients amplified "
                         f"{res['overshoot_ratio']:.2f}× (τ = {tau_over}).")
        if res["grad_decay"] > tau_decay:
            warns.append(f"⚠️ **Detail loss** — {res['grad_decay']:.0%} of gradient energy removed.")
        if res["ssim"] < tau_ssim:
            warns.append(f"⚠️ **Structural change** — SSIM {res['ssim']:.3f} below {tau_ssim}.")
        if warns:
            for w_ in warns:
                st.markdown(f'<div class="pl-warn">{w_}</div>', unsafe_allow_html=True)
        else:
            st.markdown('<div class="pl-ok">✅ No degradation warnings at the current thresholds.</div>',
                        unsafe_allow_html=True)

        h1, h2 = st.columns(2)
        h1.plotly_chart(histogram_fig(img, "Original histogram"), width="stretch", key="h_o")
        h2.plotly_chart(histogram_fig(edited, "Edited histogram"), width="stretch", key="h_e")

        with st.expander("All degradation maps side by side"):
            cols = st.columns(len(MAP_INFO))
            for col, (nm, (k_, _)) in zip(cols, MAP_INFO.items()):
                col.image(colorize(res["maps"][k_], k_, img.shape), caption=nm, width="stretch")

        report = {k: (None if isinstance(v, float) and not np.isfinite(v) else v)
                  for k, v in res.items() if k != "maps"}
        report.update(image=img_name, width=img.shape[1], height=img.shape[0],
                      params=dict(alpha=alpha, beta=beta, unsharp_sigma=us_sigma, unsharp_k=us_k,
                                  blur_sigma=blur_sigma), edit_ms=edit_ms, warnings=warns)
        d1, d2, d3 = st.columns(3)
        d1.download_button("⬇ Edited image (PNG)", png_bytes(edited), "pixellab_edited.png",
                           "image/png", width="stretch")
        d2.download_button("⬇ Heatmap overlay (PNG)", png_bytes(overlay(edited, heat, key, alpha_ov)),
                           f"pixellab_{key}.png", "image/png", width="stretch")
        d3.download_button("⬇ Metrics report (JSON)", json.dumps(report, indent=2, default=float),
                           "pixellab_report.json", "application/json", width="stretch")

# ---------------------------------------------------------------------------
# 2. Geometry lab
# ---------------------------------------------------------------------------
with tab_geo:
    gc, gv = st.columns([1, 3.2], gap="large")
    with gc:
        st.markdown("#### Transformation")
        kind = st.radio("Model", ["Affine (2×3)", "Homography (3×3)"], horizontal=True)
        angle = st.slider("Rotation (°)", -90.0, 90.0, 15.0, 0.5)
        scale = st.slider("Scale", 0.3, 2.0, 0.85, 0.01)
        if kind.startswith("Affine"):
            shear = st.slider("Shear", -0.5, 0.5, 0.0, 0.01)
            tx = st.slider("Translate x (px)", -200, 200, 0)
            ty = st.slider("Translate y (px)", -200, 200, 0)
            Mx = ops.affine_matrix(img.shape, angle, scale, tx, ty, shear)
        else:
            tilt_x = st.slider("Keystone tilt x", -0.4, 0.4, 0.12, 0.01)
            tilt_y = st.slider("Keystone tilt y", -0.4, 0.4, 0.06, 0.01)
            Mx = ops.homography_matrix(img.shape, angle, scale, tilt_x, tilt_y)
        show_interp = st.radio("Show interpolation", list(ops.INTERPOLATIONS), index=1, horizontal=True)
        zoom = st.slider("Zoom crop (×)", 2, 12, 6)

    H3 = ops.as_3x3(Mx)
    rows_tex = r" \\ ".join(" & ".join(f"{v:.4f}" for v in row) for row in (Mx if Mx.shape == (2, 3) else H3))
    mask = ops.valid_roundtrip_mask(img.shape, Mx)
    results, fwds, backs = {}, {}, {}
    for interp in ops.INTERPOLATIONS:
        t0 = time.perf_counter()
        fwd = ops.warp(img, Mx, interp)
        warp_ms = (time.perf_counter() - t0) * 1000
        back = ops.warp(fwd, ops.invert(Mx), interp)
        r = M.analyze_roundtrip(img, back, mask)
        r["warp_ms"] = warp_ms
        results[interp], fwds[interp], backs[interp] = r, fwd, back

    with gv:
        left, right = st.columns([1.15, 1])
        with left:
            st.markdown("**Transformation matrix** " + ("(x′ = A·[x, y, 1]ᵀ)" if Mx.shape == (2, 3)
                                                        else "(x′ ∼ H·x, homogeneous)"))
            st.latex(r"\begin{bmatrix}" + rows_tex + r"\end{bmatrix}")
            if Mx.shape == (3, 3):
                st.caption(f"det(H) = {np.linalg.det(H3):.4f} · perspective terms h₃₁ = {H3[2,0]:.2e}, "
                           f"h₃₂ = {H3[2,1]:.2e}")
            else:
                st.caption(f"det(A₂ₓ₂) = {np.linalg.det(Mx[:, :2]):.4f} (area scale)")
        with right:
            tbl = pd.DataFrame({i: {"Cycle MSE ↓": r["cycle_mse"], "PSNR (dB) ↑": r["cycle_psnr"],
                                    "SSIM ↑": r["cycle_ssim"], "Edge attenuation ↓": r["edge_attenuation"],
                                    "HF energy loss": r["hf_loss"], "Warp time (ms)": r["warp_ms"]}
                                for i, r in results.items()})
            st.markdown(f"**Round trip T⁻¹(T(I))** · valid area {mask.mean():.0%}")
            st.dataframe(tbl.style.format("{:.4f}").highlight_min(
                axis=1, subset=pd.IndexSlice[["Cycle MSE ↓", "Edge attenuation ↓"], :], color="#1baf7a55")
                .highlight_max(axis=1, subset=pd.IndexSlice[["PSNR (dB) ↑", "SSIM ↑"], :], color="#1baf7a55"),
                width="stretch")

        a, b, c = st.columns(3)
        a.image(img, caption="Original I", width="stretch")
        b.image(fwds[show_interp], caption=f"Warped T(I) · {show_interp}", width="stretch")
        err = colorize(results[show_interp]["maps"]["abs_error"], "abs_error", img.shape)
        c.image(err, caption=f"|I − T⁻¹(T(I))| error map · {show_interp}", width="stretch")

        st.markdown(f"**Interpolation close-up** — centre crop of the round trip, enlarged {zoom}× "
                    "(nearest-neighbour upscaling so you see the real pixels)")
        h, w = img.shape[:2]
        cs = max(16, min(h, w) // (zoom * 2))
        y0, x0 = h // 2 - cs // 2, w // 2 - cs // 2
        crops = [("Original", img)] + [(i, backs[i]) for i in ops.INTERPOLATIONS]
        cols = st.columns(4)
        for col, (name, im_) in zip(cols, crops):
            crop = im_[y0:y0 + cs, x0:x0 + cs]
            big = cv2.resize(crop, (cs * zoom, cs * zoom), interpolation=cv2.INTER_NEAREST)
            sub = "" if name == "Original" else f" · MSE {results[name]['cycle_mse']:.1f}"
            col.image(big, caption=name + sub, width="stretch")

        fig = go.Figure()
        for metric, nm in [("cycle_mse", "Cycle-drift MSE")]:
            fig.add_trace(go.Bar(x=list(results), y=[results[i][metric] for i in results],
                                 marker_color=[INTERP_COLOR[i] for i in results],
                                 text=[f"{results[i][metric]:.2f}" for i in results], textposition="outside",
                                 hovertemplate="%{x}: %{y:.3f}<extra></extra>"))
        fig.update_layout(title="Cycle-drift MSE by interpolation", height=300, showlegend=False,
                          margin=dict(l=10, r=10, t=40, b=10), yaxis_title="MSE (8-bit units²)")
        g1, g2 = st.columns(2)
        g1.plotly_chart(fig, width="stretch", key="geo_bar")
        fig2 = go.Figure()
        for i in results:
            fig2.add_trace(go.Bar(name=i, x=["Edge attenuation", "HF energy loss"],
                                  y=[results[i]["edge_attenuation"], results[i]["hf_loss"]],
                                  marker_color=INTERP_COLOR[i]))
        fig2.update_layout(title="Edge & high-frequency loss", barmode="group", height=300,
                           margin=dict(l=10, r=10, t=40, b=10), legend=dict(orientation="h", y=-0.2))
        g2.plotly_chart(fig2, width="stretch", key="geo_bar2")

# ---------------------------------------------------------------------------
# 3. Live sweep
# ---------------------------------------------------------------------------
with tab_sweep:
    st.markdown("#### Live sensitivity sweep on the current image")
    st.caption("Runs the 6 experimental parameter steps of one operation and plots every measure, "
               "exactly as the batch experiment does.")
    op = st.selectbox("Operation", E.OPERATIONS, format_func=lambda o: o.replace("_", " ").title())
    if st.button("▶ Run sweep", type="primary"):
        rows, thumbs = [], []
        prog = st.progress(0.0)
        for i, p in enumerate(E.STEPS[op], start=1):
            if op == "geometric_warp":
                mats = E.geometric_matrices(img.shape, p)
                for kd, Mx_ in mats.items():
                    msk = ops.valid_roundtrip_mask(img.shape, Mx_)
                    for interp in ops.INTERPOLATIONS:
                        back = ops.roundtrip(img, Mx_, interp)[1]
                        r = M.analyze_roundtrip(img, back, msk)
                        rows.append(dict(step=i, params=E.describe(op, p), series=f"{interp} · {kd}",
                                         **{k: v for k, v in r.items() if k != "maps"}))
                        if kd == "homography" and interp == "bilinear":
                            thumbs.append((E.describe(op, p), back))
            else:
                proc = E.apply(img, op, p)
                r = M.analyze(img, proc, with_maps=False)
                rows.append(dict(step=i, params=E.describe(op, p), series="image", **r))
                thumbs.append((E.describe(op, p), proc))
            prog.progress(i / 6)
        st.session_state["sweep"] = (op, pd.DataFrame(rows), thumbs)
    if "sweep" in st.session_state and st.session_state["sweep"][0] == op:
        _, df, thumbs = st.session_state["sweep"]
        cols = st.columns(6)
        for col, (cap, im_) in zip(cols, thumbs):
            col.image(E.fit(im_, 320), caption=cap, width="stretch")
        if op == "geometric_warp":
            measures = ["cycle_mse", "cycle_psnr", "cycle_ssim", "edge_attenuation", "hf_loss", "tenengrad_ratio"]
        else:
            measures = ["ssim", "psnr", "clip_new", "overshoot_ratio", "halo_edge_mean",
                        "grad_decay", "tenengrad_ratio", "lapvar_ratio"]
        pick = st.multiselect("Measures", measures, default=measures[:4])
        cc = st.columns(2)
        for j, ms in enumerate(pick):
            fig = go.Figure()
            for si, (series, d) in enumerate(df.groupby("series", sort=False)):
                interp = series.split(" · ")[0]
                fig.add_trace(go.Scatter(x=d.step, y=d[ms], name=series, mode="lines+markers",
                                         line=dict(color=INTERP_COLOR.get(interp, "#2a78d6"),
                                                   dash="dash" if "homography" in series else "solid"),
                                         customdata=d.params,
                                         hovertemplate="step %{x} (%{customdata})<br>%{y:.4f}<extra>" + series + "</extra>"))
            fig.update_layout(title=ms, height=280, margin=dict(l=10, r=10, t=40, b=10),
                              xaxis=dict(title="step", dtick=1),
                              showlegend=op == "geometric_warp", legend=dict(font=dict(size=9)))
            cc[j % 2].plotly_chart(fig, width="stretch", key=f"sw_{ms}")
        st.download_button("⬇ Sweep data (CSV)", df.to_csv(index=False), f"sweep_{op}.csv", "text/csv")

# ---------------------------------------------------------------------------
# 4. Results
# ---------------------------------------------------------------------------
with tab_results:
    R = E.RESULTS
    if not (R / "trials.csv").exists():
        st.info("No experiment results yet. In a terminal run:\n\n"
                "```\npython scripts/run_experiments.py\npython scripts/benchmark_latency.py\n"
                "python scripts/make_figures.py\n```")
    else:
        t = pd.read_csv(R / "trials.csv")
        g = pd.read_csv(R / "geometric.csv") if (R / "geometric.csv").exists() else pd.DataFrame()
        k1, k2, k3, k4 = st.columns(4)
        k1.metric("Trials", len(t))
        k2.metric("Images", t.image.nunique(), f"{(t.drop_duplicates('image').set == 'edge').sum()} edge cases",
                  delta_color="off")
        k3.metric("Geometric round trips", len(g))
        labs = pd.read_csv(R / "labels.csv") if (R / "labels.csv").exists() else pd.DataFrame()
        k4.metric("Visually labelled trials", len(labs))
        figs = sorted((R / "figures").glob("*.png")) if (R / "figures").exists() else []
        sub_fig, sub_tab, sub_explore = st.tabs(["Figures", "Summary", "Explore trials"])
        with sub_fig:
            if not figs:
                st.info("Run `python scripts/make_figures.py` to create the figures.")
            for f in figs:
                st.markdown(f"**{f.stem.replace('_', ' ')}**")
                st.image(str(f), width="stretch")
        with sub_tab:
            if (R / "summary.md").exists():
                st.markdown((R / "summary.md").read_text())
        with sub_explore:
            num = [c for c in t.columns if pd.api.types.is_numeric_dtype(t[c]) and c not in ("step", "width", "height")]
            e1, e2, e3 = st.columns(3)
            opf = e1.multiselect("Operations", E.OPERATIONS, default=E.OPERATIONS)
            xcol = e2.selectbox("x", num, index=num.index("grad_decay") if "grad_decay" in num else 0)
            ycol = e3.selectbox("y", num, index=num.index("ssim") if "ssim" in num else 1)
            d = t[t.op.isin(opf)]
            fig = go.Figure()
            pal = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100"]
            for c_, o in zip(pal, E.OPERATIONS):
                dd = d[d.op == o]
                if dd.empty:
                    continue
                fig.add_trace(go.Scatter(x=dd[xcol], y=dd[ycol], mode="markers", name=o,
                                         marker=dict(color=c_, size=7, line=dict(color="white", width=0.5)),
                                         text=dd.trial_id, hovertemplate="%{text}<br>x=%{x:.4f}<br>y=%{y:.4f}<extra></extra>"))
            if len(d) > 2:
                r_ = d[[xcol, ycol]].corr().iloc[0, 1]
                fig.update_layout(title=f"Pearson r = {r_:.3f}  (n = {len(d)})")
            fig.update_layout(height=480, xaxis_title=xcol, yaxis_title=ycol,
                              margin=dict(l=10, r=10, t=40, b=10))
            st.plotly_chart(fig, width="stretch", key="explore")
            st.dataframe(d, width="stretch", height=300)

# ---------------------------------------------------------------------------
# 5. Labelling
# ---------------------------------------------------------------------------
with tab_label:
    st.markdown("#### Visual labels for ROC/AUC")
    st.caption("Look at each pair and decide whether the edit is **acceptable** or visibly **degraded**. "
               "Labels are saved to `results/labels.csv` and used by `make_figures.py` to compute "
               "ROC curves, AUC and the best warning threshold τ for every detector.")
    items = E.list_images()
    lab_path = E.RESULTS / "labels.csv"
    if not items:
        st.warning("No dataset images found in data/kodak or data/edge_cases.")
    else:
        if lab_path.exists():
            labels = pd.read_csv(lab_path)
        else:
            labels = pd.DataFrame(columns=["trial_id", "label", "timestamp"])
        done = set(labels.trial_id)
        n_target = st.number_input("Target number of labels", 40, 816, 120, 10)
        if "label_queue" not in st.session_state:
            rng = random.Random(7)
            all_ids = [f"{i['id']}|{op}|{s}" for i in items for op in E.OPERATIONS for s in range(1, 7)]
            rng.shuffle(all_ids)
            # balance: interleave operations so a short labelling session still covers all four
            by_op = {op: [x for x in all_ids if x.split("|")[1] == op] for op in E.OPERATIONS}
            q = [x for grp in zip(*by_op.values()) for x in grp]
            st.session_state["label_queue"] = q
        queue = [q for q in st.session_state["label_queue"] if q not in done]
        st.progress(min(len(done) / n_target, 1.0), text=f"{len(done)} / {n_target} labelled")
        if not queue:
            st.success("Every trial is labelled!")
        else:
            tid = queue[0]
            im_id, op_, step_ = tid.split("|")
            item = next(i for i in items if i["id"] == im_id)
            orig = E.load_image(item)
            p_ = E.STEPS[op_][int(step_) - 1]
            proc = E.apply(orig, op_, p_)
            st.markdown(f"**Trial** `{tid}` — {op_.replace('_', ' ')}  ({E.describe(op_, p_)})")
            cA, cB = st.columns(2)
            cA.image(orig, caption="Original", width="stretch")
            cB.image(proc, caption="Edited" + (" (round trip T⁻¹(T(I)), bilinear homography)"
                                               if op_ == "geometric_warp" else ""), width="stretch")

            def save_label(lbl):
                new = pd.DataFrame([dict(trial_id=tid, label=lbl, timestamp=datetime.now().isoformat())])
                E.RESULTS.mkdir(parents=True, exist_ok=True)
                pd.concat([labels, new], ignore_index=True).to_csv(lab_path, index=False)

            b1, b2, b3, b4 = st.columns(4)
            if b1.button("✅ Acceptable", width="stretch", type="primary"):
                save_label("acceptable"); st.rerun()
            if b2.button("❌ Degraded", width="stretch"):
                save_label("degraded"); st.rerun()
            if b3.button("⏭ Skip", width="stretch"):
                st.session_state["label_queue"].remove(tid)
                st.session_state["label_queue"].append(tid); st.rerun()
            if b4.button("↶ Undo last", width="stretch", disabled=labels.empty):
                labels.iloc[:-1].to_csv(lab_path, index=False); st.rerun()
        if not labels.empty:
            with st.expander(f"Labels so far ({len(labels)})"):
                lb = labels.copy()
                lb["op"] = lb.trial_id.str.split("|").str[1]
                st.dataframe(lb.groupby(["op", "label"]).size().unstack(fill_value=0), width="stretch")

# ---------------------------------------------------------------------------
# 6. Methods
# ---------------------------------------------------------------------------
with tab_about:
    st.markdown("### Methods implemented")
    c1, c2 = st.columns(2)
    with c1:
        st.markdown("**Point transformation**")
        st.latex(r"I'(x) = \alpha\, I(x) + \beta,\qquad \text{clip}_{[0,255]}")
        st.markdown("Dynamic-range loss = share of pixels clipped in I′ but not in I.")
        st.markdown("**Unsharp masking & haloing**")
        st.latex(r"I_{sharp} = I + k\,(I - G_\sigma * I)")
        st.latex(r"R(x) = \frac{\overline{|\nabla I_{sharp}|}(x)}{\overline{|\nabla I_{orig}|}(x)}"
                 r"\quad\text{(Sobel, 7×7 local mean, edge pixels)}")
        st.markdown("Halo intensity: overshoot beyond the original 5×5 local max/min.")
        st.markdown("**Detail loss from smoothing**")
        st.latex(r"D(x) = 1 - \frac{\overline{|\nabla I_{blur}|^2}(x)}{\overline{|\nabla I_{orig}|^2}(x)}")
    with c2:
        st.markdown("**Geometric transformations**")
        st.latex(r"\mathbf{x}' = A\begin{bmatrix}\mathbf{x}\\1\end{bmatrix},\; A\in\mathbb{R}^{2\times3}"
                 r"\qquad \mathbf{x}' \sim H\mathbf{x},\; H\in\mathbb{R}^{3\times3}")
        st.latex(r"\text{cycle drift} = \mathrm{MSE}\big(I,\;T^{-1}(T(I))\big)\ \text{on valid pixels}")
        st.markdown("Interpolation: nearest-neighbour, bilinear, bicubic. Edge attenuation = "
                    "1 − mean edge gradient ratio; HF loss = drop in spectral energy above 0.25 × Nyquist.")
        st.markdown("**Baselines**")
        st.latex(r"\text{Tenengrad} = \tfrac{1}{N}\textstyle\sum (G_x^2 + G_y^2)\qquad "
                 r"\text{LapVar} = \mathrm{Var}(\nabla^2 I)")
        st.latex(r"\mathrm{SSIM}(x,y)=\frac{(2\mu_x\mu_y+C_1)(2\sigma_{xy}+C_2)}"
                 r"{(\mu_x^2+\mu_y^2+C_1)(\sigma_x^2+\sigma_y^2+C_2)}")
    st.markdown("**References** — Hartley & Zisserman (2003); Szeliski (2022); "
                "Wang, Bovik, Sheikh & Simoncelli (2004); Krotkov (1988).")
