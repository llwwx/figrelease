"""Fig1: training curves. Run: python Fig1.py"""

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

STYLE = {"font.family": "DejaVu Sans", "font.size": 8, "axes.spines.top": False, "axes.spines.right": False}


def main(stem="Fig1", formats=("png", "eps", "pdf"), dpi=600):
    plt.rcParams.update(STYLE)
    x = np.linspace(0, 50, 60)
    fig, ax = plt.subplots(figsize=(4.6, 2.2))
    ax.plot(x, 0.92 - 0.5 * np.exp(-x / 9), color="#b8323a", lw=1.4, label="Ours")
    ax.plot(x, 0.85 - 0.5 * np.exp(-x / 14), color="#36507a", lw=1.4, label="Baseline")
    ax.plot(x, 0.95 - 0.5 * np.exp(-x / 7), color="#2a8c82", lw=1.4, label="Ours-v2")
    ax.set_xlabel("Epoch")
    ax.set_ylabel("Accuracy")
    ax.legend(loc="center left", bbox_to_anchor=(1.0, 0.5), frameon=False)
    fig.tight_layout()
    for fmt in formats:
        fig.savefig("%s.%s" % (stem, fmt), dpi=dpi)
    plt.close(fig)


if __name__ == "__main__":
    main()
