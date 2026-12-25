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


def main(stem="Fig3", formats=("png", "eps"), dpi=600, n_x=1200, n_y=800, vector_axes=True):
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
