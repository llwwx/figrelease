"""Regenerate examples/healthy and examples/broken (development-side; needs matplotlib + Pillow).

Each figure has a real, runnable plotting script that is itself part of the
bundle (the editable-source slot). The broken bundle replays the classic
revision accidents: re-exported only one format, stretched a small bitmap,
wrapped a bitmap in EPS, edited the draw.io file without re-exporting.
"""

from __future__ import annotations

import os
import runpy
import shutil
import sys
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EX = os.path.join(ROOT, "examples")
T0 = 1793610000  # 2026-11-02T08:20:00Z

FIG1 = '''\
"""Fig1: training curves. Run: python Fig1.py"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

STYLE = {{"font.family": "DejaVu Sans", "font.size": 8, "axes.spines.top": False, "axes.spines.right": False}}


def main(stem="Fig1", formats=("png", "eps", "pdf"), dpi=600):
    plt.rcParams.update(STYLE)
    x = np.linspace(0, 50, 60)
    fig, ax = plt.subplots(figsize=({w}, 2.2))
    ax.plot(x, 0.92 - 0.5 * np.exp(-x / 9), color="#b8323a", lw=1.4, label="Ours")
    ax.plot(x, 0.85 - 0.5 * np.exp(-x / 14), color="#36507a", lw=1.4, label="Baseline")
{extra}    ax.set_xlabel("Epoch")
    ax.set_ylabel("Accuracy")
    ax.legend({legend})
    fig.tight_layout()
    for fmt in formats:
        fig.savefig("%s.%s" % (stem, fmt), dpi=dpi)
    plt.close(fig)


if __name__ == "__main__":
    main()
'''

FIG1_EXTRA = '    ax.plot(x, 0.95 - 0.5 * np.exp(-x / 7), color="#2a8c82", lw=1.4, label="Ours-v2")\n'

FIG2 = '''\
"""Fig2: ablation bars. Run: python Fig2.py"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

STYLE = {{"font.family": "DejaVu Sans", "font.size": 8, "axes.spines.top": False, "axes.spines.right": False}}


def main(stem="Fig2", formats=("png", "pdf"), dpi={dpi}):
    plt.rcParams.update(STYLE)
    fig, ax = plt.subplots(figsize=({w}, {h}))
    names = ["Full", "w/o Geometry", "w/o Text", "w/o Time"]
    ax.bar(names, [0.94, 0.81, 0.77, 0.90], color=["#36507a", "#8fa3c4", "#8fa3c4", "#8fa3c4"])
    ax.set_ylabel("Drift F1")
    ax.set_ylim(0.5, 1.0)
    fig.tight_layout()
    for fmt in formats:
        fig.savefig("%s.%s" % (stem, fmt), dpi=dpi)
    plt.close(fig)


if __name__ == "__main__":
    main()
'''

FIG3 = '''\
"""Fig3: scene panel. Run: python Fig3.py"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


def scene(n_x, n_y):
    yy, xx = np.mgrid[0:n_y, 0:n_x] / max(n_x, n_y)
    r = 0.55 + 0.35 * np.sin(9 * xx) * np.cos(7 * yy)
    g = 0.45 + 0.30 * np.cos(11 * xx + 3 * yy)
    b = 0.35 + 0.25 * np.sin(5 * yy)
    return np.clip(np.dstack([r, g, b]), 0, 1)


def main(stem="Fig3", formats=("png", "eps"), dpi=600, n_x={nx}, n_y={ny}, vector_axes={va}):
    fig = plt.figure(figsize=(3.5, 3.5 * n_y / n_x))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.imshow(scene(n_x, n_y), interpolation="none", aspect="auto")
    ax.set_axis_off()
    if vector_axes:
        ax.text(0.03, 0.95, "(a) Scene", transform=ax.transAxes, color="white", va="top", fontsize=8)
        ax.plot([0.7, 0.95], [0.08, 0.08], transform=ax.transAxes, color="white", lw=2)
    for fmt in formats:
        fig.savefig("%s.%s" % (stem, fmt), dpi=dpi)
    plt.close(fig)


if __name__ == "__main__":
    main()
'''

DIAGRAM = '''\
"""draw.io-style export renderer used to simulate exports of {stem}.drawio."""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

BOXES = {boxes!r}


def main(stem="{stem}", formats=("png", "eps"), dpi=600):
    fig = plt.figure(figsize=(3.5, 1.4))
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 350)
    ax.set_ylim(140, 0)
    ax.set_axis_off()
    for i, (label, x, y, w, h) in enumerate(BOXES):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0,rounding_size=6", fc="#dfe6f2", ec="#36507a", lw=1))
        ax.text(x + w / 2, y + h / 2, label, ha="center", va="center", fontsize=7, color="#1d2433")
        if i:
            px, py, pw, ph = BOXES[i - 1][1:]
            ax.annotate("", (x, y + h / 2), (px + pw, py + ph / 2), arrowprops=dict(arrowstyle="->", color="#36507a", lw=1))
    for fmt in formats:
        fig.savefig("%s.%s" % (stem, fmt), dpi=dpi)
    plt.close(fig)
'''

DRAWIO = """<mxfile host="app.diagrams.net" modified="{modified}" agent="figrelease-examples" version="24.7.17">
  <diagram id="d1" name="Page-1">
    <mxGraphModel dx="800" dy="400" grid="1" gridSize="10" page="0">
      <root>
        <mxCell id="0"/>
        <mxCell id="1" parent="0"/>
{cells}
      </root>
    </mxGraphModel>
  </diagram>
</mxfile>
"""


def drawio(boxes, modified):
    cells = []
    for i, (label, x, y, w, h) in enumerate(boxes):
        cells.append(
            '        <mxCell id="b%d" value="%s" style="rounded=1;whiteSpace=wrap;html=1;fillColor=#dfe6f2;strokeColor=#36507a;" vertex="1" parent="1">\n'
            '          <mxGeometry x="%d" y="%d" width="%d" height="%d" as="geometry"/>\n        </mxCell>'
            % (i, label, x, y, w, h)
        )
    return DRAWIO.format(modified=modified, cells="\n".join(cells))


def iso(t):
    import datetime as dt

    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def export(code, out_dir, stem, formats, t, **kw):
    """Run a plotting script's main() inside out_dir with SOURCE_DATE_EPOCH=t."""
    tmp = os.path.join(out_dir, "_script_%s.py" % stem)
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(code)
    cwd = os.getcwd()
    os.environ["SOURCE_DATE_EPOCH"] = str(int(t))
    try:
        os.chdir(out_dir)
        ns = runpy.run_path(tmp)
        ns["main"](stem=stem, formats=formats, **kw)
    finally:
        os.chdir(cwd)
        os.environ.pop("SOURCE_DATE_EPOCH", None)
        os.remove(tmp)
    for fmt in formats:
        os.utime(os.path.join(out_dir, "%s.%s" % (stem, fmt)), (t, t))


def write(path, text, t):
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    os.utime(path, (t, t))


BOXES_OLD = [("Input", 10, 45, 70, 50), ("Encoder", 100, 45, 90, 50), ("Decoder", 210, 45, 90, 50)]
BOXES_NEW = [("Input", 10, 45, 70, 50), ("Spectral Encoder", 100, 45, 90, 50), ("Fusion Decoder", 210, 45, 90, 50)]

TEX = r"""\documentclass[journal]{{IEEEtran}}
\usepackage{{graphicx}}
\graphicspath{{{{figures/}}}}
\begin{{document}}
\title{{figrelease example manuscript}}
\maketitle
{body}
\end{{document}}
"""


def fig_env(star, inc, label):
    env = "figure*" if star else "figure"
    return "\\begin{%s}[t]\n  \\centering\n  %s\n  \\caption{%s}\n  \\label{fig:%s}\n\\end{%s}\n" % (
        env,
        inc,
        label,
        label,
        env,
    )


def healthy():
    out = os.path.join(EX, "healthy")
    figs = os.path.join(out, "figures")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(figs)
    t = T0
    src1 = FIG1.format(w=3.5, extra="", legend='loc="lower right", frameon=False')
    write(os.path.join(figs, "Fig1.py"), src1, t - 60)
    export(src1, figs, "Fig1", ["png", "eps", "pdf"], t)
    src2 = FIG2.format(dpi=600, w=7.16, h=2.4)
    write(os.path.join(figs, "Fig2.py"), src2, t - 60)
    export(src2, figs, "Fig2", ["png", "pdf"], t)
    src3 = FIG3.format(nx=1200, ny=800, va=True)
    write(os.path.join(figs, "Fig3.py"), src3, t - 60)
    export(src3, figs, "Fig3", ["png", "pdf"], t)
    write(os.path.join(figs, "Fig4.drawio"), drawio(BOXES_NEW, iso(t - 60)), t - 60)
    export(DIAGRAM.format(stem="Fig4", boxes=BOXES_NEW), figs, "Fig4", ["png", "eps"], t)
    body = (
        fig_env(False, r"\includegraphics[width=\columnwidth]{Fig1}", "Fig1")
        + fig_env(True, r"\includegraphics[width=\textwidth]{Fig2}", "Fig2")
        + fig_env(False, r"\includegraphics[width=\columnwidth]{Fig3}", "Fig3")
        + fig_env(False, r"\includegraphics[width=\columnwidth]{Fig4}", "Fig4")
    )
    write(os.path.join(out, "manuscript.tex"), TEX.format(body=body), t)


def broken():
    out = os.path.join(EX, "broken")
    figs = os.path.join(out, "figures")
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(figs)
    t = T0
    # Fig1: revision adds a curve + right-hand legend; only the PNG is re-exported.
    old1 = FIG1.format(w=3.5, extra="", legend='loc="lower right", frameon=False')
    new1 = FIG1.format(w=4.6, extra=FIG1_EXTRA, legend='loc="center left", bbox_to_anchor=(1.0, 0.5), frameon=False')
    export(old1, figs, "Fig1", ["eps"], t)
    write(os.path.join(figs, "Fig1.py"), new1, t + 5 * 86400)
    export(new1, figs, "Fig1", ["png"], t + 5 * 86400 + 60)
    # Fig2: 900x520 px exported at 100 dpi, header retagged to 800 dpi, stretched to \textwidth.
    src2 = FIG2.format(dpi=100, w=9.0, h=5.2)
    write(os.path.join(figs, "Fig2.py"), src2, t - 60)
    export(src2, figs, "Fig2", ["png", "pdf"], t)
    from PIL import Image

    p = os.path.join(figs, "Fig2.png")
    Image.open(p).save(p, dpi=(800, 800))
    os.utime(p, (t, t))
    # Fig3: blurry 240x160 bitmap wrapped in EPS (pseudo-vector), PNG equally small.
    src3 = FIG3.format(nx=240, ny=160, va=False)
    write(os.path.join(figs, "Fig3.py"), src3, t - 60)
    export(src3, figs, "Fig3", ["eps"], t)
    export(src3, figs, "Fig3", ["png"], t, dpi=68.6)
    # Fig4: draw.io labels edited after the PNG/EPS export.
    export(DIAGRAM.format(stem="Fig4", boxes=BOXES_OLD), figs, "Fig4", ["png", "eps"], t)
    write(os.path.join(figs, "Fig4.drawio"), drawio(BOXES_NEW, iso(t + 3 * 86400)), t + 3 * 86400)
    # Fig5: exports only (no source), plus a stale duplicate that collides on the figure number.
    src5 = FIG2.format(dpi=600, w=3.5, h=2.2).replace("Fig2", "Fig5")
    export(src5, figs, "Fig5", ["png", "pdf"], t)
    shutil.copy(os.path.join(figs, "Fig5.png"), os.path.join(figs, "fig_05.png"))
    # Leftovers: an unreferenced figure and a draft with a space in its name.
    export(src5.replace("Fig5", "Figure-7"), figs, "Figure-7", ["png", "pdf"], t)
    shutil.copy(os.path.join(figs, "Fig5.png"), os.path.join(figs, "draft plot.png"))
    for name in ("fig_05.png", "draft plot.png"):
        os.utime(os.path.join(figs, name), (t, t))
    body = (
        fig_env(False, r"\includegraphics[width=\columnwidth]{Fig1}", "Fig1")
        + fig_env(True, r"\includegraphics[width=\textwidth]{Fig2}", "Fig2")
        + fig_env(False, r"\includegraphics[width=\columnwidth]{Fig3}", "Fig3")
        + fig_env(False, r"\includegraphics[width=\columnwidth]{Fig4}", "Fig4")
        + fig_env(False, r"\includegraphics[width=\columnwidth,height=4cm]{Fig5}", "Fig5")
        + fig_env(False, r"\includegraphics[width=\columnwidth]{Fig6}", "Fig6")
    )
    write(os.path.join(out, "manuscript.tex"), TEX.format(body=body), t)


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    healthy()
    broken()
    print(
        textwrap.dedent("""\
        examples regenerated:
          examples/healthy  (4 figures, all slots, consistent)
          examples/broken   (drift, low dpi, pseudo-vector, stale draw.io, slots, naming)""")
    )
