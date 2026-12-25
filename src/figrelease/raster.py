"""Streaming raster parsing (PNG, TIFF, JPEG) and exact pixel feature extraction.

v2 core: decodes scanlines in streaming O(width) memory using sparse filter
unrolling (C-speed zero-run copying for Paeth/Up/Sub), identical-row caching,
and background-run skipping — bit-exact with the reference pixel scan.
"""

from __future__ import annotations

import re
import struct
import zlib

GRID = 48
HUE_GRID = 8
RGB_GRID = 48
IMG_RGB_GRID = 16
INK_TOL = 24
DARK_LUMA = 180
SAT_MIN = 60

_ZERO_RUN = re.compile(rb"\x00{16,}")
_NONZERO_RUN = re.compile(rb"[^\x00]+")


class RasterInfo:
    def __init__(self, path, fmt):
        self.path = path
        self.format = fmt
        self.width = None
        self.height = None
        self.bit_depth = None
        self.color_type = None
        self.channels = None
        self.alpha = False
        self.nominal_dpi = None
        self.text = {}
        self.time = None
        self.features = None
        self.error = None

    def to_dict(self):
        return {
            "format": self.format,
            "width": self.width,
            "height": self.height,
            "bit_depth": self.bit_depth,
            "channels": self.channels,
            "alpha": self.alpha,
            "nominal_dpi": self.nominal_dpi,
            "text": dict(self.text),
            "time": self.time,
            "features": self.features,
            "error": self.error,
        }


def _over_white(r, g, b, a):
    if a == 255:
        return (r, g, b)
    inv = 255 - a
    return ((r * a + 255 * inv) // 255, (g * a + 255 * inv) // 255, (b * a + 255 * inv) // 255)


def hue_bin(r, g, b):
    mx = r if r >= g and r >= b else (g if g >= b else b)
    mn = r if r <= g and r <= b else (g if g <= b else b)
    d = mx - mn
    if d < SAT_MIN:
        return None
    if mx == r:
        h = ((g - b) / d) % 6
    elif mx == g:
        h = (b - r) / d + 2
    else:
        h = (r - g) / d + 4
    return int(h * 60) // 30 % 12


# ---------------------------------------------------------------- streaming features


def _bin_counts(width, dim):
    counts = [0] * dim
    for x in range(width):
        counts[x * dim // width] += 1
    return counts


class _FeatureAcc:
    """Bit-exact streaming accumulator matching reference pixel_features()."""

    def __init__(self, width, height, bg, rgb_dim=RGB_GRID):
        self.width = width
        self.height = height
        self.bg = bg
        self.rgb_dim = rgb_dim
        self.ink_count = 0
        self.x0 = width
        self.y0 = height
        self.x1 = -1
        self.y1 = -1
        self.grid = [[0] * GRID for _ in range(GRID)]
        self.dark = [[0] * GRID for _ in range(GRID)]
        self.hues = [0] * 12
        self.hcell_cnt = [[[0] * 12 for _ in range(HUE_GRID)] for _ in range(HUE_GRID)]
        self.cell_tot = [[0] * HUE_GRID for _ in range(HUE_GRID)]
        self.rgb_sum = [[[0, 0, 0, 0] for _ in range(rgb_dim)] for _ in range(rgb_dim)]
        self.colours = set()
        br, bg_, bb = bg
        self.gray = (max(br, bg_, bb) - min(br, bg_, bb)) <= 8
        self._gx_map = [x * GRID // width for x in range(width)]
        self._cx_map = [x * HUE_GRID // width for x in range(width)]
        self._rx_map = [x * rgb_dim // width for x in range(width)]
        self._hue_row_tot = _bin_counts(width, HUE_GRID)
        self._rgb_row_tot = _bin_counts(width, rgb_dim)
        self._bg_rgb_r = [n * br for n in self._rgb_row_tot]
        self._bg_rgb_g = [n * bg_ for n in self._rgb_row_tot]
        self._bg_rgb_b = [n * bb for n in self._rgb_row_tot]
        self._last_raw = None
        self._last_summary = None

    def _apply_summary(self, y, summary):
        row_ink, rx0, rx1, row_gx, row_dgx, row_hues, row_dr, row_dg, row_db = summary
        gy = y * GRID // self.height
        cy = y * HUE_GRID // self.height
        ry = y * self.rgb_dim // self.height
        ct = self.cell_tot[cy]
        hrt = self._hue_row_tot
        for cx in range(HUE_GRID):
            ct[cx] += hrt[cx]
        rs_row = self.rgb_sum[ry]
        bgr, bgg, bgb, rrt = self._bg_rgb_r, self._bg_rgb_g, self._bg_rgb_b, self._rgb_row_tot
        for rx in range(self.rgb_dim):
            rs = rs_row[rx]
            rs[0] += bgr[rx] + row_dr[rx]
            rs[1] += bgg[rx] + row_dg[rx]
            rs[2] += bgb[rx] + row_db[rx]
            rs[3] += rrt[rx]
        if row_ink:
            self.ink_count += row_ink
            if rx0 < self.x0:
                self.x0 = rx0
            if rx1 > self.x1:
                self.x1 = rx1
            if y < self.y0:
                self.y0 = y
            if y > self.y1:
                self.y1 = y
            grow = self.grid[gy]
            for gx in row_gx:
                grow[gx] = 1
            if row_dgx:
                drow = self.dark[gy]
                for gx in row_dgx:
                    drow[gx] = 1
            if row_hues:
                hues = self.hues
                hc = self.hcell_cnt[cy]
                for (cx, h), cnt in row_hues.items():
                    hues[h] += cnt
                    hc[cx][h] += cnt

    def feed_repeat(self, y):
        self._apply_summary(y, self._last_summary)

    def feed_packed_8(self, y, line, bpp, has_alpha, bg_re=None, gray_invert=False, cmyk=False):
        """Process one 8-bit scanline (bpp in 1, 2, 3, 4) with bg-run skipping."""
        if self._last_raw is not None and line == self._last_raw:
            self._apply_summary(y, self._last_summary)
            return
        w = self.width
        br, bg_, bb = self.bg
        gx_map = self._gx_map
        cx_map = self._cx_map
        rx_map = self._rx_map
        row_dr = [0] * self.rgb_dim
        row_dg = [0] * self.rgb_dim
        row_db = [0] * self.rgb_dim
        row_ink = 0
        rx0 = w
        rx1 = -1
        row_gx = set()
        row_dgx = set()
        row_hues = {}
        colours = self.colours
        gray = self.gray

        if bg_re is not None:
            spans = []
            cur_x = 0
            for m in bg_re.finditer(line):
                xa = (m.start() + bpp - 1) // bpp
                xb = m.end() // bpp
                if xb > xa:
                    if xa > cur_x:
                        spans.append((cur_x, xa))
                    cur_x = xb
            if cur_x < w:
                spans.append((cur_x, w))
        else:
            spans = [(0, w)]

        pr = pg = pb = -1
        p_ink = False
        p_dark = False
        p_h = None
        last_gx = -1
        last_dgx = -1
        last_rx = -1
        acc_dr = acc_dg = acc_db = 0
        last_hk = None
        acc_hc = 0

        for xa, xb in spans:
            o = xa * bpp
            for x in range(xa, xb):
                if bpp == 4:
                    if cmyk:
                        c, m_, yy, k = line[o], line[o + 1], line[o + 2], line[o + 3]
                        r = 255 - (c + k if c + k < 255 else 255)
                        g = 255 - (m_ + k if m_ + k < 255 else 255)
                        b = 255 - (yy + k if yy + k < 255 else 255)
                    else:
                        a = line[o + 3]
                        if a == 255 or not has_alpha:
                            r, g, b = line[o], line[o + 1], line[o + 2]
                        else:
                            inv = 255 - a
                            r = (line[o] * a + 255 * inv) // 255
                            g = (line[o + 1] * a + 255 * inv) // 255
                            b = (line[o + 2] * a + 255 * inv) // 255
                elif bpp == 3:
                    r, g, b = line[o], line[o + 1], line[o + 2]
                elif bpp == 2:
                    v = 255 - line[o] if gray_invert else line[o]
                    a = line[o + 1]
                    if a == 255 or not has_alpha:
                        r = g = b = v
                    else:
                        r = g = b = (v * a + 255 * (255 - a)) // 255
                else:
                    v = 255 - line[o] if gray_invert else line[o]
                    r = g = b = v
                o += bpp
                if r == br and g == bg_ and b == bb:
                    continue
                rx = rx_map[x]
                if rx != last_rx:
                    if last_rx >= 0:
                        row_dr[last_rx] += acc_dr
                        row_dg[last_rx] += acc_dg
                        row_db[last_rx] += acc_db
                    last_rx = rx
                    acc_dr = r - br
                    acc_dg = g - bg_
                    acc_db = b - bb
                else:
                    acc_dr += r - br
                    acc_dg += g - bg_
                    acc_db += b - bb
                if r != pr or g != pg or b != pb:
                    pr, pg, pb = r, g, b
                    mx = r if r >= g and r >= b else (g if g >= b else b)
                    mn = r if r <= g and r <= b else (g if g <= b else b)
                    if gray and mx - mn > 8:
                        gray = False
                    p_ink = (
                        (r - br > INK_TOL or br - r > INK_TOL)
                        or (g - bg_ > INK_TOL or bg_ - g > INK_TOL)
                        or (b - bb > INK_TOL or bb - b > INK_TOL)
                    )
                    if p_ink:
                        p_dark = (0.299 * r + 0.587 * g + 0.114 * b) < DARK_LUMA
                        colours.add((r >> 4, g >> 4, b >> 4))
                        d = mx - mn
                        if d < SAT_MIN:
                            p_h = None
                        else:
                            if mx == r:
                                hv = ((g - b) / d) % 6
                            elif mx == g:
                                hv = (b - r) / d + 2
                            else:
                                hv = (r - g) / d + 4
                            p_h = int(hv * 60) // 30 % 12
                if p_ink:
                    row_ink += 1
                    if x < rx0:
                        rx0 = x
                    if x > rx1:
                        rx1 = x
                    gx = gx_map[x]
                    if gx != last_gx:
                        row_gx.add(gx)
                        last_gx = gx
                    if p_dark and gx != last_dgx:
                        row_dgx.add(gx)
                        last_dgx = gx
                    if p_h is not None:
                        hk = (cx_map[x], p_h)
                        if hk == last_hk:
                            acc_hc += 1
                        else:
                            if last_hk is not None:
                                row_hues[last_hk] = row_hues.get(last_hk, 0) + acc_hc
                            last_hk = hk
                            acc_hc = 1

        if last_rx >= 0:
            row_dr[last_rx] += acc_dr
            row_dg[last_rx] += acc_dg
            row_db[last_rx] += acc_db
        if last_hk is not None:
            row_hues[last_hk] = row_hues.get(last_hk, 0) + acc_hc
        self.gray = gray
        summary = (row_ink, rx0, rx1, row_gx, row_dgx, row_hues, row_dr, row_dg, row_db)
        self._last_raw = bytes(line)
        self._last_summary = summary
        self._apply_summary(y, summary)

    def feed_rgb_row(self, y, row):
        """Fallback for uncommon formats (sub-8-bit, 16-bit, palette PNG)."""
        w = self.width
        br, bg_, bb = self.bg
        gx_map = self._gx_map
        cx_map = self._cx_map
        rx_map = self._rx_map
        row_dr = [0] * self.rgb_dim
        row_dg = [0] * self.rgb_dim
        row_db = [0] * self.rgb_dim
        row_ink = 0
        rx0 = w
        rx1 = -1
        row_gx = set()
        row_dgx = set()
        row_hues = {}
        colours = self.colours
        gray = self.gray
        for x, (r, g, b) in enumerate(row):
            if r == br and g == bg_ and b == bb:
                continue
            rx = rx_map[x]
            row_dr[rx] += r - br
            row_dg[rx] += g - bg_
            row_db[rx] += b - bb
            if gray and max(r, g, b) - min(r, g, b) > 8:
                gray = False
            if abs(r - br) > INK_TOL or abs(g - bg_) > INK_TOL or abs(b - bb) > INK_TOL:
                row_ink += 1
                if x < rx0:
                    rx0 = x
                if x > rx1:
                    rx1 = x
                gx = gx_map[x]
                row_gx.add(gx)
                if 0.299 * r + 0.587 * g + 0.114 * b < DARK_LUMA:
                    row_dgx.add(gx)
                colours.add((r >> 4, g >> 4, b >> 4))
                h = hue_bin(r, g, b)
                if h is not None:
                    hk = (cx_map[x], h)
                    row_hues[hk] = row_hues.get(hk, 0) + 1
        self.gray = gray
        summary = (row_ink, rx0, rx1, row_gx, row_dgx, row_hues, row_dr, row_dg, row_db)
        self._last_raw = None
        self._last_summary = summary
        self._apply_summary(y, summary)

    def finish(self):
        hue_strong = [[0] * HUE_GRID for _ in range(HUE_GRID)]
        hue_any = [[0] * HUE_GRID for _ in range(HUE_GRID)]
        for cy in range(HUE_GRID):
            for cx in range(HUE_GRID):
                tot = max(1, self.cell_tot[cy][cx])
                for h in range(12):
                    cnt = self.hcell_cnt[cy][cx][h]
                    if cnt >= 1:
                        hue_any[cy][cx] |= 1 << h
                    if cnt / tot >= 0.015:
                        hue_strong[cy][cx] |= 1 << h
        rgb_grid = [
            [(rs[0] / rs[3], rs[1] / rs[3], rs[2] / rs[3]) if rs[3] else (255.0, 255.0, 255.0) for rs in rrow]
            for rrow in self.rgb_sum
        ]
        bbox = (
            None
            if self.x1 < 0
            else [self.x0 / self.width, self.y0 / self.height, (self.x1 + 1) / self.width, (self.y1 + 1) / self.height]
        )
        return {
            "bg": list(self.bg),
            "bbox": bbox,
            "grid": ["".join(str(v) for v in row) for row in self.grid],
            "dark_grid": ["".join(str(v) for v in row) for row in self.dark],
            "hues": [h / self.ink_count if self.ink_count else 0.0 for h in self.hues],
            "hue_strong": hue_strong,
            "hue_any": hue_any,
            "rgb_grid": rgb_grid,
            "gray": self.gray,
            "colours": len(self.colours),
            "coverage": self.ink_count / (self.width * self.height),
        }


def _corner_bg(corners):
    return max(set(corners), key=lambda c: (corners.count(c), c))


def _bg_regex_for(bg, bpp, has_alpha, gray_invert=False, cmyk=False):
    if cmyk:
        return None
    r, g, b = bg
    if bpp == 4:
        px = bytes((r, g, b, 255)) if has_alpha else None
    elif bpp == 3:
        px = bytes((r, g, b))
    elif bpp == 2 and r == g == b:
        v = 255 - r if gray_invert else r
        px = bytes((v, 255)) if has_alpha else None
    elif bpp == 1 and r == g == b:
        v = 255 - r if gray_invert else r
        px = bytes((v,))
    else:
        px = None
    if px is None:
        return None
    return re.compile(b"(?:" + re.escape(px) + b"){8,}")


def _rgb_at_8(line, x, bpp, has_alpha, gray_invert=False, cmyk=False):
    o = x * bpp
    if bpp == 4:
        if cmyk:
            c, m_, yy, k = line[o], line[o + 1], line[o + 2], line[o + 3]
            return (255 - min(255, c + k), 255 - min(255, m_ + k), 255 - min(255, yy + k))
        return _over_white(line[o], line[o + 1], line[o + 2], line[o + 3] if has_alpha else 255)
    if bpp == 3:
        return (line[o], line[o + 1], line[o + 2])
    if bpp == 2:
        v = 255 - line[o] if gray_invert else line[o]
        return _over_white(v, v, v, line[o + 1] if has_alpha else 255)
    v = 255 - line[o] if gray_invert else line[o]
    return (v, v, v)


def scan_raw_buffer(data, width, height, ncomp, flip=False, rgb_dim=IMG_RGB_GRID):
    """Streaming feature extraction over an 8-bit packed RGB/Gray/CMYK buffer."""
    need = width * height * ncomp
    if width <= 0 or height <= 0 or ncomp not in (1, 3, 4) or len(data) < need:
        return None
    stride = width * ncomp
    cmyk = ncomp == 4
    r0 = (height - 1) * stride if flip else 0
    rN = 0 if flip else (height - 1) * stride
    top = data[r0 : r0 + stride]
    bot = data[rN : rN + stride]
    bg = _corner_bg(
        [
            _rgb_at_8(top, 0, ncomp, False, cmyk=cmyk),
            _rgb_at_8(top, width - 1, ncomp, False, cmyk=cmyk),
            _rgb_at_8(bot, 0, ncomp, False, cmyk=cmyk),
            _rgb_at_8(bot, width - 1, ncomp, False, cmyk=cmyk),
        ]
    )
    bg_re = _bg_regex_for(bg, ncomp, False, cmyk=cmyk)
    acc = _FeatureAcc(width, height, bg, rgb_dim=rgb_dim)
    mv = memoryview(data)
    for y in range(height):
        sy = (height - 1 - y) if flip else y
        acc.feed_packed_8(y, mv[sy * stride : (sy + 1) * stride], ncomp, False, bg_re=bg_re, cmyk=cmyk)
    return acc.finish()


def pixel_features(pixels, width, height, rgb_dim=RGB_GRID):
    """Compute features over a 2D list of (r, g, b) tuples (kept for API/test parity)."""
    corners = [pixels[0][0], pixels[0][width - 1], pixels[height - 1][0], pixels[height - 1][width - 1]]
    bg = _corner_bg(corners)
    acc = _FeatureAcc(width, height, bg, rgb_dim=rgb_dim)
    for y in range(height):
        acc.feed_rgb_row(y, pixels[y])
    return acc.finish()


# ---------------------------------------------------------------- PNG

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _paeth_span(line, prev, bpp, start, end):
    for i in range(start, end):
        a = line[i - bpp] if i >= bpp else 0
        b = prev[i]
        c = prev[i - bpp] if i >= bpp else 0
        p = a + b - c
        pa = p - a if p >= a else a - p
        pb = p - b if p >= b else b - p
        pc = p - c if p >= c else c - p
        if pa <= pb and pa <= pc:
            pr = a
        elif pb <= pc:
            pr = b
        else:
            pr = c
        line[i] = (line[i] + pr) & 0xFF


def _repeat_px(px, length):
    bpp = len(px)
    q, rem = divmod(length, bpp)
    return px * q + px[:rem]


def _unfilter_row(ftype, raw_row, prev, bpp, stride, zeros):
    """Exact sparse unfiltering for one PNG scanline. Returns (bytearray, same_as_prev)."""
    if ftype == 0:
        return bytearray(raw_row), False
    if raw_row == zeros:
        if ftype == 2 or ftype == 4:
            return prev, True
        if ftype == 1:
            return bytearray(stride), False
    if ftype == 2:
        line = bytearray(prev)
        for m in _NONZERO_RUN.finditer(raw_row):
            for i in range(m.start(), m.end()):
                line[i] = (line[i] + raw_row[i]) & 0xFF
        return line, False
    line = bytearray(raw_row)
    if ftype == 1:
        pos = bpp
        for m in _ZERO_RUN.finditer(raw_row):
            a, b = m.start(), m.end()
            if a < bpp:
                a = bpp
            if b <= a:
                continue
            for i in range(pos, a):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
            line[a:b] = _repeat_px(bytes(line[a - bpp : a]), b - a)
            pos = b
        for i in range(pos, stride):
            line[i] = (line[i] + line[i - bpp]) & 0xFF
        return line, False
    if ftype == 3:
        for i in range(stride):
            left = line[i - bpp] if i >= bpp else 0
            line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        return line, False
    if ftype == 4:
        pos = 0
        for m in _ZERO_RUN.finditer(raw_row):
            a, b = m.start(), m.end()
            if a > pos:
                _paeth_span(line, prev, bpp, pos, a)
            if a == 0:
                line[0:b] = prev[0:b]
            elif a >= bpp and line[a - bpp : a] == prev[a - bpp : a]:
                line[a:b] = prev[a:b]
            elif a >= bpp and prev[a:b] == prev[a - bpp : b - bpp]:
                line[a:b] = _repeat_px(bytes(line[a - bpp : a]), b - a)
            else:
                a2 = min(b, a + 2 * bpp)
                _paeth_span(line, prev, bpp, a, a2)
                if a2 < b:
                    if a2 >= bpp and line[a2 - bpp : a2] == prev[a2 - bpp : a2]:
                        line[a2:b] = prev[a2:b]
                    elif a2 >= bpp and prev[a2:b] == prev[a2 - bpp : b - bpp]:
                        line[a2:b] = _repeat_px(bytes(line[a2 - bpp : a2]), b - a2)
                    else:
                        _paeth_span(line, prev, bpp, a2, b)
            pos = b
        if pos < stride:
            _paeth_span(line, prev, bpp, pos, stride)
        return line, False
    raise ValueError("bad PNG filter type %d" % ftype)


def unfilter_png(raw, width, height, bpp_bits):
    """Undo PNG scanline filters. Returns a list of bytearray rows (used by PDF predictor)."""
    bpp = max(1, bpp_bits // 8)
    stride = (width * bpp_bits + 7) // 8
    zeros = bytes(stride)
    rows = []
    prev = bytearray(stride)
    pos = 0
    mv = memoryview(raw)
    for _ in range(height):
        ftype = raw[pos]
        raw_row = mv[pos + 1 : pos + 1 + stride]
        pos += 1 + stride
        line, same = _unfilter_row(ftype, raw_row, prev, bpp, stride, zeros)
        rows.append(bytearray(line) if same else line)
        prev = line
    return rows


def _decode_png_row_general(line, width, color_type, bit_depth, palette, trns):
    if bit_depth == 16:
        samples = [line[i] for i in range(0, len(line), 2)]
    elif bit_depth == 8:
        samples = line
    else:
        per = 8 // bit_depth
        mask = (1 << bit_depth) - 1
        samples = [(byte >> (8 - bit_depth * (k + 1))) & mask for byte in line for k in range(per)]
    if color_type == 0:
        scale = 255 // ((1 << bit_depth) - 1) if bit_depth < 8 else 1
        return [(samples[x] * scale,) * 3 for x in range(width)]
    if color_type == 2:
        return [(samples[3 * x], samples[3 * x + 1], samples[3 * x + 2]) for x in range(width)]
    if color_type == 3:
        out = []
        plen, tlen = len(palette), len(trns)
        for x in range(width):
            idx = samples[x]
            r, g, b = palette[idx] if idx < plen else (0, 0, 0)
            a = trns[idx] if idx < tlen else 255
            out.append(_over_white(r, g, b, a))
        return out
    if color_type == 4:
        return [_over_white(samples[2 * x], samples[2 * x], samples[2 * x], samples[2 * x + 1]) for x in range(width)]
    return [
        _over_white(samples[4 * x], samples[4 * x + 1], samples[4 * x + 2], samples[4 * x + 3]) for x in range(width)
    ]


def _iter_png_raw_rows(idat_chunks, row_bytes, height):
    """Yield exact (ftype, row_bytes) scanlines incrementally via zlib streaming."""
    dc = zlib.decompressobj()
    buf = bytearray()
    pos = 0
    yielded = 0
    chunk_step = max(row_bytes * 4, 65536)
    for chunk in idat_chunks:
        pending = chunk
        while pending and yielded < height:
            out = dc.decompress(pending, chunk_step)
            pending = dc.unconsumed_tail
            if out:
                buf.extend(out)
            while yielded < height and len(buf) - pos >= row_bytes:
                yield buf[pos], bytes(buf[pos + 1 : pos + row_bytes])
                pos += row_bytes
                yielded += 1
            if pos >= 65536:
                del buf[:pos]
                pos = 0
    if yielded < height:
        tail = dc.flush()
        if tail:
            buf.extend(tail)
        while yielded < height and len(buf) - pos >= row_bytes:
            yield buf[pos], bytes(buf[pos + 1 : pos + row_bytes])
            pos += row_bytes
            yielded += 1
    if yielded < height:
        raise ValueError("truncated PNG image data")


def _stream_png_features(idat_chunks, width, height, color_type, bit_depth, channels, palette, trns, bg_override=None):
    bpp_bits = bit_depth * channels
    bpp = max(1, bpp_bits // 8)
    stride = (width * bpp_bits + 7) // 8
    zeros = bytes(stride)
    fast8 = bit_depth == 8 and color_type in (0, 2, 4, 6)
    has_alpha = color_type in (4, 6)
    prev = bytearray(stride)
    acc = None
    c0 = c1 = c2 = c3 = None
    bg_re = None
    for y, (ftype, raw_row) in enumerate(_iter_png_raw_rows(idat_chunks, stride + 1, height)):
        line, same = _unfilter_row(ftype, raw_row, prev, bpp, stride, zeros)
        if y == 0:
            if fast8:
                c0 = _rgb_at_8(line, 0, bpp, has_alpha)
                c1 = _rgb_at_8(line, width - 1, bpp, has_alpha)
            else:
                r0 = _decode_png_row_general(line, width, color_type, bit_depth, palette, trns)
                c0, c1 = r0[0], r0[-1]
            bg = bg_override if bg_override is not None else _corner_bg([c0, c1])
            acc = _FeatureAcc(width, height, bg, rgb_dim=RGB_GRID)
            if fast8:
                bg_re = _bg_regex_for(bg, bpp, has_alpha)
                acc.feed_packed_8(0, line, bpp, has_alpha, bg_re=bg_re)
            else:
                acc.feed_rgb_row(0, r0)
        else:
            if same:
                acc.feed_repeat(y)
            elif fast8:
                acc.feed_packed_8(y, line, bpp, has_alpha, bg_re=bg_re)
            else:
                acc.feed_rgb_row(y, _decode_png_row_general(line, width, color_type, bit_depth, palette, trns))
        if y == height - 1:
            if fast8:
                c2 = _rgb_at_8(line, 0, bpp, has_alpha)
                c3 = _rgb_at_8(line, width - 1, bpp, has_alpha)
            else:
                rN = _decode_png_row_general(line, width, color_type, bit_depth, palette, trns)
                c2, c3 = rN[0], rN[-1]
        prev = line
    true_bg = _corner_bg([c0, c1, c2, c3])
    if bg_override is None and true_bg != acc.bg:
        return _stream_png_features(
            idat_chunks, width, height, color_type, bit_depth, channels, palette, trns, bg_override=true_bg
        )
    return acc.finish()


def parse_png(path, decode=True):
    with open(path, "rb") as fh:
        data = fh.read()
    return parse_png_bytes(data, path, decode)


def parse_png_bytes(data, path="<bytes>", decode=True):
    info = RasterInfo(path, "png")
    if data[:8] != PNG_SIG:
        info.error = "not a PNG file"
        return info
    pos = 8
    idat = []
    palette = []
    trns = b""
    interlace = 0
    while pos + 8 <= len(data):
        length, ctype = struct.unpack(">I4s", data[pos : pos + 8])
        body = data[pos + 8 : pos + 8 + length]
        pos += 12 + length
        if ctype == b"IHDR":
            w, h, bd, ct, _cm, _fm, interlace = struct.unpack(">IIBBBBB", body)
            info.width, info.height, info.bit_depth, info.color_type = w, h, bd, ct
            info.channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}.get(ct)
            info.alpha = ct in (4, 6)
        elif ctype == b"PLTE":
            palette = [tuple(body[i : i + 3]) for i in range(0, len(body) - 2, 3)]
        elif ctype == b"tRNS":
            trns = body
            info.alpha = True
        elif ctype == b"pHYs":
            ppx, ppy, unit = struct.unpack(">IIB", body)
            if unit == 1:
                info.nominal_dpi = ppx * 0.0254
        elif ctype == b"tEXt":
            key, _, val = body.partition(b"\x00")
            info.text[key.decode("latin-1")] = val.decode("latin-1")
        elif ctype == b"iTXt":
            key, _, rest = body.partition(b"\x00")
            comp = rest[0] if rest else 0
            parts = rest[2:].split(b"\x00", 2)
            if len(parts) == 3:
                val = parts[2]
                if comp:
                    try:
                        val = zlib.decompress(val)
                    except zlib.error:
                        val = b""
                info.text[key.decode("latin-1")] = val.decode("utf-8", "replace")
        elif ctype == b"zTXt":
            key, _, rest = body.partition(b"\x00")
            try:
                info.text[key.decode("latin-1")] = zlib.decompress(rest[1:]).decode("latin-1")
            except zlib.error:
                pass
        elif ctype == b"tIME":
            y, mo, d, hh, mi, ss = struct.unpack(">HBBBBB", body)
            info.time = "%04d-%02d-%02dT%02d:%02d:%02dZ" % (y, mo, d, hh, mi, ss)
        elif ctype == b"IDAT":
            idat.append(body)
        elif ctype == b"IEND":
            break
    if info.width is None:
        info.error = "PNG without IHDR"
        return info
    if decode and interlace == 0:
        try:
            info.features = _stream_png_features(
                idat, info.width, info.height, info.color_type, info.bit_depth, info.channels, palette, trns
            )
        except (zlib.error, ValueError, IndexError) as exc:
            info.error = "PNG decode failed: %s" % exc
    return info


# ---------------------------------------------------------------- TIFF

TIFF_TYPES = {1: (1, "B"), 2: (1, "s"), 3: (2, "H"), 4: (4, "I"), 5: (8, "II"), 16: (8, "Q")}
_LZW_BASE = [bytes([i]) for i in range(256)] + [b"", b""]


def _lzw_decode(data):
    out = bytearray()
    out_ext = out.extend
    table = _LZW_BASE.copy()
    tab_app = table.append
    buf = 0
    nbuf = 0
    idx = 0
    dlen = len(data)
    nbits = 9
    mask = 0x1FF
    next_bump = 511
    prev = None
    while True:
        while nbuf < nbits:
            if idx >= dlen:
                return bytes(out)
            buf = (buf << 8) | data[idx]
            idx += 1
            nbuf += 8
        nbuf -= nbits
        code = (buf >> nbuf) & mask
        if code == 256:
            table = _LZW_BASE.copy()
            tab_app = table.append
            nbits = 9
            mask = 0x1FF
            next_bump = 511
            prev = None
            continue
        if code == 257:
            break
        if prev is None:
            entry = table[code]
        elif code < len(table):
            entry = table[code]
            tab_app(prev + entry[:1])
        else:
            entry = prev + prev[:1]
            tab_app(entry)
        out_ext(entry)
        prev = entry
        if len(table) >= next_bump and nbits < 12:
            nbits += 1
            mask = (1 << nbits) - 1
            next_bump = mask
    return bytes(out)


def _packbits_decode(data):
    out = bytearray()
    i = 0
    n_len = len(data)
    while i < n_len:
        n = data[i]
        i += 1
        if n < 128:
            out += data[i : i + n + 1]
            i += n + 1
        elif n > 128:
            out += data[i : i + 1] * (257 - n)
            i += 1
    return bytes(out)


def _decode_tiff_strip(chunk, compression):
    if compression == 1:
        return chunk
    if compression == 5:
        return _lzw_decode(chunk)
    if compression in (8, 32946):
        return zlib.decompress(chunk)
    if compression == 32773:
        return _packbits_decode(chunk)
    raise ValueError("compression %d" % compression)


def _stream_tiff_features(raw, width, height, spp, has_alpha, predictor, gray_invert, bg_override=None):
    stride = width * spp

    def row_at(y):
        line = raw[y * stride : (y + 1) * stride]
        if predictor == 2:
            ba = bytearray(line)
            for i in range(spp, stride):
                ba[i] = (ba[i] + ba[i - spp]) & 0xFF
            return ba
        return line

    if bg_override is None:
        r0 = row_at(0)
        rN = row_at(height - 1)
        bg = _corner_bg(
            [
                _rgb_at_8(r0, 0, spp, has_alpha, gray_invert=gray_invert),
                _rgb_at_8(r0, width - 1, spp, has_alpha, gray_invert=gray_invert),
                _rgb_at_8(rN, 0, spp, has_alpha, gray_invert=gray_invert),
                _rgb_at_8(rN, width - 1, spp, has_alpha, gray_invert=gray_invert),
            ]
        )
    else:
        bg = bg_override
    bg_re = _bg_regex_for(bg, spp, has_alpha, gray_invert=gray_invert)
    acc = _FeatureAcc(width, height, bg, rgb_dim=RGB_GRID)
    mv = memoryview(raw)
    for y in range(height):
        line = mv[y * stride : (y + 1) * stride]
        if predictor == 2:
            ba = bytearray(line)
            for i in range(spp, stride):
                ba[i] = (ba[i] + ba[i - spp]) & 0xFF
            line = ba
        acc.feed_packed_8(y, line, spp, has_alpha, bg_re=bg_re, gray_invert=gray_invert)
    return acc.finish()


def parse_tiff(path, decode=True):
    info = RasterInfo(path, "tiff")
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:2] == b"II":
        e = "<"
    elif data[:2] == b"MM":
        e = ">"
    else:
        info.error = "not a TIFF file"
        return info
    magic, ifd = struct.unpack(e + "HI", data[2:8])
    if magic != 42:
        info.error = "unsupported TIFF variant"
        return info
    tags = {}
    count = struct.unpack(e + "H", data[ifd : ifd + 2])[0]
    for k in range(count):
        off = ifd + 2 + 12 * k
        tag, typ, n = struct.unpack(e + "HHI", data[off : off + 8])
        size, code = TIFF_TYPES.get(typ, (1, "B"))
        total = size * n
        voff = off + 8 if total <= 4 else struct.unpack(e + "I", data[off + 8 : off + 12])[0]
        raw_t = data[voff : voff + total]
        if typ == 2:
            tags[tag] = raw_t.rstrip(b"\0").decode("latin-1", "replace")
        elif typ == 5:
            vals = struct.unpack(e + "%dI" % (2 * n), raw_t)
            tags[tag] = [vals[2 * i] / vals[2 * i + 1] if vals[2 * i + 1] else 0.0 for i in range(n)]
        else:
            tags[tag] = list(struct.unpack(e + "%d%s" % (n, code), raw_t))
    info.width = tags.get(256, [None])[0]
    info.height = tags.get(257, [None])[0]
    bps = tags.get(258, [1])
    info.bit_depth = bps[0]
    info.channels = tags.get(277, [1])[0]
    extra = tags.get(338, [])
    info.alpha = bool(extra)
    unit = tags.get(296, [2])[0]
    xres = tags.get(282, [None])[0]
    if xres:
        info.nominal_dpi = xres * 2.54 if unit == 3 else xres
    if 306 in tags:
        info.time = _tiff_time(tags[306])
    if 305 in tags:
        info.text["Software"] = tags[305]
    if info.width is None or info.height is None:
        info.error = "TIFF without dimensions"
        return info
    compression = tags.get(259, [1])[0]
    if decode and info.bit_depth == 8 and tags.get(284, [1])[0] == 1:
        try:
            strips = [
                _decode_tiff_strip(data[so : so + sc], compression)
                for so, sc in zip(tags.get(273, []), tags.get(279, []))
            ]
            raw = b"".join(strips)
            spp = info.channels
            predictor = tags.get(317, [1])[0]
            photometric = tags.get(262, [2])[0]
            info.features = _stream_tiff_features(
                raw, info.width, info.height, spp, bool(extra), predictor, photometric == 0 and spp < 3
            )
        except (ValueError, IndexError, zlib.error) as exc:
            info.error = "TIFF decode failed: %s" % exc
    return info


def _tiff_time(s):
    try:
        d, t = s.strip().split(" ")
        y, mo, dd = d.split(":")
        return "%s-%s-%sT%s" % (y, mo, dd, t)
    except ValueError:
        return None


# ---------------------------------------------------------------- JPEG


def parse_jpeg(path, decode=True):
    info = RasterInfo(path, "jpeg")
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:2] != b"\xff\xd8":
        info.error = "not a JPEG file"
        return info
    pos = 2
    while pos + 4 <= len(data):
        if data[pos] != 0xFF:
            pos += 1
            continue
        marker = data[pos + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        length = struct.unpack(">H", data[pos + 2 : pos + 4])[0]
        seg = data[pos + 4 : pos + 2 + length]
        if marker == 0xE0 and seg[:5] == b"JFIF\0":
            unit, xd = seg[7], struct.unpack(">H", seg[8:10])[0]
            if unit == 1:
                info.nominal_dpi = float(xd)
            elif unit == 2:
                info.nominal_dpi = xd * 2.54
        elif marker in (0xC0, 0xC1, 0xC2):
            info.bit_depth = seg[0]
            info.height, info.width = struct.unpack(">HH", seg[1:5])
            info.channels = seg[5]
            break
        pos += 2 + length
    if info.width is None:
        info.error = "JPEG without frame header"
    return info


def parse_raster(path, decode=True):
    ext = path.rsplit(".", 1)[-1].lower()
    if ext == "png":
        return parse_png(path, decode)
    if ext in ("tif", "tiff"):
        return parse_tiff(path, decode)
    return parse_jpeg(path, decode)
