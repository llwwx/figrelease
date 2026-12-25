"""Fig2: ablation bars. Run: python Fig2.py"""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt

STYLE = {"font.family": "DejaVu Sans", "font.size": 8, "axes.spines.top": False, "axes.spines.right": False}


def main(stem="Fig2", formats=("png", "pdf"), dpi=600):
    plt.rcParams.update(STYLE)
    fig, ax = plt.subplots(figsize=(7.16, 2.4))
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
