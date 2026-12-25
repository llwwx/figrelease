"""Generate publication-quality figures (800 dpi PNG + EPS) and live dashboard SVGs
from benchmarks/results/ablation.json and benchmarks/results/perf.json.

Uses the shared palette from docs/style.md and src/figrelease/report.py.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from figrelease.audit import audit  # noqa: E402
from figrelease.report import FAIL, INK, PANEL, PASS, RULE, SLOT, dashboard_svg  # noqa: E402

OUT = ROOT / "docs" / "figures"

STYLE = {
    "font.family": "DejaVu Sans",
    "font.size": 8,
    "axes.edgecolor": INK,
    "axes.linewidth": 0.8,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "xtick.color": INK,
    "ytick.color": INK,
    "text.color": INK,
}


def make_dashboards():
    for name, strict in (("healthy", True), ("broken", False)):
        rep = audit(
            [str(ROOT / "examples" / name / "figures")],
            tex=str(ROOT / "examples" / name / "manuscript.tex"),
            strict=strict,
        )
        (OUT / f"dashboard_{name}.svg").write_text(dashboard_svg(rep), encoding="utf-8")


def make_ablation_figure():
    data = json.loads((ROOT / "benchmarks/results/ablation.json").read_text(encoding="utf-8"))
    tbl = data["table"]
    attrib = data["attribution"]

    rows = [
        ("Full model", "Full model"),
        ("w/o Time", "M3 without time"),
        ("All-ink layout only", "M3 layout -> all-ink only"),
        ("w/o Text", "M3 without text"),
        ("Global hue only", "M3 colour -> global hue only"),
        ("w/o Layout", "M3 without layout"),
        ("w/o Colour", "M3 without colour"),
        ("mtime only", "M3 drift -> mtime only"),
        ("File existence only", "M3 drift -> file existence only"),
    ]
    labels = [r[0] for r in rows]
    f1_m = [tbl[r[1]]["drift"]["f1"]["mean"] for r in rows]
    f1_s = [tbl[r[1]]["drift"]["f1"]["std"] for r in rows]
    cp_m = [tbl[r[1]]["clean_pass"]["mean"] for r in rows]

    plt.rcParams.update(STYLE)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.16, 3.6), gridspec_kw={"width_ratios": [1.05, 1.15]})

    # Panel (a): Drift F1 and Clean Pass
    y = np.arange(len(labels))
    h = 0.36
    bars_f1 = ax1.barh(y - h / 2, f1_m, height=h, xerr=f1_s, color=SLOT, ecolor=INK, capsize=2, label="Drift F1")
    ax1.barh(y + h / 2, cp_m, height=h, color="#4da097", label="Clean pass rate")
    bars_f1[0].set_color(INK)
    bars_f1[7].set_color(FAIL)
    ax1.set_yticks(y)
    ax1.set_yticklabels(labels, fontsize=7)
    ax1.invert_yaxis()
    ax1.set_xlim(0, 1.18)
    ax1.set_xlabel("Score (mean ± std across 3 seeds, n = 960)")
    ax1.set_title("(a) Ablation on 960-bundle benchmark", loc="left", fontsize=8.5, fontweight="bold", pad=16)
    ax1.grid(axis="x", color=RULE, linewidth=0.5, linestyle="--")
    ax1.set_axisbelow(True)
    for yi, (v, s) in enumerate(zip(f1_m, f1_s)):
        ax1.text(v + s + 0.025, yi - h / 2, f"{v:.3f}", va="center", fontsize=6.5, color=INK)
    ax1.legend(loc="lower left", bbox_to_anchor=(0.0, 1.0), ncol=2, frameon=False, fontsize=6.8)

    # Panel (b): Mutation x Signal recall heatmap
    muts = sorted(attrib.keys())
    sigs = ["aspect", "layout", "text", "colour", "time", "detected"]
    sig_labels = ["Aspect", "Layout", "Text", "Colour", "Time", "Full"]
    mat = np.zeros((len(muts), len(sigs)))
    for i, m in enumerate(muts):
        n = attrib[m]["n"]
        for j, s in enumerate(sigs):
            mat[i, j] = attrib[m][s] / n

    im = ax2.imshow(mat, aspect="auto", cmap="YlGnBu", vmin=0.0, vmax=1.0)
    ax2.set_xticks(np.arange(len(sigs)))
    ax2.set_xticklabels(sig_labels, fontsize=7)
    ax2.set_yticks(np.arange(len(muts)))
    ax2.set_yticklabels(muts, fontsize=6.5)
    ax2.axvline(4.5, color="#ffffff", linewidth=1.8)
    for i in range(len(muts)):
        for j in range(len(sigs)):
            val = mat[i, j]
            if val > 0:
                ax2.text(
                    j,
                    i,
                    f"{int(round(val * 100))}",
                    ha="center",
                    va="center",
                    fontsize=5.8,
                    color="#ffffff" if val >= 0.55 else INK,
                )
    ax2.set_title("(b) Signal attribution by mutation (%)", loc="left", fontsize=8.5, fontweight="bold")
    cbar = fig.colorbar(im, ax=ax2, fraction=0.04, pad=0.03)
    cbar.ax.tick_params(labelsize=6.5)
    cbar.set_label("Recall", fontsize=7)

    fig.tight_layout(w_pad=1.6)
    exts = ("png", "eps") if EXPORT_EPS else ("png",)
    for ext in exts:
        fig.savefig(OUT / f"Fig1_ablation.{ext}", dpi=800 if ext == "png" else 300)
    plt.close(fig)


def make_perf_figure():
    perf = json.loads((ROOT / "benchmarks/results/perf.json").read_text(encoding="utf-8"))
    cases = {r["case"]: r for r in perf["cases"]}
    c960 = perf.get("corpus_960")
    big = perf["large_png_memory"]

    plt.rcParams.update(STYLE)
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.16, 2.75))

    # Panel (a): Runtime speedup across workloads
    w_names = ["Healthy\n(4 figs)", "Broken\n(6 figs)", "mpl\n(seed0)", "draw.io\n(seed0)", "ai\n(seed0)"]
    ref_t = [
        cases["examples/healthy"]["ref_s"],
        cases["examples/broken"]["ref_s"],
        cases["seed0/mpl_00_clean-a"]["ref_s"],
        cases["seed0/drawio_00_clean-a"]["ref_s"],
        cases["seed0/ai_00_clean-a"]["ref_s"],
    ]
    v2_t = [
        cases["examples/healthy"]["v2_s"],
        cases["examples/broken"]["v2_s"],
        cases["seed0/mpl_00_clean-a"]["v2_s"],
        cases["seed0/drawio_00_clean-a"]["v2_s"],
        cases["seed0/ai_00_clean-a"]["v2_s"],
    ]
    if c960:
        w_names.append("960-bundle\n(CPU / 100)")
        ref_t.append(c960["ref_parse_s"] / 100.0)
        v2_t.append(c960["v2_parse_s"] / 100.0)
    x = np.arange(len(w_names))
    w = 0.36
    ax1.bar(x - w / 2, ref_t, width=w, color="#9ba2b0", label="v1 reference")
    ax1.bar(x + w / 2, v2_t, width=w, color=SLOT, label="v2 streaming")
    ax1.set_yscale("log")
    ax1.set_xticks(x)
    ax1.set_xticklabels(w_names, fontsize=6.5)
    ax1.set_ylabel("Parse & audit time (s, log scale)")
    ax1.set_title("(a) Wall / CPU latency (0/16,320 mismatches)", loc="left", fontsize=8.2, fontweight="bold")
    ax1.grid(axis="y", color=RULE, linewidth=0.5, linestyle="--")
    ax1.set_axisbelow(True)
    for i, (r, v) in enumerate(zip(ref_t, v2_t)):
        ax1.text(
            i, max(r, v) * 1.22, f"{r / v:.1f}x", ha="center", va="bottom", fontsize=6.8, fontweight="bold", color=PASS
        )
    ax1.set_ylim(0.03, 55)
    ax1.legend(loc="upper center", frameon=True, facecolor=PANEL, edgecolor=RULE, fontsize=6.5)

    # Panel (b): Peak traced memory (MB, log scale)
    m_names = ["Fig2.png\n4296×1440", "ai\nbundle", "mpl\nbundle", "draw.io\nbundle", "rs\nbundle"]
    m_ref = [
        big["ref_peak_mb"],
        cases["seed0/ai_00_clean-a"]["ref_peak_mb"],
        cases["seed0/mpl_00_clean-a"]["ref_peak_mb"],
        cases["seed0/drawio_00_clean-a"]["ref_peak_mb"],
        cases["seed0/rs_00_clean-a"]["ref_peak_mb"],
    ]
    m_v2 = [
        big["v2_peak_mb"],
        cases["seed0/ai_00_clean-a"]["v2_peak_mb"],
        cases["seed0/mpl_00_clean-a"]["v2_peak_mb"],
        cases["seed0/drawio_00_clean-a"]["v2_peak_mb"],
        cases["seed0/rs_00_clean-a"]["v2_peak_mb"],
    ]
    xm = np.arange(len(m_names))
    ax2.bar(xm - w / 2, m_ref, width=w, color="#e0ae52", label="v1 reference")
    ax2.bar(xm + w / 2, m_v2, width=w, color=PASS, label="v2 streaming")
    ax2.set_yscale("log")
    ax2.set_xticks(xm)
    ax2.set_xticklabels(m_names, fontsize=6.8)
    ax2.set_ylabel("Peak traced memory (MB, log scale)")
    ax2.set_title("(b) Streaming O(width) memory footprint", loc="left", fontsize=8.2, fontweight="bold")
    ax2.grid(axis="y", color=RULE, linewidth=0.5, linestyle="--")
    ax2.set_axisbelow(True)
    for i, (r, v) in enumerate(zip(m_ref, m_v2)):
        ax2.text(
            i, max(r, v) * 1.25, f"{r / v:.0f}x", ha="center", va="bottom", fontsize=6.8, fontweight="bold", color=PASS
        )
    ax2.set_ylim(0.5, 1600)
    ax2.legend(loc="upper right", frameon=True, facecolor=PANEL, edgecolor=RULE, fontsize=6.5)

    fig.tight_layout(w_pad=1.6)
    exts = ("png", "eps") if EXPORT_EPS else ("png",)
    for ext in exts:
        fig.savefig(OUT / f"Fig2_perf.{ext}", dpi=800 if ext == "png" else 300)
    plt.close(fig)


EXPORT_EPS = False


def main(argv=None):
    global EXPORT_EPS
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--eps", action="store_true", help="Also export vector EPS versions of Figs 1-2")
    args = ap.parse_args(argv)
    EXPORT_EPS = args.eps
    OUT.mkdir(parents=True, exist_ok=True)
    make_dashboards()
    make_ablation_figure()
    make_perf_figure()
    print("Generated figures in", OUT)
    for p in sorted(OUT.iterdir()):
        print(f"  {p.name:28s} {p.stat().st_size / 1024:7.1f} KB")


if __name__ == "__main__":
    main()
