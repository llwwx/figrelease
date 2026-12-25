"""Generate the defect-injection benchmark corpus (development-side: matplotlib, numpy, Pillow).

Layout: benchmarks/_data/seed<S>/<family>_<base>_<variant>/{figures/*, manuscript.tex, label.json}

Families
  mpl     Matplotlib scientific charts (line / scatter / bar, 1-2 panels)
  drawio  draw.io architecture diagrams (.drawio source + rendered exports)
  ai      Illustrator-style composites (.ai = PDF-compatible master, EPS + LZW TIFF exports)
  rs      remote-sensing / vision multi-panel arrays (imshow grids, (a)(b) tags)

Variants per base figure
  clean x2   timelines: same session | git checkout | one export touched later (sync/optimiser)
  drift x4   one format (or none) re-exported after a content change
  pseudo     the vector export is a bitmap wrapped in EPS/PDF/SVG
  lowdpi     the manuscript stretches the figure to \\textwidth
  slot       a source / vector / raster file is missing, or the .tex cites a missing figure
  tex        width and height forced to a wrong ratio
"""

from __future__ import annotations

import argparse
import json
import os
import random
import shutil
import sys
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, "_data")

PALETTE = ["#b8323a", "#36507a", "#2a8c82", "#d99a2b", "#7a4e9c", "#4f8f3a", "#c2185b", "#1f78b4"]
WORDS = [
    "Encoder",
    "Decoder",
    "Fusion",
    "Attention",
    "Backbone",
    "Spectral",
    "Spatial",
    "Head",
    "Loss",
    "Teacher",
    "Student",
    "Memory",
    "Router",
    "Adapter",
    "Prompt",
    "Sampler",
    "Tokenizer",
    "Refiner",
]
SERIES = ["Ours", "Baseline", "Oracle", "Ablation", "Prior", "Random", "Linear", "Kernel"]
AXES = [
    ("Epoch", "Accuracy"),
    ("Iteration", "Loss"),
    ("Recall", "Precision"),
    ("Bands", "Reflectance"),
    ("Noise level", "PSNR"),
    ("Threshold", "Score"),
]
SCENES = ["Urban", "Forest", "Water", "Cropland", "Desert", "Snow", "Wetland", "Coast"]

MPL_SRC = '''"""Plotting script (editable source)."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

P = {params}


def draw(P):
    plt.rcParams.update({{"font.family": "DejaVu Sans", "font.size": P["fs"],
                         "axes.spines.top": False, "axes.spines.right": False}})
    n = P["panels"]
    fig, axes = plt.subplots(1, n, figsize=(P["w"], P["h"]), squeeze=False)
    for k, ax in enumerate(axes[0]):
        x = np.linspace(0, 10, 40)
        for i, (name, col) in enumerate(zip(P["series"], P["colors"])):
            y = np.sin(x * (0.3 + 0.1 * i) + k + P["phase"]) + 0.3 * i
            if P["kind"] == "line":
                ax.plot(x, y, color=col, lw=1.2, label=name)
            elif P["kind"] == "scatter":
                ax.scatter(x[::3], y[::3], s=6, color=col, label=name)
            else:
                ax.bar(np.arange(4) + 0.2 * i, np.abs(y[:4]) + 0.2, width=0.2, color=col, label=name)
        ax.set_xlabel(P["xlabel"])
        ax.set_ylabel(P["ylabel"])
        if n > 1:
            ax.set_title("(%s)" % "abcd"[k], loc="left", fontsize=P["fs"])
    right = 0.97
    if P["legend"] == "outside":
        fig.legend(*axes[0][0].get_legend_handles_labels(), loc="center right", frameon=False)
        right = 0.72
    elif P["legend"] == "inside":
        axes[0][-1].legend(loc="upper right", frameon=False)
    fig.subplots_adjust(left=0.2 if n == 1 else 0.12, right=right, bottom=0.24, top=0.88, wspace=P["wspace"])
    return fig
'''

RS_SRC = '''"""Multi-panel scene array (editable source)."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

P = {params}


def texture(seed, n=40):
    rng = np.random.default_rng(seed)
    z = rng.standard_normal((n // 4, n // 4))
    z = np.kron(z, np.ones((4, 4)))
    for _ in range(3):
        z = (z + np.roll(z, 1, 0) + np.roll(z, 1, 1) + np.roll(z, -1, 0) + np.roll(z, -1, 1)) / 5
    return (z - z.min()) / (np.ptp(z) + 1e-9)


def draw(P):
    plt.rcParams.update({{"font.family": "DejaVu Sans", "font.size": P["fs"]}})
    rows, cols = P["grid"]
    fig, axes = plt.subplots(rows, cols, figsize=(P["w"], P["h"]), squeeze=False)
    for k, ax in enumerate(axes.flat):
        ax.imshow(texture(P["seed"] + P["order"][k]), cmap=P["cmap"], interpolation="nearest")
        ax.set_axis_off()
        ax.set_title("(%s) %s" % ("abcdefgh"[k], P["names"][k]), fontsize=P["fs"], loc="left")
    fig.subplots_adjust(left=0.02, right=0.98, bottom=0.02, top=0.88, wspace=0.06, hspace=0.3)
    return fig
'''

AI_SRC = '''"""Composite layout renderer (stands in for the Illustrator artboard)."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

P = {params}


def draw(P):
    plt.rcParams.update({{"font.family": "DejaVu Sans", "font.size": P["fs"]}})
    fig = plt.figure(figsize=(P["w"], P["h"]))
    slots = [[0.08, 0.2, 0.38, 0.66], [0.58, 0.2, 0.38, 0.66]]
    if P["swap"]:
        slots.reverse()
    a = fig.add_axes(slots[0])
    x = np.linspace(0, 6, 30)
    a.plot(x, np.cos(x + P["phase"]), color=P["colors"][0], lw=1.2)
    a.set_title("(a) " + P["titles"][0], loc="left", fontsize=P["fs"])
    b = fig.add_axes(slots[1])
    b.bar(range(4), [3, 5, 2, 4], color=P["colors"][1])
    b.set_title("(b) " + P["titles"][1], loc="left", fontsize=P["fs"])
    fig.text(0.5, 0.96, P["headline"], ha="center", va="top", fontsize=P["fs"] + 1)
    return fig
'''

DRAWIO_SRC = '''"""Renderer standing in for the draw.io export of the diagram."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

P = {params}


def draw(P):
    fig = plt.figure(figsize=(P["w"], P["h"]))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, P["w"] * 100)
    ax.set_ylim(P["h"] * 100, 0)
    ax.set_axis_off()
    for i, (label, x, y, w, h, col) in enumerate(P["boxes"]):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=5", fc=col, ec="#1d2433", lw=0.8))
        ax.text(x + w / 2, y + h / 2, label, ha="center", va="center", fontsize=P["fs"], color="#1d2433")
        if i:
            px, py, pw, ph = P["boxes"][i - 1][1:5]
            ax.annotate("", (x, y + h / 2), (px + pw, py + ph / 2), arrowprops=dict(arrowstyle="->", lw=0.8))
    return fig
'''

SRC = {"mpl": MPL_SRC, "rs": RS_SRC, "ai": AI_SRC, "drawio": DRAWIO_SRC}
WIDTHS = [(0.5, 1.75), (0.6, 2.1), (0.7, 2.45)]


def base_params(family, rng):
    frac, w = rng.choice(WIDTHS)
    if family == "mpl":
        n = rng.choice([1, 1, 2])
        k = rng.randint(2, 4)
        xl, yl = rng.choice(AXES)
        return {
            "frac": frac,
            "w": w,
            "h": round(w * rng.uniform(0.62, 0.8), 2),
            "fs": rng.choice([6, 7]),
            "panels": n,
            "kind": rng.choice(["line", "line", "scatter", "bar"]),
            "series": rng.sample(SERIES, k),
            "colors": rng.sample(PALETTE, k),
            "xlabel": xl,
            "ylabel": yl,
            "legend": rng.choice(["inside", "none"]),
            "wspace": 0.45,
            "phase": round(rng.uniform(0, 3), 2),
        }
    if family == "rs":
        grid = rng.choice([(1, 3), (2, 2), (2, 3)])
        n = grid[0] * grid[1]
        return {
            "frac": frac,
            "w": w,
            "h": round(w * grid[0] / grid[1] * 1.1, 2),
            "fs": 5,
            "grid": grid,
            "order": list(range(n)),
            "names": rng.sample(SCENES, n),
            "cmap": rng.choice(["viridis", "magma", "cividis", "terrain"]),
            "seed": rng.randint(0, 10**6),
        }
    if family == "ai":
        return {
            "frac": frac,
            "w": w,
            "h": round(w * 0.55, 2),
            "fs": 6,
            "swap": False,
            "phase": round(rng.uniform(0, 3), 2),
            "colors": rng.sample(PALETTE, 2),
            "titles": rng.sample(WORDS, 2),
            "headline": " ".join(rng.sample(WORDS, 2)),
        }
    nb = rng.randint(3, 5)
    labels = rng.sample(WORDS, nb)
    bw = (w * 100 - 20 - 10 * (nb - 1)) / nb
    boxes = [
        [labels[i], 10 + i * (bw + 10), 30, bw, 40, rng.choice(["#dfe6f2", "#f6e3c5", "#d7efe9", "#f3d6d8"])]
        for i in range(nb)
    ]
    return {"frac": frac, "w": w, "h": 1.0, "fs": 5, "boxes": boxes}


DRIFT_MUTATIONS = {
    "mpl": ["legend", "fontsize", "crop", "recolor", "spacing", "label"],
    "drawio": ["label", "addbox", "recolor", "move"],
    "ai": ["swap", "label", "recolor", "crop"],
    "rs": ["swap", "cmap", "addpanel", "label"],
}


def mutate(family, p, mut, rng):
    q = json.loads(json.dumps(p))
    if mut == "legend":
        q["legend"] = "outside" if p["legend"] != "outside" else "inside"
    elif mut == "fontsize":
        q["fs"] = p["fs"] + 2
    elif mut == "crop":
        q["_tight"] = True
    elif mut == "recolor":
        if family == "drawio":
            i = rng.randrange(len(q["boxes"]))
            q["boxes"][i][5] = rng.choice(["#d99a2b", "#b8323a", "#2a8c82"])
        else:
            i = rng.randrange(len(q["colors"]))
            q["colors"][i] = rng.choice([c for c in PALETTE if c not in p["colors"]])
    elif mut == "spacing":
        q["panels"] = 2
        q["wspace"] = 0.9 if p["panels"] == 2 else 0.45
    elif mut == "label":
        if family == "mpl":
            q["ylabel"] = rng.choice([a[1] for a in AXES if a[1] != p["ylabel"]])
        elif family == "rs":
            i = rng.randrange(len(q["names"]))
            q["names"][i] = rng.choice([s for s in SCENES if s not in p["names"]])
        elif family == "ai":
            q["titles"][0] = rng.choice([s for s in WORDS if s not in p["titles"]])
        else:
            i = rng.randrange(len(q["boxes"]))
            q["boxes"][i][0] = rng.choice([s for s in WORDS if s not in [b[0] for b in p["boxes"]]])
    elif mut == "addbox":
        nb = len(q["boxes"]) + 1
        bw = (q["w"] * 100 - 20 - 10 * (nb - 1)) / nb
        labels = [b[0] for b in q["boxes"]] + [rng.choice([s for s in WORDS if s not in [b[0] for b in q["boxes"]]])]
        cols = [b[5] for b in q["boxes"]] + ["#dfe6f2"]
        q["boxes"] = [[labels[i], 10 + i * (bw + 10), 30, bw, 40, cols[i]] for i in range(nb)]
    elif mut == "move":
        for b in q["boxes"]:
            b[2] = 12 if b[2] == 30 else 30
            b[4] = 70
    elif mut == "swap":
        if family == "ai":
            q["swap"] = True
        else:
            q["order"] = q["order"][::-1]
            q["names"] = q["names"][::-1]
    elif mut == "cmap":
        q["cmap"] = {"viridis": "magma", "magma": "viridis", "cividis": "terrain", "terrain": "cividis"}[p["cmap"]]
    elif mut == "addpanel":
        r, c = q["grid"]
        q["grid"] = [r, c + 1]
        n = r * (c + 1)
        q["order"] = list(range(n))
        q["names"] = (q["names"] + [s for s in SCENES if s not in q["names"]])[:n]
        q["w"] = round(q["w"] * (c + 1) / c, 2)
    return q


def render(family, p, path, fmt, dpi, t):
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ns = {}
    exec(compile(SRC[family].format(params=repr(p)), "<fig>", "exec"), ns)
    os.environ["SOURCE_DATE_EPOCH"] = str(int(t))
    fig = ns["draw"](p)
    kw = {}
    if p.get("_tight"):
        kw = {"bbox_inches": "tight", "pad_inches": 0.01}
    if fmt == "tif":
        kw["pil_kwargs"] = {"compression": "tiff_lzw"}
    meta = None
    if fmt in ("pdf", "ai") and family == "ai":
        meta = {"Creator": "Adobe Illustrator 28.0 (Windows)"}
    fig.savefig(path, format="pdf" if fmt == "ai" else fmt, dpi=dpi, metadata=meta, **kw)
    plt.close(fig)
    os.environ.pop("SOURCE_DATE_EPOCH", None)


def render_wrapped(family, p, path, fmt, dpi, t):
    """Pseudo-vector: rasterise at low dpi and wrap the bitmap in a vector container."""
    import io

    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from PIL import Image

    ns = {}
    exec(compile(SRC[family].format(params=repr(p)), "<fig>", "exec"), ns)
    fig = ns["draw"](p)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi)
    plt.close(fig)
    arr = np.asarray(Image.open(io.BytesIO(buf.getvalue())).convert("RGB"))
    os.environ["SOURCE_DATE_EPOCH"] = str(int(t))
    f2 = plt.figure(figsize=(p["w"], p["h"]))
    ax = f2.add_axes([0, 0, 1, 1])
    ax.imshow(arr, interpolation="none", aspect="auto")
    ax.set_axis_off()
    f2.savefig(path, format=fmt, dpi=dpi)
    plt.close(f2)
    os.environ.pop("SOURCE_DATE_EPOCH", None)


def drawio_xml(p, t_iso):
    cells = []
    for i, (label, x, y, w, h, col) in enumerate(p["boxes"]):
        cells.append(
            '<mxCell id="b%d" value="%s" style="rounded=1;whiteSpace=wrap;html=1;fillColor=%s;" vertex="1" parent="1">'
            '<mxGeometry x="%d" y="%d" width="%d" height="%d" as="geometry"/></mxCell>' % (i, label, col, x, y, w, h)
        )
    return (
        '<mxfile host="app.diagrams.net" modified="%s" version="24.7.17"><diagram id="d" name="Page-1">'
        '<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>%s</root></mxGraphModel></diagram></mxfile>\n'
    ) % (t_iso, "".join(cells))


def iso(t):
    import datetime as dt

    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


STEMS = [("Fig1", "Fig1"), ("fig_01", "plot_fig01"), ("figure-1", "figure-1_source"), ("FIG1", "make_fig1")]


def formats_for(family, rng):
    if family == "mpl":
        return rng.choice([["eps"], ["pdf"], ["eps", "pdf"], ["svg"]]), ["png"]
    if family == "drawio":
        return [rng.choice(["eps", "svg", "pdf"])], ["png"]
    if family == "ai":
        return ["eps"], ["tif"]
    return [rng.choice(["pdf", "eps"])], rng.choice([["png"], ["png", "tif"]])


TEX = (
    r"\documentclass[journal]{IEEEtran}"
    "\n"
    r"\usepackage{graphicx}"
    "\n"
    r"\begin{document}"
    "\n%s\n"
    r"\end{document}"
    "\n"
)


def build_variant(out, family, p, variant, rng, stem, src_stem, vecs, rasts, t0):
    figs = os.path.join(out, "figures")
    os.makedirs(figs)
    label = {
        "family": family,
        "variant": variant["name"],
        "defects": sorted(variant["defects"]),
        "mutation": variant.get("mutation"),
        "stale": variant.get("stale"),
        "timeline": variant.get("timeline"),
    }
    q = variant.get("new", p)
    t1 = t0 + variant.get("delay", 0)
    stale = variant.get("stale")
    times = {}

    def src_file(params, t):
        if family == "drawio":
            path = os.path.join(figs, stem + ".drawio")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(drawio_xml(params, iso(t)))
        elif family == "ai":
            path = os.path.join(figs, stem + ".ai")
            render(family, params, path, "ai", 300, t)
        else:
            path = os.path.join(figs, src_stem + ".py")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(SRC[family].format(params=repr(params)))
        times[path] = t

    drop = variant.get("drop")
    if drop != "source":
        src_file(q, (t1 if stale else t0) - 60)
    for fmt in vecs:
        if drop == "vector":
            continue
        path = os.path.join(figs, "%s.%s" % (stem, fmt))
        updated = stale in ("raster",)  # raster stale -> vector carries the new version
        params, t = (q, t1) if updated else (p, t0)
        if variant["name"] == "pseudo":
            render_wrapped(family, p, path, fmt, variant["wrap_dpi"], t0)
        else:
            render(family, params, path, fmt, 600, t)
        times[path] = t
    for fmt in rasts:
        if drop == "raster":
            continue
        path = os.path.join(figs, "%s.%s" % (stem, fmt))
        updated = stale in ("vector",)
        params, t = (q, t1) if updated else (p, t0)
        dpi = 700 if (updated and params.get("_tight")) else 600
        render(family, params, path, fmt, dpi, t)
        times[path] = t
    tl = variant.get("timeline", "session")
    if tl == "checkout":
        for path in times:
            times[path] = t1 + 30 * 86400
    elif tl == "touched":
        exports = sorted(pth for pth in times if not pth.endswith((".py", ".drawio", ".ai")))
        victim = rng.choice(exports)
        times[victim] += rng.randint(2, 20) * 86400
    for path, t in times.items():
        os.utime(path, (t, t))
    width = "%s\\columnwidth" % p["frac"]
    inc = "\\includegraphics[width=%s]{figures/%s}" % (width, stem)
    env = "figure"
    if variant["name"] == "lowdpi":
        inc = "\\includegraphics[width=\\textwidth]{figures/%s}" % stem
        env = "figure*"
    elif variant["name"] == "tex":
        inc = "\\includegraphics[width=%s,height=%.2fin]{figures/%s}" % (width, p["h"] * 1.35, stem)
    body = "\\begin{%s}\n\\centering\n%s\n\\caption{Example.}\\label{fig:1}\n\\end{%s}" % (env, inc, env)
    if drop == "tex":
        body += "\n\\begin{figure}\n\\includegraphics[width=\\columnwidth]{figures/Fig2}\n\\caption{Missing.}\n\\end{figure}"
    with open(os.path.join(out, "manuscript.tex"), "w", encoding="utf-8") as fh:
        fh.write(TEX % body)
    with open(os.path.join(out, "label.json"), "w", encoding="utf-8") as fh:
        json.dump(label, fh, indent=1, sort_keys=True)


def make_base(args):
    seed, family, b = args
    rng = random.Random("%d-%s-%d" % (seed, family, b))
    p = base_params(family, rng)
    stem, src_stem = rng.choice(STEMS)
    vecs, rasts = formats_for(family, rng)
    t0 = 1767225600 + rng.randint(0, 300) * 86400
    variants = [
        {"name": "clean-a", "defects": [], "timeline": rng.choice(["session", "checkout"])},
        {"name": "clean-b", "defects": [], "timeline": "touched"},
    ]
    muts = DRIFT_MUTATIONS[family]
    for k in range(4):
        mut = muts[(b + k) % len(muts)]
        stale = rng.choice(["vector", "raster", "both"]) if mut == "label" else rng.choice(["vector", "raster"])
        variants.append(
            {
                "name": "drift-%d" % k,
                "defects": ["drift"],
                "mutation": mut,
                "stale": stale,
                "new": mutate(family, p, mut, rng),
                "delay": rng.randint(1, 20) * 86400,
                "timeline": "checkout" if rng.random() < 0.3 else "session",
            }
        )
    variants.append({"name": "pseudo", "defects": ["pseudo"], "wrap_dpi": rng.choice([72, 100, 150])})
    variants.append({"name": "lowdpi", "defects": ["lowdpi"]})
    drop = rng.choice(["source", "vector", "raster", "tex"])
    variants.append({"name": "slot", "defects": ["slot"], "drop": drop})
    variants.append({"name": "tex", "defects": ["tex"]})
    root = os.path.join(DATA, "seed%d" % seed)
    for v in variants:
        out = os.path.join(root, "%s_%02d_%s" % (family, b, v["name"]))
        shutil.rmtree(out, ignore_errors=True)
        os.makedirs(out)
        build_variant(out, family, p, v, rng, stem, src_stem, vecs, rasts, t0)
    return len(variants)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, nargs="+", default=[0, 1, 2])
    ap.add_argument("--bases", type=int, default=8)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    a = ap.parse_args(argv)
    jobs = [(s, f, b) for s in a.seeds for f in ("mpl", "drawio", "ai", "rs") for b in range(a.bases)]
    with ProcessPoolExecutor(a.workers) as ex:
        n = sum(ex.map(make_base, jobs))
    print("generated %d bundles in %s" % (n, DATA))


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    main()
