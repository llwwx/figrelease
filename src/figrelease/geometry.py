"""Coarse occupancy canvas shared by vector interpreters, plus text tokenisation."""

from __future__ import annotations

import math
import re
import unicodedata

from .raster import DARK_LUMA, GRID, HUE_GRID, hue_bin


def mat_mul(a, b):
    """Compose affine matrices [a b c d e f] (PostScript order): result = a then b."""
    return [
        a[0] * b[0] + a[1] * b[2],
        a[0] * b[1] + a[1] * b[3],
        a[2] * b[0] + a[3] * b[2],
        a[2] * b[1] + a[3] * b[3],
        a[4] * b[0] + a[5] * b[2] + b[4],
        a[4] * b[1] + a[5] * b[3] + b[5],
    ]


def apply(m, x, y):
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


IDENTITY = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]


class Canvas:
    """Occupancy, dark-ink, and spatial-hue grids over a page box.

    y axis points up (PostScript convention) unless y_down=True (SVG).
    """

    def __init__(self, box, y_down=False):
        self.box = box
        self.y_down = y_down
        self.clip_box = None
        self.cells = [[0] * GRID for _ in range(GRID)]
        self.dark = [[0] * GRID for _ in range(GRID)]
        self.hue_grid = [[0] * HUE_GRID for _ in range(HUE_GRID)]
        self.hues = set()
        self.saturated = False
        self.marks = 0
        self._cur_dark = True
        self._cur_hue = None

    def intersect_clip(self, rect):
        if rect is None:
            return
        if self.clip_box is None:
            self.clip_box = list(rect)
        else:
            c = self.clip_box
            self.clip_box = [max(c[0], rect[0]), max(c[1], rect[1]), min(c[2], rect[2]), min(c[3], rect[3])]

    def _cell(self, x, y):
        if self.clip_box is not None:
            cx0, cy0, cx1, cy1 = self.clip_box
            if x < cx0 - 0.5 or x > cx1 + 0.5 or y < cy0 - 0.5 or y > cy1 + 0.5:
                return None
        x0, y0, x1, y1 = self.box
        w, h = x1 - x0, y1 - y0
        if w <= 0 or h <= 0:
            return None
        fx = (x - x0) / w
        fy = (y - y0) / h
        if not self.y_down:
            fy = 1.0 - fy
        if fx < -0.002 or fx > 1.002 or fy < -0.002 or fy > 1.002:
            return None
        gx = min(GRID - 1, max(0, int(fx * GRID)))
        gy = min(GRID - 1, max(0, int(fy * GRID)))
        return gx, gy

    def mark_cell(self, gx, gy, dark=None, hue=None):
        self.cells[gy][gx] = 1
        if self._cur_dark if dark is None else dark:
            self.dark[gy][gx] = 1
        h = self._cur_hue if hue is None else hue
        if h is not None:
            self.hue_grid[gy * HUE_GRID // GRID][gx * HUE_GRID // GRID] |= 1 << h

    def point(self, x, y):
        c = self._cell(x, y)
        if c:
            self.mark_cell(c[0], c[1])

    def segment(self, p, q):
        x0, y0, x1, y1 = self.box
        cell = max(1e-9, min(x1 - x0, y1 - y0) / GRID / 2)
        n = int(math.hypot(q[0] - p[0], q[1] - p[1]) / cell) + 1
        n = min(n, 4 * GRID)
        for k in range(n + 1):
            t = k / n
            self.point(p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)

    def polygon(self, pts):
        if len(pts) < 3:
            return
        x0, y0, x1, y1 = self.box
        w, h = x1 - x0, y1 - y0
        if w <= 0 or h <= 0:
            return
        px0 = min(p[0] for p in pts)
        px1 = max(p[0] for p in pts)
        py0 = min(p[1] for p in pts)
        py1 = max(p[1] for p in pts)
        if self.clip_box is not None:
            cx0, cy0, cx1, cy1 = self.clip_box
            px0, py0 = max(px0, cx0), max(py0, cy0)
            px1, py1 = min(px1, cx1), min(py1, cy1)
            if px0 > px1 or py0 > py1:
                return
        gx0 = max(0, int((px0 - x0) / w * GRID) - 1)
        gx1 = min(GRID - 1, int((px1 - x0) / w * GRID) + 1)
        if self.y_down:
            gy0 = max(0, int((py0 - y0) / h * GRID) - 1)
            gy1 = min(GRID - 1, int((py1 - y0) / h * GRID) + 1)
        else:
            gy0 = max(0, int((1.0 - (py1 - y0) / h) * GRID) - 1)
            gy1 = min(GRID - 1, int((1.0 - (py0 - y0) / h) * GRID) + 1)
        if gx0 > gx1 or gy0 > gy1:
            return
        cb = self.clip_box
        for gy in range(gy0, gy1 + 1):
            fy = (gy + 0.5) / GRID
            yy = y0 + (fy if self.y_down else 1.0 - fy) * h
            if cb is not None and (yy < cb[1] - 0.5 or yy > cb[3] + 0.5):
                continue
            for gx in range(gx0, gx1 + 1):
                xx = x0 + (gx + 0.5) / GRID * w
                if cb is not None and (xx < cb[0] - 0.5 or xx > cb[2] + 0.5):
                    continue
                if _inside(pts, xx, yy):
                    self.mark_cell(gx, gy)

    def colour(self, rgb):
        r, g, b = (int(round(max(0.0, min(1.0, v)) * 255)) for v in rgb)
        self._cur_dark = (0.299 * r + 0.587 * g + 0.114 * b) < DARK_LUMA
        h = hue_bin(r, g, b)
        self._cur_hue = h
        if h is not None:
            self.hues.add(h)
            self.saturated = True

    def grid(self):
        return ["".join(str(v) for v in row) for row in self.cells]

    def dark_grid(self):
        return ["".join(str(v) for v in row) for row in self.dark]


def _inside(pts, x, y):
    inside = False
    n = len(pts)
    j = n - 1
    for i in range(n):
        xi, yi = pts[i]
        xj, yj = pts[j]
        if (yi > y) != (yj > y):
            xint = (xj - xi) * (y - yi) / (yj - yi) + xi
            if x < xint:
                inside = not inside
        j = i
    return inside


def is_white(rgb):
    return all(v >= 0.98 for v in rgb)


_TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9]+")
_PANEL_RE = re.compile(r"\(([a-z])\)")


def text_tokens(texts):
    """Normalised word tokens and panel tags ('(a)') from a list of strings."""
    out = set()
    for t in texts:
        nt = unicodedata.normalize("NFKC", t)
        for m in _TOKEN_RE.finditer(nt):
            out.add(m.group(0).lower())
        for m in _PANEL_RE.finditer(nt):
            out.add("(%s)" % m.group(1))
    return out


GLYPH_NAMES = {
    "space": " ",
    "exclam": "!",
    "quotedbl": '"',
    "numbersign": "#",
    "dollar": "$",
    "percent": "%",
    "ampersand": "&",
    "quotesingle": "'",
    "quoteright": "'",
    "quoteleft": "'",
    "quotedblleft": '"',
    "quotedblright": '"',
    "parenleft": "(",
    "parenright": ")",
    "asterisk": "*",
    "plus": "+",
    "comma": ",",
    "hyphen": "-",
    "minus": "-",
    "endash": "-",
    "emdash": "-",
    "period": ".",
    "slash": "/",
    "colon": ":",
    "semicolon": ";",
    "less": "<",
    "equal": "=",
    "greater": ">",
    "question": "?",
    "at": "@",
    "bracketleft": "[",
    "backslash": "\\",
    "bracketright": "]",
    "asciicircum": "^",
    "underscore": "_",
    "grave": "`",
    "braceleft": "{",
    "bar": "|",
    "braceright": "}",
    "asciitilde": "~",
    "zero": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "fi": "fi",
    "fl": "fl",
    "ff": "ff",
    "ffi": "ffi",
    "ffl": "ffl",
    "f_i": "fi",
    "f_l": "fl",
    "f_f": "ff",
    "f_f_i": "ffi",
    "f_f_l": "ffl",
    "bullet": "*",
    "multiply": "x",
    "divide": "/",
}


def glyph_char(name):
    if len(name) == 1:
        return name
    if name in GLYPH_NAMES:
        return GLYPH_NAMES[name]
    if name.startswith("uni") and len(name) == 7:
        try:
            return unicodedata.normalize("NFKC", chr(int(name[3:], 16)))
        except ValueError:
            return ""
    return ""
