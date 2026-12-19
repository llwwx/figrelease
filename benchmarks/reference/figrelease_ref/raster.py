"""Raster parsing (PNG, TIFF, JPEG) and pixel feature extraction.

Reference implementation: decodes the complete image into memory and computes
features over every pixel.
"""
from __future__ import annotations

import struct
import zlib

GRID = 48
HUE_GRID = 8
RGB_GRID = 48
IMG_RGB_GRID = 16
INK_TOL = 24
DARK_LUMA = 180
SAT_MIN = 60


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


# ---------------------------------------------------------------- PNG

PNG_SIG = b"\x89PNG\r\n\x1a\n"


def _paeth(a, b, c):
    p = a + b - c
    pa = abs(p - a)
    pb = abs(p - b)
    pc = abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def unfilter_png(raw, width, height, bpp_bits):
    """Undo PNG scanline filters. Returns a list of bytearray rows."""
    bpp = max(1, bpp_bits // 8)
    stride = (width * bpp_bits + 7) // 8
    rows = []
    prev = bytearray(stride)
    pos = 0
    for _ in range(height):
        ftype = raw[pos]
        line = bytearray(raw[pos + 1 : pos + 1 + stride])
        pos += 1 + stride
        if ftype == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 0xFF
        elif ftype == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 0xFF
        elif ftype == 3:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((left + prev[i]) >> 1)) & 0xFF
        elif ftype == 4:
            for i in range(stride):
                left = line[i - bpp] if i >= bpp else 0
                upleft = prev[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(left, prev[i], upleft)) & 0xFF
        elif ftype != 0:
            raise ValueError("bad PNG filter type %d" % ftype)
        rows.append(line)
        prev = line
    return rows


def _png_pixels(rows, width, color_type, bit_depth, palette, trns):
    """Convert unfiltered rows to a list of rows of RGB tuples composited on white."""
    out = []
    for line in rows:
        samples = []
        if bit_depth == 16:
            samples = [line[i] for i in range(0, len(line), 2)]
        elif bit_depth == 8:
            samples = list(line)
        else:
            per = 8 // bit_depth
            mask = (1 << bit_depth) - 1
            for byte in line:
                for k in range(per):
                    samples.append((byte >> (8 - bit_depth * (k + 1))) & mask)
        row = []
        if color_type == 0:
            scale = 255 // ((1 << bit_depth) - 1) if bit_depth < 8 else 1
            for x in range(width):
                v = samples[x] * scale
                row.append((v, v, v))
        elif color_type == 2:
            for x in range(width):
                row.append((samples[3 * x], samples[3 * x + 1], samples[3 * x + 2]))
        elif color_type == 3:
            for x in range(width):
                idx = samples[x]
                r, g, b = palette[idx] if idx < len(palette) else (0, 0, 0)
                a = trns[idx] if idx < len(trns) else 255
                row.append(_over_white(r, g, b, a))
        elif color_type == 4:
            for x in range(width):
                v, a = samples[2 * x], samples[2 * x + 1]
                row.append(_over_white(v, v, v, a))
        elif color_type == 6:
            for x in range(width):
                r, g, b, a = samples[4 * x : 4 * x + 4]
                row.append(_over_white(r, g, b, a))
        out.append(row)
    return out


def _over_white(r, g, b, a):
    if a == 255:
        return (r, g, b)
    inv = 255 - a
    return ((r * a + 255 * inv) // 255, (g * a + 255 * inv) // 255, (b * a + 255 * inv) // 255)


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
            raw = zlib.decompress(b"".join(idat))
            bits = info.bit_depth * info.channels
            rows = unfilter_png(raw, info.width, info.height, bits)
            pixels = _png_pixels(rows, info.width, info.color_type, info.bit_depth, palette, trns)
            info.features = pixel_features(pixels, info.width, info.height)
        except (zlib.error, ValueError, IndexError) as exc:
            info.error = "PNG decode failed: %s" % exc
    return info


# ---------------------------------------------------------------- TIFF

TIFF_TYPES = {1: (1, "B"), 2: (1, "s"), 3: (2, "H"), 4: (4, "I"), 5: (8, "II"), 16: (8, "Q")}


def _lzw_decode(data):
    out = bytearray()
    table = [bytes([i]) for i in range(256)] + [b"", b""]
    bitpos = 0
    nbits = 9
    prev = None
    total = len(data) * 8
    while bitpos + nbits <= total:
        byte_index = bitpos >> 3
        chunk = int.from_bytes(data[byte_index : byte_index + 4].ljust(4, b"\0"), "big")
        code = (chunk >> (32 - nbits - (bitpos & 7))) & ((1 << nbits) - 1)
        bitpos += nbits
        if code == 256:
            table = table[:258]
            nbits = 9
            prev = None
            continue
        if code == 257:
            break
        if prev is None:
            entry = table[code]
        elif code < len(table):
            entry = table[code]
            table.append(prev + entry[:1])
        else:
            entry = prev + prev[:1]
            table.append(entry)
        out += entry
        prev = entry
        if len(table) + 1 >= (1 << nbits) and nbits < 12:
            nbits += 1
    return bytes(out)


def _packbits_decode(data):
    out = bytearray()
    i = 0
    while i < len(data):
        n = data[i]
        i += 1
        if n < 128:
            out += data[i : i + n + 1]
            i += n + 1
        elif n > 128:
            out += data[i : i + 1] * (257 - n)
            i += 1
    return bytes(out)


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
        raw = data[voff : voff + total]
        if typ == 2:
            tags[tag] = raw.rstrip(b"\0").decode("latin-1", "replace")
        elif typ == 5:
            vals = struct.unpack(e + "%dI" % (2 * n), raw)
            tags[tag] = [vals[2 * i] / vals[2 * i + 1] if vals[2 * i + 1] else 0.0 for i in range(n)]
        else:
            tags[tag] = list(struct.unpack(e + "%d%s" % (n, code), raw))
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
            strips = []
            for so, sc in zip(tags.get(273, []), tags.get(279, [])):
                chunk = data[so : so + sc]
                if compression == 1:
                    pass
                elif compression == 5:
                    chunk = _lzw_decode(chunk)
                elif compression in (8, 32946):
                    chunk = zlib.decompress(chunk)
                elif compression == 32773:
                    chunk = _packbits_decode(chunk)
                else:
                    raise ValueError("compression %d" % compression)
                strips.append(chunk)
            raw = b"".join(strips)
            spp = info.channels
            stride = info.width * spp
            predictor = tags.get(317, [1])[0]
            photometric = tags.get(262, [2])[0]
            pixels = []
            for y in range(info.height):
                line = bytearray(raw[y * stride : (y + 1) * stride])
                if predictor == 2:
                    for i in range(spp, stride):
                        line[i] = (line[i] + line[i - spp]) & 0xFF
                row = []
                for x in range(info.width):
                    s = line[x * spp : (x + 1) * spp]
                    if spp >= 3:
                        a = s[3] if spp >= 4 and extra else 255
                        row.append(_over_white(s[0], s[1], s[2], a))
                    else:
                        v = s[0] if photometric != 0 else 255 - s[0]
                        a = s[1] if spp == 2 and extra else 255
                        row.append(_over_white(v, v, v, a))
                pixels.append(row)
            info.features = pixel_features(pixels, info.width, info.height)
        except (ValueError, IndexError, zlib.error) as exc:
            info.error = "TIFF decode failed: %s" % exc
    return info


def _tiff_time(s):
    # "YYYY:MM:DD HH:MM:SS"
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


# ---------------------------------------------------------------- features


def pixel_features(pixels, width, height, rgb_dim=RGB_GRID):
    """Compute background, ink bounding box, occupancy/dark grids and colour statistics."""
    corners = [pixels[0][0], pixels[0][width - 1], pixels[height - 1][0], pixels[height - 1][width - 1]]
    bg = max(set(corners), key=lambda c: (corners.count(c), c))
    ink_count = 0
    x0, y0, x1, y1 = width, height, -1, -1
    grid = [[0] * GRID for _ in range(GRID)]
    dark = [[0] * GRID for _ in range(GRID)]
    hues = [0] * 12
    hcell_cnt = [[[0] * 12 for _ in range(HUE_GRID)] for _ in range(HUE_GRID)]
    cell_tot = [[0] * HUE_GRID for _ in range(HUE_GRID)]
    rgb_sum = [[[0, 0, 0, 0] for _ in range(rgb_dim)] for _ in range(rgb_dim)]
    colours = set()
    gray = True
    for y in range(height):
        row = pixels[y]
        gy = y * GRID // height
        cy = y * HUE_GRID // height
        ry = y * rgb_dim // height
        for x in range(width):
            r, g, b = row[x]
            rs = rgb_sum[ry][x * rgb_dim // width]
            rs[0] += r
            rs[1] += g
            rs[2] += b
            rs[3] += 1
            cx = x * HUE_GRID // width
            cell_tot[cy][cx] += 1
            if max(r, g, b) - min(r, g, b) > 8:
                gray = False
            if abs(r - bg[0]) > INK_TOL or abs(g - bg[1]) > INK_TOL or abs(b - bg[2]) > INK_TOL:
                ink_count += 1
                if x < x0:
                    x0 = x
                if x > x1:
                    x1 = x
                if y < y0:
                    y0 = y
                if y > y1:
                    y1 = y
                gx = x * GRID // width
                grid[gy][gx] = 1
                if 0.299 * r + 0.587 * g + 0.114 * b < DARK_LUMA:
                    dark[gy][gx] = 1
                colours.add((r >> 4, g >> 4, b >> 4))
                h = hue_bin(r, g, b)
                if h is not None:
                    hues[h] += 1
                    hcell_cnt[cy][cx][h] += 1
    hue_strong = [[0] * HUE_GRID for _ in range(HUE_GRID)]
    hue_any = [[0] * HUE_GRID for _ in range(HUE_GRID)]
    for cy in range(HUE_GRID):
        for cx in range(HUE_GRID):
            tot = max(1, cell_tot[cy][cx])
            for h in range(12):
                cnt = hcell_cnt[cy][cx][h]
                if cnt >= 1:
                    hue_any[cy][cx] |= 1 << h
                if cnt / tot >= 0.015:
                    hue_strong[cy][cx] |= 1 << h
    rgb_grid = [
        [(rs[0] / rs[3], rs[1] / rs[3], rs[2] / rs[3]) if rs[3] else (255.0, 255.0, 255.0) for rs in rrow]
        for rrow in rgb_sum
    ]
    bbox = None if x1 < 0 else [x0 / width, y0 / height, (x1 + 1) / width, (y1 + 1) / height]
    return {
        "bg": list(bg),
        "bbox": bbox,
        "grid": ["".join(str(v) for v in row) for row in grid],
        "dark_grid": ["".join(str(v) for v in row) for row in dark],
        "hues": [h / ink_count if ink_count else 0.0 for h in hues],
        "hue_strong": hue_strong,
        "hue_any": hue_any,
        "rgb_grid": rgb_grid,
        "gray": gray,
        "colours": len(colours),
        "coverage": ink_count / (width * height),
    }


def hue_bin(r, g, b):
    mx, mn = max(r, g, b), min(r, g, b)
    if mx - mn < SAT_MIN:
        return None
    d = mx - mn
    if mx == r:
        h = ((g - b) / d) % 6
    elif mx == g:
        h = (b - r) / d + 2
    else:
        h = (r - g) / d + 4
    return int(h * 60) // 30 % 12


def parse_raster(path, decode=True):
    ext = path.rsplit(".", 1)[-1].lower()
    if ext == "png":
        return parse_png(path, decode)
    if ext in ("tif", "tiff"):
        return parse_tiff(path, decode)
    return parse_jpeg(path, decode)
