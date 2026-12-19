"""Vector container parsing: EPS/PS, PDF/AI and SVG.

Each parser returns a VectorInfo with the page box, a coarse occupancy grid of
painted marks, painted colours, text strings, embedded raster images and font
embedding status.
"""
from __future__ import annotations

import base64
import math
import re
import struct
import zlib

from .geometry import IDENTITY, Canvas, apply, glyph_char, is_white, mat_mul
from .raster import IMG_RGB_GRID, _over_white, parse_png_bytes, pixel_features


class VectorInfo:
    def __init__(self, path, fmt):
        self.path = path
        self.format = fmt
        self.box = None
        self.box_exact = True
        self.creator = None
        self.time = None
        self.texts = []
        self.texts_reliable = True
        self.images = []
        self.canvas = None
        self.paths = 0
        self.glyphs = 0
        self.fonts_missing = []
        self.inkscape = False
        self.error = None

    def to_dict(self):
        c = self.canvas
        return {
            "format": self.format,
            "box": self.box,
            "box_exact": self.box_exact,
            "creator": self.creator,
            "time": self.time,
            "texts": list(self.texts),
            "texts_reliable": self.texts_reliable,
            "images": [dict(i) for i in self.images],
            "grid": c.grid() if c else None,
            "hues": sorted(c.hues) if c else [],
            "saturated": c.saturated if c else False,
            "paths": self.paths,
            "glyphs": self.glyphs,
            "fonts_missing": list(self.fonts_missing),
            "inkscape": self.inkscape,
            "error": self.error,
        }


def _image_features(data, w, h, ncomp, flip=False):
    """Pixel features of an 8-bit embedded image given raw sample bytes."""
    need = w * h * ncomp
    if w <= 0 or h <= 0 or ncomp not in (1, 3, 4) or len(data) < need:
        return None
    pixels = []
    for y in range(h):
        row = []
        base = y * w * ncomp
        for x in range(w):
            o = base + x * ncomp
            if ncomp == 1:
                v = data[o]
                row.append((v, v, v))
            elif ncomp == 3:
                row.append((data[o], data[o + 1], data[o + 2]))
            else:
                c, m, yy, k = data[o : o + 4]
                row.append((255 - min(255, c + k), 255 - min(255, m + k), 255 - min(255, yy + k)))
        pixels.append(row)
    if flip:
        pixels.reverse()
    return pixel_features(pixels, w, h, rgb_dim=IMG_RGB_GRID)


def _place_image(canvas, info, ctm, w, h, feats, flip=False):
    corners = [apply(ctm, 0, 0), apply(ctm, 1, 0), apply(ctm, 0, 1), apply(ctm, 1, 1)]
    xs = [p[0] for p in corners]
    ys = [p[1] for p in corners]
    box = [min(xs), min(ys), max(xs), max(ys)]
    info.images.append({"w": w, "h": h, "box": box, "features": feats})
    if feats and canvas is not None:
        x0, y0, x1, y1 = box
        bw, bh = x1 - x0, y1 - y0
        g = len(feats["grid"])
        dark_g = feats.get("dark_grid")
        old_dark, old_hue = canvas._cur_dark, canvas._cur_hue
        for gy, row in enumerate(feats["grid"]):
            drow = dark_g[gy] if dark_g else None
            for gx, v in enumerate(row):
                if v != "1":
                    continue
                canvas._cur_dark = drow is not None and drow[gx] == "1"
                canvas._cur_hue = None
                for fx, fy in ((0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75), (0.5, 0.5)):
                    u = (gx + fx) / g
                    v_top = (gy + fy) / g
                    py = y0 + (v_top if canvas.y_down else 1.0 - v_top) * bh
                    canvas.point(x0 + u * bw, py)
        hgrid = feats.get("hue_any") or feats.get("hue_strong")
        if hgrid:
            hc = len(hgrid)
            for hy in range(hc):
                for hx in range(hc):
                    mask = hgrid[hy][hx]
                    if not mask:
                        continue
                    for fx, fy in ((0.25, 0.25), (0.75, 0.25), (0.25, 0.75), (0.75, 0.75), (0.5, 0.5)):
                        u = (hx + fx) / hc
                        v_top = (hy + fy) / hc
                        py = y0 + (v_top if canvas.y_down else 1.0 - v_top) * bh
                        c = canvas._cell(x0 + u * bw, py)
                        if c:
                            for hb in range(12):
                                if mask & (1 << hb):
                                    canvas.mark_cell(c[0], c[1], dark=False, hue=hb)
        canvas._cur_dark, canvas._cur_hue = old_dark, old_hue
        for hb, frac in enumerate(feats["hues"]):
            if frac >= 0.02:
                canvas.hues.add(hb)
                canvas.saturated = True


# ================================================================ PostScript


class Proc(list):
    pass


class OpRef:
    def __init__(self, name):
        self.name = name


class Mark:
    pass


class PSDict(dict):
    pass


_PS_DELIM = b"()<>[]{}/% \t\r\n\f\x00"
_NUM_RE = re.compile(rb"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")


class PSLexer:
    def __init__(self, data, pos=0):
        self.data = data
        self.pos = pos

    def next(self):
        d = self.data
        n = len(d)
        p = self.pos
        while p < n:
            c = d[p]
            if c in b" \t\r\n\f\x00":
                p += 1
            elif c == 0x25:  # %
                e = d.find(b"\n", p)
                p = n if e < 0 else e + 1
            else:
                break
        if p >= n:
            self.pos = p
            return None
        c = d[p : p + 1]
        if c == b"(":
            depth = 0
            out = bytearray()
            i = p
            while i < n:
                ch = d[i]
                if ch == 0x5C and i + 1 < n:
                    nxt = d[i + 1 : i + 2]
                    esc = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"(": b"(", b")": b")", b"\\": b"\\"}
                    out += esc.get(nxt, nxt)
                    i += 2
                    continue
                if ch == 0x28:
                    depth += 1
                    if depth > 1:
                        out.append(ch)
                elif ch == 0x29:
                    depth -= 1
                    if depth == 0:
                        i += 1
                        break
                    out.append(ch)
                else:
                    out.append(ch)
                i += 1
            self.pos = i
            return ("str", bytes(out))
        if d[p : p + 2] in (b"<<", b">>"):
            self.pos = p + 2
            return ("op", d[p : p + 2].decode())
        if c == b"<":
            e = d.find(b">", p)
            e = n if e < 0 else e
            hexs = re.sub(rb"\s", b"", d[p + 1 : e])
            if len(hexs) % 2:
                hexs += b"0"
            self.pos = e + 1
            try:
                return ("str", bytes.fromhex(hexs.decode("ascii")))
            except ValueError:
                return ("str", b"")
        if c in (b"[", b"]", b"{", b"}"):
            self.pos = p + 1
            return ("op", c.decode())
        lit = False
        if c == b"/":
            lit = True
            p += 1
        e = p
        while e < n and d[e] not in _PS_DELIM:
            e += 1
        if e == p and lit:
            self.pos = p
            return ("name", "")
        tok = d[p:e]
        self.pos = e
        if lit:
            return ("name", tok.decode("latin-1"))
        if _NUM_RE.match(tok):
            return ("num", float(tok))
        return ("op", tok.decode("latin-1"))


def _read_proc(lex):
    out = Proc()
    while True:
        t = lex.next()
        if t is None or t == ("op", "}"):
            return out
        if t == ("op", "{"):
            out.append(("proc", _read_proc(lex)))
        else:
            out.append(t)


class PSInterp:
    MAX_STEPS = 3_000_000

    def __init__(self, info, data, start):
        self.info = info
        self.lex = PSLexer(data, start)
        self.stack = []
        self.dstack = [PSDict()]
        self.ctm = list(IDENTITY)
        self.colour = (0.0, 0.0, 0.0)
        self.font_size = 10.0
        self.path = []
        self.sub = []
        self.cur = None
        self.painted = False
        self.gstack = []
        self.text_buf = []
        self.last_glyph = None
        self.fonts_used = set()
        self.fonts_defined = set()
        self.steps = 0
        self.depth = 0

    # -- helpers
    def pop_num(self):
        v = self.stack.pop() if self.stack else 0.0
        return v if isinstance(v, float) else 0.0

    def pop_nums(self, n):
        vals = [self.pop_num() for _ in range(n)]
        vals.reverse()
        return vals

    def lookup(self, name):
        for d in reversed(self.dstack):
            if name in d:
                return d[name], True
        return None, False

    def flush_text(self):
        if self.text_buf:
            s = "".join(self.text_buf).strip()
            if s:
                self.info.texts.append(s)
            self.text_buf = []
        self.last_glyph = None

    def run(self):
        while True:
            t = self.lex.next()
            if t is None:
                break
            self.exec_token(t)
            if self.steps > self.MAX_STEPS:
                break
        self.flush_text()

    def exec_token(self, t):
        self.steps += 1
        kind, val = t
        if kind == "num" or kind == "str":
            self.stack.append(val)
        elif kind == "name":
            self.stack.append(("name", val))
        elif kind == "proc":
            self.stack.append(val)
        elif kind == "op":
            if val == "{":
                self.stack.append(_read_proc(self.lex))
            else:
                self.exec_name(val)

    def exec_proc(self, proc):
        if self.depth > 40:
            return
        self.depth += 1
        for t in proc:
            if t[0] == "proc":
                self.stack.append(t[1])
            else:
                self.exec_token(t)
            if self.steps > self.MAX_STEPS:
                break
        self.depth -= 1

    def exec_name(self, name):
        val, found = self.lookup(name)
        if found:
            if isinstance(val, Proc):
                self.exec_proc(val)
            elif isinstance(val, OpRef):
                self.builtin(val.name)
            else:
                self.stack.append(val)
            return
        self.builtin(name)

    # -- painting
    def add_point(self, x, y):
        p = apply(self.ctm, x, y)
        self.sub.append(p)
        self.cur = (x, y)

    def moveto(self, x, y):
        if self.painted:
            self.path, self.sub, self.painted = [], [], False
        if self.sub:
            self.path.append(self.sub)
        self.sub = []
        self.add_point(x, y)

    def all_subpaths(self):
        subs = list(self.path)
        if self.sub:
            subs.append(self.sub)
        return subs

    def paint(self, fill):
        canvas = self.info.canvas
        if not is_white(self.colour):
            canvas.colour(self.colour)
            for sub in self.all_subpaths():
                if fill:
                    canvas.polygon(sub)
                for a, b in zip(sub, sub[1:]):
                    canvas.segment(a, b)
                if len(sub) == 1:
                    canvas.point(*sub[0])
            canvas.marks += 1
        self.info.paths += 1
        self.painted = True

    def glyph(self, ch):
        x, y = self.cur if self.cur else (0.0, 0.0)
        fs = self.font_size
        canvas = self.info.canvas
        p0 = apply(self.ctm, x, y)
        p1 = apply(self.ctm, x + 1.0, y)
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        scale = math.hypot(dx, dy)
        if scale > 1e-9:
            ux, uy = dx / scale, dy / scale
            fs_p = max(1.0, fs * scale)
        else:
            ux, uy, fs_p = 1.0, 0.0, max(1.0, fs)
        if self.last_glyph is not None:
            ex, ey, lux, luy, lfs = self.last_glyph
            vx, vy = p0[0] - ex, p0[1] - ey
            along = vx * lux + vy * luy
            perp = abs(-vx * luy + vy * lux)
            same_dir = ux * lux + uy * luy > 0.98 and 0.65 <= fs_p / lfs <= 1.55
            if same_dir and perp <= 0.45 * max(fs_p, lfs) and -0.45 * lfs <= along <= 0.55 * lfs:
                pass
            elif same_dir and perp <= 0.45 * max(fs_p, lfs) and 0.55 * lfs < along <= 1.8 * lfs:
                self.text_buf.append(" ")
            else:
                self.flush_text()
        if not is_white(self.colour):
            canvas.colour(self.colour)
            for gx_, gy_ in ((0, 0), (0.6, 0), (0, 0.7), (0.6, 0.7), (0.3, 0.35)):
                canvas.point(*apply(self.ctm, x + gx_ * fs, y + gy_ * fs))
        adv_local = 0.6 * fs
        self.cur = (x + adv_local, y)
        self.last_glyph = (p0[0] + ux * adv_local * max(scale, 1e-9), p0[1] + uy * adv_local * max(scale, 1e-9), ux, uy, fs_p)
        if ch:
            self.text_buf.append(ch)
        self.info.glyphs += 1

    # -- images
    def read_inline(self, nbytes, filters):
        d = self.lex.data
        p = self.lex.pos
        while p < len(d) and d[p] in b" \t\r\n":
            p += 1
        if "ASCII85Decode" in filters:
            e = d.find(b"~>", p)
            e = len(d) if e < 0 else e
            raw = _a85(d[p:e])
            self.lex.pos = e + 2
        elif "hex" in filters or "ASCIIHexDecode" in filters:
            out = bytearray()
            i = p
            pend = None
            while i < len(d) and len(out) < nbytes:
                ch = d[i]
                i += 1
                v = _HEXVAL.get(ch)
                if v is None:
                    if ch == 0x3E:  # '>'
                        break
                    if ch in b" \t\r\n":
                        continue
                    break
                if pend is None:
                    pend = v
                else:
                    out.append(pend * 16 + v)
                    pend = None
            raw = bytes(out)
            self.lex.pos = i
        else:
            raw = d[p : p + nbytes]
            self.lex.pos = p + nbytes
        if "FlateDecode" in filters:
            try:
                raw = zlib.decompress(raw)
            except zlib.error:
                raw = b""
        return raw

    def do_image(self, w, h, bps, mat, src, ncomp):
        w, h = int(w), int(h)
        filters = []
        if isinstance(src, Proc):
            names = [t[1] for t in src if t[0] in ("op", "name")]
            if "currentfile" in names:
                if "readhexstring" in names:
                    filters = ["hex"]
                elif "readstring" in names:
                    filters = ["bin"]
        elif isinstance(src, tuple) and src and src[0] == "filter":
            filters = list(src[1])
        v_row0 = 0.0 if (mat and len(mat) == 6 and mat[3] > 0) else 1.0
        flip = apply(self.ctm, 0.0, v_row0)[1] < apply(self.ctm, 0.0, 1.0 - v_row0)[1]
        feats = None
        if filters:
            nbytes = (w * ncomp * int(bps) + 7) // 8 * h
            raw = self.read_inline(nbytes, filters)
            if int(bps) == 8:
                feats = _image_features(raw, w, h, ncomp, flip)
        _place_image(self.info.canvas, self.info, self.ctm, w, h, feats, flip)

    # -- operators
    def builtin(self, op):  # noqa: C901 - dispatch table
        st = self.stack
        if op in ("moveto",):
            x, y = self.pop_nums(2)
            self.moveto(x, y)
        elif op == "rmoveto":
            dx, dy = self.pop_nums(2)
            cx, cy = self.cur or (0.0, 0.0)
            self.moveto(cx + dx, cy + dy)
        elif op == "lineto":
            x, y = self.pop_nums(2)
            self.add_point(x, y)
        elif op == "rlineto":
            dx, dy = self.pop_nums(2)
            cx, cy = self.cur or (0.0, 0.0)
            self.add_point(cx + dx, cy + dy)
        elif op == "curveto":
            v = self.pop_nums(6)
            self.add_point(v[0], v[1])
            self.add_point(v[2], v[3])
            self.add_point(v[4], v[5])
        elif op == "rcurveto":
            v = self.pop_nums(6)
            cx, cy = self.cur or (0.0, 0.0)
            for i in range(0, 6, 2):
                self.add_point(cx + v[i], cy + v[i + 1])
        elif op == "arc" or op == "arcn":
            x, y, r, _a1, _a2 = self.pop_nums(5)
            if self.painted:
                self.path, self.sub, self.painted = [], [], False
            for dx, dy in ((r, 0), (0, r), (-r, 0), (0, -r), (r, 0)):
                self.add_point(x + dx, y + dy)
        elif op == "closepath":
            if self.sub:
                self.sub.append(self.sub[0])
        elif op == "newpath":
            self.path, self.sub, self.painted = [], [], False
        elif op in ("fill", "eofill"):
            self.paint(True)
        elif op == "stroke":
            self.paint(False)
        elif op in ("rectfill", "rectstroke"):
            x, y, w, h = self.pop_nums(4)
            saved = (self.path, self.sub, self.painted)
            self.path, self.sub, self.painted = [], [], False
            self.moveto(x, y)
            self.add_point(x + w, y)
            self.add_point(x + w, y + h)
            self.add_point(x, y + h)
            self.add_point(x, y)
            self.paint(op == "rectfill")
            self.path, self.sub, self.painted = saved
        elif op == "rectclip":
            x, y, w, h = self.pop_nums(4)
            pts = [apply(self.ctm, x, y), apply(self.ctm, x + w, y), apply(self.ctm, x + w, y + h), apply(self.ctm, x, y + h)]
            self.info.canvas.intersect_clip([min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)])
        elif op == "translate":
            tx, ty = self.pop_nums(2)
            self.ctm = mat_mul([1, 0, 0, 1, tx, ty], self.ctm)
        elif op == "scale":
            sx, sy = self.pop_nums(2)
            self.ctm = mat_mul([sx, 0, 0, sy, 0, 0], self.ctm)
        elif op == "rotate":
            a = math.radians(self.pop_num())
            self.ctm = mat_mul([math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0, 0], self.ctm)
        elif op == "concat":
            m = st.pop() if st else None
            if isinstance(m, list) and len(m) == 6:
                self.ctm = mat_mul([float(v) if isinstance(v, float) else 0.0 for v in m], self.ctm)
        elif op == "gsave":
            cb = list(self.info.canvas.clip_box) if self.info.canvas.clip_box is not None else None
            self.gstack.append((list(self.ctm), self.colour, self.font_size, list(self.path), list(self.sub), self.cur, self.painted, cb))
        elif op == "grestore":
            if self.gstack:
                self.ctm, self.colour, self.font_size, self.path, self.sub, self.cur, self.painted, cb = self.gstack.pop()
                self.info.canvas.clip_box = cb
        elif op == "setgray":
            g = self.pop_num()
            self.colour = (g, g, g)
        elif op == "setrgbcolor":
            self.colour = tuple(self.pop_nums(3))
        elif op == "setcmykcolor":
            c, m, y, k = self.pop_nums(4)
            self.colour = (1 - min(1, c + k), 1 - min(1, m + k), 1 - min(1, y + k))
        elif op == "selectfont":
            size = st.pop() if st else 10.0
            name = st.pop() if st else None
            self.font_size = size if isinstance(size, float) else 10.0
            if isinstance(name, tuple):
                self.fonts_used.add(name[1])
        elif op == "findfont":
            name = st.pop() if st else None
            if isinstance(name, tuple):
                self.fonts_used.add(name[1])
            st.append(("font", 10.0))
        elif op == "scalefont":
            size = self.pop_num()
            if st:
                st.pop()
            st.append(("font", size))
        elif op == "setfont":
            f = st.pop() if st else None
            if isinstance(f, tuple) and f[0] == "font":
                self.font_size = f[1]
        elif op == "glyphshow":
            name = st.pop() if st else None
            if isinstance(name, tuple):
                self.glyph(glyph_char(name[1]))
        elif op in ("show", "ashow", "widthshow"):
            s = st.pop() if st else b""
            if isinstance(s, bytes):
                for ch in s.decode("latin-1"):
                    self.glyph(ch)
        elif op == "image":
            if st and isinstance(st[-1], PSDict):
                dct = st.pop()
                w, h = dct.get("Width", 0.0), dct.get("Height", 0.0)
                mat = dct.get("ImageMatrix")
                ncomp = 3 if self.colour_space_ncomp == 3 else self.colour_space_ncomp
                self.do_image(w, h, dct.get("BitsPerComponent", 8.0), mat, dct.get("DataSource"), ncomp)
            else:
                src = st.pop() if st else None
                mat = st.pop() if st else None
                bps, = self.pop_nums(1)
                w, h = self.pop_nums(2)
                self.do_image(w, h, bps, mat, src, 1)
        elif op == "colorimage":
            ncomp = int(self.pop_num())
            multi = st.pop() if st else False
            nsrc = ncomp if multi is True else 1
            srcs = [st.pop() if st else None for _ in range(nsrc)]
            mat = st.pop() if st else None
            bps, = self.pop_nums(1)
            w, h = self.pop_nums(2)
            self.do_image(w, h, bps, mat, srcs[-1], ncomp)
        elif op == "imagemask":
            if st and isinstance(st[-1], PSDict):
                st.pop()
            else:
                for _ in range(5):
                    if st:
                        st.pop()
        elif op == "setcolorspace":
            cs = st.pop() if st else None
            name = cs[1] if isinstance(cs, tuple) else (cs[0][1] if isinstance(cs, list) and cs and isinstance(cs[0], tuple) else "")
            self.colour_space_ncomp = {"DeviceRGB": 3, "DeviceGray": 1, "DeviceCMYK": 4}.get(name, 3)
        elif op == "filter":
            name = st.pop() if st else None
            src = st.pop() if st else None
            chain = list(src[1]) if isinstance(src, tuple) and src and src[0] == "filter" else []
            if isinstance(name, tuple):
                chain.append(name[1])
            st.append(("filter", chain))
        elif op == "currentfile":
            st.append(("filter", []))
        elif op == "def":
            val = st.pop() if st else None
            key = st.pop() if st else None
            if isinstance(key, tuple) and key[0] == "name":
                self.dstack[-1][key[1]] = val
                if key[1] == "FontName" and isinstance(val, tuple):
                    self.fonts_defined.add(val[1])
        elif op == "load":
            key = st.pop() if st else None
            if isinstance(key, tuple):
                v, found = self.lookup(key[1])
                st.append(v if found else OpRef(key[1]))
        elif op == "bind":
            pass
        elif op == "dict":
            self.pop_num()
            st.append(PSDict())
        elif op == "begin":
            d = st.pop() if st else None
            self.dstack.append(d if isinstance(d, PSDict) else PSDict())
        elif op == "end":
            if len(self.dstack) > 1:
                self.dstack.pop()
        elif op == "currentdict":
            st.append(self.dstack[-1])
        elif op == "definefont":
            f = st.pop() if st else None
            key = st.pop() if st else None
            if isinstance(key, tuple):
                self.fonts_defined.add(key[1])
            st.append(f)
        elif op == "[" or op == "<<":
            st.append(Mark())
        elif op == "]":
            items = []
            while st and not isinstance(st[-1], Mark):
                items.append(st.pop())
            if st:
                st.pop()
            items.reverse()
            st.append(items)
        elif op == ">>":
            items = []
            while st and not isinstance(st[-1], Mark):
                items.append(st.pop())
            if st:
                st.pop()
            items.reverse()
            d = PSDict()
            for i in range(0, len(items) - 1, 2):
                if isinstance(items[i], tuple):
                    d[items[i][1]] = items[i + 1]
            st.append(d)
        elif op == "pop":
            if st:
                st.pop()
        elif op == "dup":
            if st:
                st.append(st[-1])
        elif op == "exch":
            if len(st) >= 2:
                st[-1], st[-2] = st[-2], st[-1]
        elif op == "exec":
            p = st.pop() if st else None
            if isinstance(p, Proc):
                self.exec_proc(p)
        elif op == "repeat":
            p = st.pop() if st else None
            n = int(self.pop_num())
            if isinstance(p, Proc):
                for _ in range(max(0, min(n, 10000))):
                    self.exec_proc(p)
        elif op in ("if",):
            if st:
                st.pop()
            if st:
                st.pop()
        elif op == "ifelse":
            for _ in range(3):
                if st:
                    st.pop()
        elif op in ("string",):
            n = int(self.pop_num())
            st.append(b"\0" * max(0, min(n, 1 << 20)))
        elif op == "showpage":
            self.flush_text()
        elif op in ("setlinewidth", "setlinejoin", "setlinecap", "setmiterlimit", "setflat"):
            self.pop_num()
        elif op == "setdash":
            if st:
                st.pop()
            if st:
                st.pop()
        elif op in ("clip", "eoclip"):
            pts = [p for sub in self.all_subpaths() for p in sub]
            if len(pts) >= 2:
                self.info.canvas.intersect_clip([min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)])
        elif op in ("true", "false"):
            if op == "true":
                st.append(True)
            elif op == "false":
                st.append(False)

    colour_space_ncomp = 3


_HEXVAL = {c: int(chr(c), 16) for c in b"0123456789abcdefABCDEF"}


def _a85(data):
    out = bytearray()
    group = []
    for ch in data:
        if ch in b" \t\r\n":
            continue
        if ch == 0x7A and not group:  # z
            out += b"\0\0\0\0"
            continue
        if ch < 33 or ch > 117:
            continue
        group.append(ch - 33)
        if len(group) == 5:
            v = 0
            for g in group:
                v = v * 85 + g
            out += struct.pack(">I", v & 0xFFFFFFFF)
            group = []
    if group:
        n = len(group)
        group += [84] * (5 - n)
        v = 0
        for g in group:
            v = v * 85 + g
        out += struct.pack(">I", v & 0xFFFFFFFF)[: n - 1]
    return bytes(out)


_BBOX_RE = re.compile(rb"^%%BoundingBox:\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", re.M)
_HIRES_RE = re.compile(rb"^%%HiResBoundingBox:\s*([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)\s+([-\d.]+)", re.M)


def parse_eps(path):
    info = VectorInfo(path, "eps")
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:4] == b"\xc5\xd0\xd3\xc6":
        off, length = struct.unpack("<II", data[4:12])
        data = data[off : off + length]
    if not data.startswith(b"%!"):
        info.error = "not a PostScript file"
        return info
    m = _HIRES_RE.search(data)
    if m:
        info.box = [float(v) for v in m.groups()]
    else:
        m = _BBOX_RE.search(data)
        if m:
            info.box = [float(v) for v in m.groups()]
            info.box_exact = False
    if info.box is None or info.box[2] <= info.box[0] or info.box[3] <= info.box[1]:
        info.error = "missing %%BoundingBox"
        return info
    m = re.search(rb"^%%Creator:\s*(.*)$", data, re.M)
    if m:
        info.creator = m.group(1).strip().decode("latin-1")
    m = re.search(rb"^%%CreationDate:\s*(.*)$", data, re.M)
    if m:
        info.time = parse_date(m.group(1).strip().decode("latin-1"))
    info.canvas = Canvas(info.box)
    start = 0
    interp = PSInterp(info, data, start)
    for m in re.finditer(rb"^%%(?:BeginResource:\s*font|BeginFont:)\s*(\S+)", data, re.M):
        interp.fonts_defined.add(m.group(1).decode("latin-1"))
    interp.run()
    info.fonts_missing = sorted(f for f in interp.fonts_used if f not in interp.fonts_defined)
    return info


# ================================================================ PDF


class PDFRef:
    def __init__(self, num):
        self.num = num

    def __repr__(self):
        return "R%d" % self.num


_PDF_WS = b" \t\r\n\f\x00"
_PDF_DELIM = b"()<>[]{}/% \t\r\n\f\x00"


def pdf_parse(data, pos=0):
    """Parse one PDF object starting at pos. Returns (value, newpos)."""
    n = len(data)
    while pos < n:
        if data[pos] in _PDF_WS:
            pos += 1
        elif data[pos] == 0x25:
            e = data.find(b"\n", pos)
            pos = n if e < 0 else e + 1
        else:
            break
    if pos >= n:
        return None, pos
    c = data[pos : pos + 1]
    if data[pos : pos + 2] == b"<<":
        pos += 2
        d = {}
        while True:
            key, pos = pdf_parse(data, pos)
            if key is None or key == ">>":
                return d, pos
            val, pos = pdf_parse(data, pos)
            if isinstance(key, tuple):
                d[key[1]] = val
    if data[pos : pos + 2] == b">>":
        return ">>", pos + 2
    if c == b"[":
        pos += 1
        arr = []
        while True:
            v, pos = pdf_parse(data, pos)
            if v is None or v == "]":
                return arr, pos
            arr.append(v)
    if c == b"]":
        return "]", pos + 1
    if c == b"/":
        e = pos + 1
        while e < n and data[e] not in _PDF_DELIM:
            e += 1
        return ("name", data[pos + 1 : e].decode("latin-1")), e
    if c == b"(":
        lex = PSLexer(data, pos)
        t = lex.next()
        return t[1], lex.pos
    if c == b"<":
        e = data.find(b">", pos)
        hexs = re.sub(rb"\s", b"", data[pos + 1 : e])
        if len(hexs) % 2:
            hexs += b"0"
        try:
            return bytes.fromhex(hexs.decode("ascii")), e + 1
        except ValueError:
            return b"", e + 1
    e = pos
    while e < n and data[e] not in _PDF_DELIM:
        e += 1
    tok = data[pos:e]
    if _NUM_RE.match(tok):
        # indirect reference?
        m = re.match(rb"\s+(\d+)\s+R(?![A-Za-z])", data[e : e + 24])
        if m and b"." not in tok:
            return PDFRef(int(tok)), e + m.end()
        return float(tok), e
    if tok == b"true":
        return True, e
    if tok == b"false":
        return False, e
    if tok == b"null":
        return None, e
    return tok.decode("latin-1"), max(e, pos + 1)


class PDFDoc:
    def __init__(self, data):
        self.data = data
        self.objs = {}
        self.streams = {}
        for m in re.finditer(rb"(?<![0-9])(\d+)\s+(\d+)\s+obj\b", data):
            num = int(m.group(1))
            val, p = pdf_parse(data, m.end())
            self.objs[num] = val
            sm = re.match(rb"\s*stream\r?\n", data[p : p + 20])
            if sm and isinstance(val, dict):
                s = p + sm.end()
                length = val.get("Length")
                if isinstance(length, float) and data[s + int(length) : s + int(length) + 20].lstrip().startswith(b"endstream"):
                    raw = data[s : s + int(length)]
                else:
                    e = data.find(b"endstream", s)
                    raw = data[s:e].rstrip(b"\r\n") if e > 0 else b""
                self.streams[num] = raw
        for num, val in list(self.objs.items()):
            if isinstance(val, dict) and val.get("Type") == ("name", "ObjStm"):
                try:
                    body = self.decode(num)
                    first = int(val.get("First", 0))
                    head = body[:first].split()
                    for i in range(0, len(head) - 1, 2):
                        onum, off = int(head[i]), int(head[i + 1])
                        if onum not in self.objs:
                            self.objs[onum], _ = pdf_parse(body, first + off)
                except (ValueError, zlib.error):
                    pass

    def get(self, v):
        seen = 0
        while isinstance(v, PDFRef) and seen < 20:
            v = self.objs.get(v.num)
            seen += 1
        return v

    def decode(self, num):
        raw = self.streams.get(num, b"")
        d = self.objs.get(num) or {}
        filters = self.get(d.get("Filter"))
        if filters is None:
            filters = []
        elif not isinstance(filters, list):
            filters = [filters]
        parms = self.get(d.get("DecodeParms"))
        for f in filters:
            name = f[1] if isinstance(f, tuple) else ""
            if name in ("FlateDecode", "Fl"):
                try:
                    raw = zlib.decompressobj().decompress(raw)
                except zlib.error:
                    return b""
            elif name in ("ASCIIHexDecode", "AHx"):
                raw = bytes.fromhex(re.sub(rb"[^0-9A-Fa-f]", b"", raw.split(b">")[0]).decode() + ("0" if len(re.sub(rb"[^0-9A-Fa-f]", b"", raw.split(b">")[0])) % 2 else ""))
            elif name in ("ASCII85Decode", "A85"):
                raw = _a85(raw.split(b"~>")[0])
            elif name in ("LZWDecode", "LZW"):
                from .raster import _lzw_decode

                raw = _lzw_decode(raw)
            else:
                return None
        if isinstance(parms, list):
            parms = parms[0] if parms else None
        if isinstance(parms, dict) and (parms.get("Predictor") or 1) >= 10:
            cols = int(parms.get("Columns", 1))
            colors = int(parms.get("Colors", 1))
            bpc = int(parms.get("BitsPerComponent", 8))
            from .raster import unfilter_png

            stride = (cols * colors * bpc + 7) // 8
            rows = unfilter_png(raw, cols, len(raw) // (stride + 1), colors * bpc)
            raw = b"".join(bytes(r) for r in rows)
        return raw


def pdf_date(s):
    m = re.match(r"D:(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?([Zz+\-])?(\d{2})?'?(\d{2})?", s)
    if not m:
        return None
    y, mo, d, hh, mi, ss, tz, th, tm = m.groups()
    base = "%s-%s-%sT%s:%s:%s" % (y, mo or "01", d or "01", hh or "00", mi or "00", ss or "00")
    if tz in ("Z", "z"):
        return base + "Z"
    if tz in ("+", "-"):
        return base + "%s%s:%s" % (tz, th or "00", tm or "00")
    return base


_MONTHS = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}


def parse_date(s):
    """Normalise embedded dates to ISO 8601 ('...Z' or offset when known, naive otherwise)."""
    s = s.strip().strip("()")
    if s.startswith("D:"):
        return pdf_date(s)
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(Z|[+-]\d{2}:?\d{2})?", s)
    if m:
        y, mo, d, hh, mi, ss, tz = m.groups()
        base = "%s-%s-%sT%s:%s:%s" % (y, mo, d, hh, mi, ss)
        if tz:
            base += "Z" if tz == "Z" else tz[:3] + ":" + tz[-2:]
        return base
    m = re.match(r"\w{3}\s+(\w{3})\s+(\d{1,2})\s+(\d{2}):(\d{2}):(\d{2})\s+(\d{4})", s)
    if m and m.group(1) in _MONTHS:
        mo, d, hh, mi, ss, y = m.groups()
        return "%s-%02d-%02dT%s:%s:%s" % (y, _MONTHS[mo], int(d), hh, mi, ss)
    return None


_PDF_OPS_RE = re.compile(rb"")


def _content_tokens(data):
    lex = PSLexer(data)
    while True:
        t = lex.next()
        if t is None:
            return
        if t[0] == "op" and t[1] == "BI":
            e = data.find(b"ID", lex.pos)
            dict_part = data[lex.pos : e]
            end = re.search(rb"\sEI(?=[\s]|$)", data[e + 2 :])
            lex.pos = e + 2 + (end.end() if end else len(data))
            yield ("inline", dict_part)
            continue
        yield t


def _hex_to_str(hx):
    raw = bytes.fromhex(hx)
    if len(raw) % 2 == 0 and len(raw) >= 2:
        try:
            return raw.decode("utf-16-be")
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1", "replace")


def _parse_tounicode(data):
    cmap = {}
    if not data:
        return cmap
    text = data.decode("latin-1", "replace")
    for blk in re.findall(r"beginbfchar\s+(.*?)\s+endbfchar", text, re.S):
        for src, dst in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", blk):
            cmap[int(src, 16)] = _hex_to_str(dst)
    for blk in re.findall(r"beginbfrange\s+(.*?)\s+endbfrange", text, re.S):
        for m in re.finditer(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(?:<([0-9A-Fa-f]+)>|\[([^\]]+)\])", blk):
            lo, hi = int(m.group(1), 16), int(m.group(2), 16)
            if m.group(3):
                base = int(m.group(3), 16)
                for code in range(lo, min(hi + 1, lo + 256)):
                    cmap[code] = chr(base + (code - lo))
            else:
                vals = re.findall(r"<([0-9A-Fa-f]+)>", m.group(4))
                for idx, hx in enumerate(vals):
                    if lo + idx <= hi:
                        cmap[lo + idx] = _hex_to_str(hx)
    return cmap


def _pdf_font_info(doc, font):
    if not isinstance(font, dict):
        return {"cmap": {}, "widths": {}, "two_byte": False, "reliable": True}
    sub = font.get("Subtype")
    cmap = {}
    tu = font.get("ToUnicode")
    if isinstance(tu, PDFRef):
        cmap.update(_parse_tounicode(doc.decode(tu.num)))
    enc = doc.get(font.get("Encoding"))
    if isinstance(enc, dict):
        diffs = doc.get(enc.get("Differences"))
        if isinstance(diffs, list):
            code = 0
            for it in diffs:
                if isinstance(it, float):
                    code = int(it)
                elif isinstance(it, tuple):
                    if code not in cmap:
                        cmap[code] = glyph_char(it[1])
                    code += 1
    widths = {}
    fc = doc.get(font.get("FirstChar"))
    wlist = doc.get(font.get("Widths"))
    scale = 0.001
    if sub == ("name", "Type3"):
        fm = doc.get(font.get("FontMatrix"))
        if isinstance(fm, list) and fm:
            scale = float(doc.get(fm[0]) or 0.001)
    if isinstance(fc, float) and isinstance(wlist, list):
        c0 = int(fc)
        for i, wv in enumerate(wlist):
            wv = doc.get(wv)
            if isinstance(wv, float):
                widths[c0 + i] = wv * scale
    two_byte = sub == ("name", "Type0")
    reliable = (not two_byte) or bool(cmap)
    return {"cmap": cmap, "widths": widths, "two_byte": two_byte, "reliable": reliable}


class PDFContent:
    def __init__(self, doc, info, canvas):
        self.doc = doc
        self.info = info
        self.canvas = canvas
        self._font_cache = {}

    def _font_info(self, ref):
        key = ref.num if isinstance(ref, PDFRef) else id(ref)
        if key not in self._font_cache:
            self._font_cache[key] = _pdf_font_info(self.doc, self.doc.get(ref))
        return self._font_cache[key]

    def run(self, data, resources, ctm, depth=0, fill=(0.0, 0.0, 0.0), stroke=(0.0, 0.0, 0.0)):
        doc = self.doc
        resources = doc.get(resources) or {}
        xobjs = doc.get(resources.get("XObject")) or {}
        fonts = doc.get(resources.get("Font")) or {}
        ops = []
        path = []
        sub = []
        pending_clip = False
        gstack = []
        tm = list(IDENTITY)
        tlm = list(IDENTITY)
        fs = 10.0
        cur_font = {"cmap": {}, "widths": {}, "two_byte": False, "reliable": True}
        leading = 0.0
        text_parts = []
        cur = (0.0, 0.0)
        for t in _content_tokens(data):
            kind, val = t
            if kind == "inline":
                d, _ = pdf_parse(b"<<" + val + b">>")
                if isinstance(d, dict):
                    w = d.get("W", d.get("Width", 0.0))
                    h = d.get("H", d.get("Height", 0.0))
                    _place_image(self.canvas, self.info, ctm, int(w or 0), int(h or 0), None)
                continue
            if kind != "op":
                ops.append(("name", val) if kind == "name" else val)
                continue
            op = val
            if op == "[":
                ops.append("[")
                continue
            if op == "]":
                arr = []
                while ops and ops[-1] != "[":
                    arr.append(ops.pop())
                if ops:
                    ops.pop()
                arr.reverse()
                ops.append(arr)
                continue
            nums = [v for v in ops if isinstance(v, float)]
            if op == "q":
                cb = list(self.canvas.clip_box) if self.canvas.clip_box is not None else None
                gstack.append((list(ctm), fill, stroke, fs, cur_font, cb))
            elif op == "Q":
                if gstack:
                    ctm, fill, stroke, fs, cur_font, cb = gstack.pop()
                    self.canvas.clip_box = cb
            elif op == "cm" and len(nums) >= 6:
                ctm = mat_mul(nums[-6:], ctm)
            elif op == "m" and len(nums) >= 2:
                if sub:
                    path.append(sub)
                sub = [apply(ctm, nums[-2], nums[-1])]
                cur = (nums[-2], nums[-1])
            elif op == "l" and len(nums) >= 2:
                sub.append(apply(ctm, nums[-2], nums[-1]))
                cur = (nums[-2], nums[-1])
            elif op == "c" and len(nums) >= 6:
                for i in (0, 2, 4):
                    sub.append(apply(ctm, nums[-6 + i], nums[-5 + i]))
                cur = (nums[-2], nums[-1])
            elif op in ("v", "y") and len(nums) >= 4:
                sub.append(apply(ctm, nums[-4], nums[-3]))
                sub.append(apply(ctm, nums[-2], nums[-1]))
            elif op == "h":
                if sub:
                    sub.append(sub[0])
            elif op == "re" and len(nums) >= 4:
                x, y, w, h = nums[-4:]
                if sub:
                    path.append(sub)
                path.append([apply(ctm, x, y), apply(ctm, x + w, y), apply(ctm, x + w, y + h), apply(ctm, x, y + h), apply(ctm, x, y)])
                sub = []
            elif op in ("W", "W*"):
                pending_clip = True
            elif op in ("f", "F", "f*", "S", "s", "B", "B*", "b", "b*", "n"):
                if sub:
                    path.append(sub)
                if pending_clip:
                    pts = [p for sp in path for p in sp]
                    if len(pts) >= 2:
                        self.canvas.intersect_clip([min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)])
                    pending_clip = False
                if op != "n":
                    filled = op not in ("S", "s")
                    stroked = op in ("S", "s", "B", "B*", "b", "b*")
                    paint_fill = filled and not is_white(fill)
                    paint_stroke = stroked and not is_white(stroke)
                    if paint_fill or paint_stroke:
                        if paint_fill:
                            self.canvas.colour(fill)
                            for sp in path:
                                self.canvas.polygon(sp)
                                for a, b in zip(sp, sp[1:]):
                                    self.canvas.segment(a, b)
                        if paint_stroke:
                            self.canvas.colour(stroke)
                            for sp in path:
                                for a, b in zip(sp, sp[1:]):
                                    self.canvas.segment(a, b)
                        self.canvas.marks += 1
                    self.info.paths += 1
                path, sub = [], []
            elif op == "g" and nums:
                fill = (nums[-1],) * 3
            elif op == "G" and nums:
                stroke = (nums[-1],) * 3
            elif op == "rg" and len(nums) >= 3:
                fill = tuple(nums[-3:])
            elif op == "RG" and len(nums) >= 3:
                stroke = tuple(nums[-3:])
            elif op in ("k", "K") and len(nums) >= 4:
                c, m_, y, k = nums[-4:]
                col = (1 - min(1, c + k), 1 - min(1, m_ + k), 1 - min(1, y + k))
                if op == "k":
                    fill = col
                else:
                    stroke = col
            elif op in ("sc", "scn", "SC", "SCN"):
                col = None
                if len(nums) == 1:
                    col = (nums[0],) * 3
                elif len(nums) == 3:
                    col = tuple(nums)
                if col is not None:
                    if op in ("sc", "scn"):
                        fill = col
                    else:
                        stroke = col
            elif op == "BT":
                tm = list(IDENTITY)
                tlm = list(IDENTITY)
            elif op == "Tf" and nums:
                fs = nums[-1]
                fname = ops[-2] if len(ops) >= 2 and isinstance(ops[-2], tuple) else None
                if fname and fname[1] in fonts:
                    cur_font = self._font_info(fonts[fname[1]])
                    if not cur_font["reliable"]:
                        self.info.texts_reliable = False
            elif op == "Tm" and len(nums) >= 6:
                tm = nums[-6:]
                tlm = list(tm)
            elif op in ("Td", "TD") and len(nums) >= 2:
                tlm = mat_mul([1, 0, 0, 1, nums[-2], nums[-1]], tlm)
                tm = list(tlm)
                if op == "TD":
                    leading = -nums[-1]
            elif op == "TL" and nums:
                leading = nums[-1]
            elif op == "T*":
                tlm = mat_mul([1, 0, 0, 1, 0, -leading], tlm)
                tm = list(tlm)
            elif op in ("Tj", "TJ", "'", '"'):
                if op in ("'", '"'):
                    tlm = mat_mul([1, 0, 0, 1, 0, -leading], tlm)
                    tm = list(tlm)
                items = ops[-1] if ops and isinstance(ops[-1], list) else [v for v in ops if isinstance(v, bytes)][-1:]
                s_parts = []
                cmap = cur_font["cmap"]
                widths = cur_font["widths"]
                two_byte = cur_font["two_byte"]
                if not is_white(fill):
                    self.canvas.colour(fill)
                for it in items:
                    if isinstance(it, bytes):
                        step = 2 if two_byte else 1
                        for i in range(0, len(it), step):
                            code = int.from_bytes(it[i : i + step], "big")
                            ch = cmap.get(code, chr(code) if code < 256 else "")
                            adv = widths.get(code, 0.58)
                            full = mat_mul(tm, ctm)
                            if not is_white(fill):
                                for dx, dy in ((0, 0), (adv, 0), (0, 0.7), (adv, 0.7), (adv * 0.5, 0.35)):
                                    self.canvas.point(*apply(full, dx * fs, dy * fs))
                            tm = mat_mul([1, 0, 0, 1, adv * fs, 0], tm)
                            self.info.glyphs += 1
                            if ch:
                                s_parts.append(ch)
                    elif isinstance(it, float):
                        tm = mat_mul([1, 0, 0, 1, -it / 1000 * fs, 0], tm)
                        if it < -250:
                            s_parts.append(" ")
                text_parts.append("".join(s_parts))
            elif op == "ET":
                s = "".join(text_parts).strip()
                if s:
                    self.info.texts.append(s)
                text_parts = []
            elif op == "Do" and ops and isinstance(ops[-1], tuple):
                ref = xobjs.get(ops[-1][1])
                xo = doc.get(ref)
                if isinstance(xo, dict):
                    sub_t = xo.get("Subtype")
                    if sub_t == ("name", "Image"):
                        w = int(doc.get(xo.get("Width")) or 0)
                        h = int(doc.get(xo.get("Height")) or 0)
                        flip = apply(ctm, 0.0, 1.0)[1] < apply(ctm, 0.0, 0.0)[1]
                        feats = None
                        if isinstance(ref, PDFRef):
                            feats = self.image_features(ref.num, xo, w, h, flip=flip)
                        _place_image(self.canvas, self.info, ctm, w, h, feats)
                    elif sub_t == ("name", "Form") and isinstance(ref, PDFRef) and depth < 8:
                        mtx = doc.get(xo.get("Matrix")) or list(IDENTITY)
                        body = doc.decode(ref.num) or b""
                        self.run(body, xo.get("Resources") or resources, mat_mul([float(v) for v in mtx], ctm), depth + 1, fill=fill, stroke=stroke)
            ops = []
        del cur

    def image_features(self, num, xo, w, h, flip=False):
        doc = self.doc
        bpc = doc.get(xo.get("BitsPerComponent"))
        cs = doc.get(xo.get("ColorSpace"))
        lut = None
        if isinstance(cs, list) and len(cs) == 4 and cs[0] == ("name", "Indexed"):
            base = doc.get(cs[1])
            lut = doc.get(cs[3])
            if isinstance(cs[3], PDFRef):
                lut = doc.decode(cs[3].num)
            cs = base
        ncomp = {"DeviceRGB": 3, "DeviceGray": 1, "DeviceCMYK": 4}.get(cs[1] if isinstance(cs, tuple) else "", 0)
        if bpc != 8.0 or not ncomp:
            return None
        raw = doc.decode(num)
        if not raw:
            return None
        if isinstance(lut, bytes):
            out = bytearray()
            for idx in raw[: w * h]:
                out += lut[idx * ncomp : idx * ncomp + ncomp].ljust(ncomp, b"\0")
            raw = bytes(out)
        return _image_features(raw, w, h, ncomp, flip=flip)


def parse_pdf(path):
    info = VectorInfo(path, "ai" if path.lower().endswith(".ai") else "pdf")
    with open(path, "rb") as fh:
        data = fh.read()
    if not data.startswith(b"%PDF"):
        if data.startswith(b"%!"):
            return parse_eps(path)
        info.error = "not a PDF file"
        return info
    doc = PDFDoc(data)
    page = None
    root = None
    for num, val in sorted(doc.objs.items()):
        if isinstance(val, dict) and val.get("Type") == ("name", "Catalog"):
            root = val
            break
    if root is not None:
        node = doc.get(root.get("Pages"))
        for _ in range(32):
            if not isinstance(node, dict):
                break
            if node.get("Type") == ("name", "Page"):
                page = node
                break
            kids = doc.get(node.get("Kids")) or []
            node = doc.get(kids[0]) if kids else None
    if page is None:
        for num, val in sorted(doc.objs.items()):
            if isinstance(val, dict) and val.get("Type") == ("name", "Page"):
                page = val
                break
    if page is None:
        info.error = "PDF without pages"
        return info

    def inherited(key):
        node = page
        for _ in range(32):
            if not isinstance(node, dict):
                return None
            if key in node:
                return doc.get(node[key])
            node = doc.get(node.get("Parent"))
        return None

    box = inherited("CropBox") or inherited("MediaBox")
    if not isinstance(box, list) or len(box) != 4:
        info.error = "PDF page without MediaBox"
        return info
    box = [float(doc.get(v)) for v in box]
    info.box = [min(box[0], box[2]), min(box[1], box[3]), max(box[0], box[2]), max(box[1], box[3])]
    for num, val in doc.objs.items():
        if isinstance(val, dict) and ("CreationDate" in val or "Producer" in val or "Creator" in val):
            cd = doc.get(val.get("ModDate")) or doc.get(val.get("CreationDate"))
            if isinstance(cd, bytes):
                info.time = parse_date(cd.decode("latin-1"))
            cr = doc.get(val.get("Creator")) or doc.get(val.get("Producer"))
            if isinstance(cr, bytes):
                info.creator = cr.decode("latin-1", "replace")
    contents = page.get("Contents")
    refs = doc.get(contents)
    refs = [contents] if not isinstance(refs, list) else refs
    body = b""
    for r in refs:
        if isinstance(r, PDFRef):
            body += (doc.decode(r.num) or b"") + b"\n"
    info.canvas = Canvas(info.box)
    PDFContent(doc, info, info.canvas).run(body, inherited("Resources"), list(IDENTITY))
    # font embedding
    for num, val in doc.objs.items():
        if isinstance(val, dict) and val.get("Type") == ("name", "Font"):
            sub = val.get("Subtype")
            if sub == ("name", "Type3"):
                continue
            desc = doc.get(val.get("FontDescriptor"))
            if sub == ("name", "Type0"):
                desc_fonts = doc.get(val.get("DescendantFonts")) or []
                d0 = doc.get(desc_fonts[0]) if desc_fonts else None
                desc = doc.get(d0.get("FontDescriptor")) if isinstance(d0, dict) else None
            embedded = isinstance(desc, dict) and any(k in desc for k in ("FontFile", "FontFile2", "FontFile3"))
            if not embedded:
                base = val.get("BaseFont")
                info.fonts_missing.append(base[1] if isinstance(base, tuple) else "?")
    info.fonts_missing = sorted(set(info.fonts_missing))
    return info


# ================================================================ SVG

_TAG_RE = re.compile(r"<!--(.*?)-->|<!\[CDATA\[(.*?)\]\]>|<([/!?]?)([A-Za-z_][\w:.-]*)((?:\"[^\"]*\"|'[^']*'|[^>\"'])*?)(/?)>|([^<]+)", re.S)
_ATTR_RE = re.compile(r"([A-Za-z_][\w:.-]*)\s*=\s*(\"[^\"]*\"|'[^']*')")
_ENT = {"&lt;": "<", "&gt;": ">", "&amp;": "&", "&quot;": '"', "&apos;": "'", "&nbsp;": " "}


def unescape(s):
    s = re.sub(r"&#x([0-9a-fA-F]+);", lambda m: chr(int(m.group(1), 16)), s)
    s = re.sub(r"&#(\d+);", lambda m: chr(int(m.group(1))), s)
    return re.sub(r"&(lt|gt|amp|quot|apos|nbsp);", lambda m: _ENT[m.group(0)], s)


def xml_events(text):
    """Yield ('start'|'end'|'empty'|'text'|'comment', name, attrs) events."""
    for m in _TAG_RE.finditer(text):
        comment, cdata, slash, name, attrs, selfclose, txt = m.groups()
        if comment is not None:
            yield ("comment", None, comment)
        elif cdata is not None:
            yield ("text", None, cdata)
        elif name is not None:
            if slash in ("!", "?"):
                continue
            ad = {k: unescape(v[1:-1]) for k, v in _ATTR_RE.findall(attrs or "")}
            if slash == "/":
                yield ("end", name, {})
            elif selfclose:
                yield ("empty", name, ad)
            else:
                yield ("start", name, ad)
        elif txt is not None:
            yield ("text", None, unescape(txt))


_NAMED = {
    "black": (0, 0, 0), "white": (1, 1, 1), "red": (1, 0, 0), "green": (0, 0.5, 0), "blue": (0, 0, 1),
    "gray": (0.5, 0.5, 0.5), "grey": (0.5, 0.5, 0.5), "orange": (1, 0.647, 0), "yellow": (1, 1, 0),
    "purple": (0.5, 0, 0.5), "cyan": (0, 1, 1), "magenta": (1, 0, 1), "navy": (0, 0, 0.5),
    "teal": (0, 0.5, 0.5), "maroon": (0.5, 0, 0), "olive": (0.5, 0.5, 0),
}


def svg_colour(s):
    if s is None:
        return None
    s = s.strip().lower()
    if s in ("none", "transparent"):
        return "none"
    if s.startswith("#"):
        h = s[1:]
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        if len(h) >= 6:
            try:
                return tuple(int(h[i : i + 2], 16) / 255 for i in (0, 2, 4))
            except ValueError:
                return None
    m = re.match(r"rgb\(\s*([\d.]+)(%?)\s*,\s*([\d.]+)(%?)\s*,\s*([\d.]+)(%?)", s)
    if m:
        vals = []
        for i in (0, 2, 4):
            v = float(m.group(i + 1))
            vals.append(v / 100 if m.group(i + 2) else v / 255)
        return tuple(vals)
    return _NAMED.get(s)


_NUMS_RE = re.compile(r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?")


def svg_transform(s):
    m = list(IDENTITY)
    if not s:
        return m
    import math

    for fn, args in re.findall(r"(\w+)\s*\(([^)]*)\)", s):
        v = [float(x) for x in _NUMS_RE.findall(args)]
        if fn == "translate" and v:
            t = [1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0.0]
        elif fn == "scale" and v:
            t = [v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0]
        elif fn == "matrix" and len(v) == 6:
            t = v
        elif fn == "rotate" and v:
            a = math.radians(v[0])
            t = [math.cos(a), math.sin(a), -math.sin(a), math.cos(a), 0, 0]
            if len(v) == 3:
                t = mat_mul(mat_mul([1, 0, 0, 1, -v[1], -v[2]], t), [1, 0, 0, 1, v[1], v[2]])
        else:
            continue
        m = mat_mul(t, m)
    return m


def svg_path_points(d):
    """Absolute vertex list per subpath from an SVG path 'd' attribute."""
    toks = re.findall(r"[MmLlHhVvCcSsQqTtAaZz]|[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?", d or "")
    subs = []
    sub = []
    x = y = 0.0
    sx = sy = 0.0
    cmd = None
    i = 0
    arity = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
    while i < len(toks):
        t = toks[i]
        if t.isalpha():
            cmd = t
            i += 1
            if cmd in "Zz":
                if sub:
                    sub.append((sx, sy))
                    subs.append(sub)
                    sub = []
                x, y = sx, sy
                continue
        if cmd is None:
            break
        n = arity[cmd.upper()]
        if i + n > len(toks) or n == 0:
            break
        try:
            v = [float(a) for a in toks[i : i + n]]
        except ValueError:
            break
        i += n
        rel = cmd.islower()
        c = cmd.upper()
        if c == "H":
            x = x + v[0] if rel else v[0]
        elif c == "V":
            y = y + v[0] if rel else v[0]
        elif c == "A":
            x, y = (x + v[5], y + v[6]) if rel else (v[5], v[6])
        else:
            pts = [(v[k], v[k + 1]) for k in range(0, n, 2)]
            if rel:
                pts = [(x + px, y + py) for px, py in pts]
            if c in ("C", "S", "Q"):
                for p in pts[:-1]:
                    sub.append(p)
            x, y = pts[-1]
        if c == "M":
            if sub:
                subs.append(sub)
            sub = [(x, y)]
            sx, sy = x, y
            cmd = "l" if rel else "L"
        else:
            sub.append((x, y))
    if sub:
        subs.append(sub)
    return subs


def _svg_len(s):
    if not s:
        return None
    m = re.match(r"\s*([-+]?(?:\d+\.?\d*|\.\d+))\s*(px|pt|mm|cm|in|pc)?\s*$", s)
    if not m:
        return None
    v = float(m.group(1))
    return v * {"px": 1, None: 1, "pt": 4 / 3, "mm": 96 / 25.4, "cm": 96 / 2.54, "in": 96, "pc": 16}[m.group(2)]


def _style(attrs):
    st = {}
    for part in (attrs.get("style") or "").split(";"):
        if ":" in part:
            k, v = part.split(":", 1)
            st[k.strip()] = v.strip()
    for k in ("fill", "stroke", "display", "visibility", "font-family"):
        if k in attrs and k not in st:
            st[k] = attrs[k]
    return st


def parse_svg_text(info, text):
    root_seen = False
    stack = []  # (name, ctm, fill, stroke, hidden, prev_clip)
    defs_depth = 0
    defs_bbox = {}
    clip_boxes = {}
    cur_clip_id = None
    cur_def = None
    text_depth = 0
    text_buf = []
    texts = []
    comments = []
    date = None
    in_date = False
    has_fontface = "@font-face" in text
    text_nodes = 0
    for kind, name, attrs in xml_events(text):
        if kind == "comment":
            c = attrs.strip()
            if c and "http" not in c and not c.lower().startswith(("created with", "generator")):
                comments.append(c)
            continue
        if kind == "text":
            if in_date:
                date = attrs.strip()
            if text_depth:
                text_buf.append(attrs)
            continue
        local = name.split(":")[-1] if name else ""
        if kind == "end":
            if local == "date":
                in_date = False
            if stack:
                popped = stack.pop()
                if popped[0] in ("defs", "clipPath", "mask", "symbol", "pattern", "marker"):
                    defs_depth -= 1
                    if popped[0] == "clipPath":
                        cur_clip_id = None
                if info.canvas is not None and len(popped) > 5:
                    info.canvas.clip_box = popped[5]
                if popped[0] == "text":
                    text_depth -= 1
                    s = "".join(text_buf).strip()
                    if s and text_depth == 0:
                        texts.append(s)
                        text_buf = []
            continue
        parent = stack[-1] if stack else ("", list(IDENTITY), (0.0, 0.0, 0.0), "none", False, None)
        if local == "svg" and not root_seen:
            root_seen = True
            vb = attrs.get("viewBox")
            w = _svg_len(attrs.get("width"))
            h = _svg_len(attrs.get("height"))
            if vb:
                v = [float(x) for x in _NUMS_RE.findall(vb)]
                if len(v) == 4 and v[2] > 0 and v[3] > 0:
                    info.box = [v[0], v[1], v[0] + v[2], v[1] + v[3]]
            if info.box is None and w and h:
                info.box = [0.0, 0.0, w, h]
            if info.box is None:
                info.error = "SVG without viewBox or size"
                return
            info.canvas = Canvas(info.box, y_down=True)
            info.inkscape = "inkscape" in text[:4000] or "sodipodi" in text[:4000]
        if info.canvas is None:
            if kind == "start":
                stack.append((local, list(IDENTITY), (0.0, 0.0, 0.0), "none", False, None))
            continue
        st = _style(attrs)
        ctm = mat_mul(svg_transform(attrs.get("transform")), parent[1])
        fill = parent[2]
        stroke = parent[3]
        if "fill" in st:
            c = svg_colour(st["fill"])
            fill = c if c is not None else fill
        if "stroke" in st:
            c = svg_colour(st["stroke"])
            stroke = c if c is not None else stroke
        hidden = parent[4] or st.get("display") == "none" or st.get("visibility") == "hidden"
        if local in ("defs", "clipPath", "mask", "symbol", "pattern", "marker") and kind == "start":
            defs_depth += 1
            if local == "clipPath":
                cur_clip_id = attrs.get("id")
        prev_clip = list(info.canvas.clip_box) if info.canvas.clip_box is not None else None
        cp_attr = attrs.get("clip-path") or st.get("clip-path") or ""
        cpm = re.search(r"url\(#([^)]+)\)", cp_attr)
        if cpm and cpm.group(1) in clip_boxes:
            cb = clip_boxes[cpm.group(1)]
            pts = [apply(ctm, cb[0], cb[1]), apply(ctm, cb[2], cb[1]), apply(ctm, cb[2], cb[3]), apply(ctm, cb[0], cb[3])]
            info.canvas.intersect_clip([min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts)])
        if local == "date":
            in_date = kind == "start"
        canvas = info.canvas
        drawing = defs_depth == 0 and not hidden
        paint_fill = fill != "none" and fill is not None and not is_white(fill)
        paint_stroke = stroke != "none" and stroke is not None and not is_white(stroke)
        subs = None
        if local == "path":
            subs = [[apply(ctm, *p) for p in sp] for sp in svg_path_points(attrs.get("d"))]
            if defs_depth and attrs.get("id"):
                def_t = svg_transform(attrs.get("transform"))
                pts = [apply(def_t, *p) for sp in svg_path_points(attrs.get("d")) for p in sp]
                if pts:
                    bb = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
                    df = svg_colour(st["fill"]) if "fill" in st else None
                    ds = svg_colour(st["stroke"]) if "stroke" in st else None
                    defs_bbox[attrs["id"]] = (bb, df, ds)
        elif local == "rect":
            x, y = float(attrs.get("x", 0) or 0), float(attrs.get("y", 0) or 0)
            w, h = _svg_len(attrs.get("width")) or 0.0, _svg_len(attrs.get("height")) or 0.0
            if cur_clip_id and w > 0 and h > 0:
                clip_boxes[cur_clip_id] = (x, y, x + w, y + h)
            subs = [[apply(ctm, x, y), apply(ctm, x + w, y), apply(ctm, x + w, y + h), apply(ctm, x, y + h), apply(ctm, x, y)]]
        elif local in ("circle", "ellipse"):
            cx, cy = float(attrs.get("cx", 0) or 0), float(attrs.get("cy", 0) or 0)
            rx = float(attrs.get("r", attrs.get("rx", 0)) or 0)
            ry = float(attrs.get("r", attrs.get("ry", 0)) or 0)
            subs = [[apply(ctm, cx + rx, cy), apply(ctm, cx, cy + ry), apply(ctm, cx - rx, cy), apply(ctm, cx, cy - ry), apply(ctm, cx + rx, cy)]]
        elif local == "line":
            subs = [[apply(ctm, float(attrs.get("x1", 0)), float(attrs.get("y1", 0))), apply(ctm, float(attrs.get("x2", 0)), float(attrs.get("y2", 0)))]]
            paint_fill = False
        elif local in ("polyline", "polygon"):
            v = [float(x) for x in _NUMS_RE.findall(attrs.get("points", ""))]
            pts = [apply(ctm, v[i], v[i + 1]) for i in range(0, len(v) - 1, 2)]
            if local == "polygon" and pts:
                pts.append(pts[0])
            subs = [pts]
            if local == "polyline":
                paint_fill = False
        elif local == "use" and drawing:
            ref = (attrs.get("xlink:href") or attrs.get("href") or "").lstrip("#")
            x, y = float(attrs.get("x", 0) or 0), float(attrs.get("y", 0) or 0)
            m = mat_mul([1, 0, 0, 1, x, y], ctm)
            dentry = defs_bbox.get(ref)
            if dentry:
                bb, df, ds = dentry
                uf = fill if "fill" in st else (df if df is not None else fill)
                us = stroke if "stroke" in st else (ds if ds is not None else stroke)
                upf = uf != "none" and uf is not None and not is_white(uf)
                ups = us != "none" and us is not None and not is_white(us)
                if upf or ups:
                    canvas.colour(uf if upf else us)
                    for px, py in ((bb[0], bb[1]), (bb[2], bb[1]), (bb[0], bb[3]), (bb[2], bb[3]), ((bb[0] + bb[2]) / 2, (bb[1] + bb[3]) / 2)):
                        canvas.point(*apply(m, px, py))
                    canvas.marks += 1
                    info.glyphs += 1
        elif local == "image" and drawing:
            x, y = float(attrs.get("x", 0) or 0), float(attrs.get("y", 0) or 0)
            w, h = _svg_len(attrs.get("width")) or 0.0, _svg_len(attrs.get("height")) or 0.0
            href = attrs.get("xlink:href") or attrs.get("href") or ""
            iw = ih = 0
            feats = None
            m = re.match(r"data:image/(png|jpe?g);base64,(.*)", href.strip(), re.S)
            if m:
                try:
                    blob = base64.b64decode(re.sub(r"\s", "", m.group(2)))
                    if m.group(1) == "png":
                        ri = parse_png_bytes(blob)
                        iw, ih, feats = ri.width or 0, ri.height or 0, ri.features
                    else:
                        iw, ih = _jpeg_dims(blob)
                except (ValueError, IndexError):
                    pass
            place = mat_mul([w, 0, 0, -h, x, y + h], ctm)
            _place_image(canvas, info, place, iw, ih, feats, flip=False)
        elif local == "text":
            text_nodes += 1
            if kind == "start":
                text_depth += 1
            x = float((_NUMS_RE.findall(attrs.get("x", "0")) or ["0"])[0])
            y = float((_NUMS_RE.findall(attrs.get("y", "0")) or ["0"])[0])
            if drawing and paint_fill:
                canvas.colour(fill)
                canvas.point(*apply(ctm, x, y))
            if attrs.get("font-family") or st.get("font-family"):
                if not has_fontface:
                    fam = (st.get("font-family") or attrs.get("font-family")).split(",")[0].strip("'\" ")
                    info.fonts_missing.append(fam)
        if subs is not None and drawing:
            info.paths += 1
            if paint_fill or paint_stroke:
                if paint_fill:
                    canvas.colour(fill)
                    for sp in subs:
                        canvas.polygon(sp)
                        for a, b in zip(sp, sp[1:]):
                            canvas.segment(a, b)
                        if len(sp) == 1:
                            canvas.point(*sp[0])
                if paint_stroke:
                    canvas.colour(stroke)
                    for sp in subs:
                        for a, b in zip(sp, sp[1:]):
                            canvas.segment(a, b)
                        if len(sp) == 1:
                            canvas.point(*sp[0])
                canvas.marks += 1
        if kind == "start":
            stack.append((local, ctm, fill, stroke, hidden, prev_clip))
        else:
            info.canvas.clip_box = prev_clip
        del cur_def
        cur_def = None
    if text_nodes and not has_fontface and not info.fonts_missing:
        info.fonts_missing.append("svg-text")
    info.fonts_missing = sorted(set(info.fonts_missing))
    info.texts = texts + comments
    if date:
        info.time = parse_date(date)


def _jpeg_dims(blob):
    pos = 2
    while pos + 9 < len(blob):
        if blob[pos] != 0xFF:
            pos += 1
            continue
        marker = blob[pos + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", blob[pos + 5 : pos + 9])
            return w, h
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
            pos += 2
            continue
        pos += 2 + struct.unpack(">H", blob[pos + 2 : pos + 4])[0]
    return 0, 0


def parse_svg(path):
    info = VectorInfo(path, "svg")
    with open(path, "rb") as fh:
        raw = fh.read()
    if raw[:2] == b"\x1f\x8b":
        import gzip

        raw = gzip.decompress(raw)
    text = raw.decode("utf-8", "replace")
    if "<svg" not in text:
        info.error = "not an SVG file"
        return info
    parse_svg_text(info, text)
    return info


def parse_vector(path):
    ext = path.rsplit(".", 1)[-1].lower()
    if ext in ("eps", "ps", "epsf"):
        return parse_eps(path)
    if ext in ("pdf", "ai"):
        return parse_pdf(path)
    if ext in ("svg", "svgz"):
        return parse_svg(path)
    raise ValueError(ext)


__all__ = ["VectorInfo", "parse_vector", "parse_eps", "parse_pdf", "parse_svg", "parse_date", "_over_white"]
