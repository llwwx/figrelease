"""Bundle audit: slot completeness, manuscript closure, effective resolution,
pseudo-vector detection and cross-format version drift."""

from __future__ import annotations

import datetime as _dt
import math
import os

from . import __version__
from .bundle import (
    KNOWN_EXT,
    RASTER_EXT,
    SOURCE_EXT,
    VECTOR_EXT,
    ext_of,
    figure_id,
    natural_key,
    safe_name,
    scan,
    slots_for,
    unit_key,
)
from .geometry import text_tokens
from .raster import parse_raster
from .sources import parse_source
from .tex import parse_tex_text
from .units import load_presets, parse_length
from .vector import parse_date, parse_vector

ASPECT_TOL = 0.005
LAYOUT_MIN = 0.96
DARK_LAYOUT_MIN = 0.95
HUE_MIN = 0.02
HUE_SPATIAL_MAX = 0.15
IMG_MAE_MAX = 9.0
TIME_WINDOW = 3600.0
STALE_WINDOW = 600.0
NAIVE_SLACK = 14 * 3600.0


def r1(x):
    return math.floor(x * 10 + 0.5) / 10


def r3(x):
    return math.floor(x * 1000 + 0.5) / 1000


def classify(feats):
    if not feats:
        return "line"
    cov, n = feats["coverage"], feats["colours"]
    if cov >= 0.5 and n >= 96:
        return "photo"
    if cov >= 0.15 and n >= 64:
        return "mixed"
    return "line"


def to_epoch(iso):
    """ISO string -> (epoch_seconds, is_naive)."""
    if not iso:
        return None
    s = iso.replace("Z", "+00:00")
    try:
        d = _dt.datetime.fromisoformat(s)
    except ValueError:
        return None
    if d.tzinfo is None:
        return (d.replace(tzinfo=_dt.timezone.utc).timestamp(), True)
    return (d.timestamp(), False)


class Finding(dict):
    pass


def _finding(unit, code, level, files, message, **data):
    return {"unit": unit, "code": code, "level": level, "files": sorted(files), "message": message, "data": data}


def _grid_sim(a, b):
    """Two-way dilated overlap of occupancy grids (lists of '0'/'1' strings)."""
    n = len(a)

    def cells(g):
        return {(x, y) for y, row in enumerate(g) for x, v in enumerate(row) if v == "1"}

    def dil(s):
        out = set()
        for x, y in s:
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    if 0 <= x + dx < n and 0 <= y + dy < n:
                        out.add((x + dx, y + dy))
        return out

    ca, cb = cells(a), cells(b)
    if not ca or not cb:
        return 1.0
    fwd = len(ca & dil(cb)) / len(ca)
    rev = len(cb & dil(ca)) / len(cb)
    return min(fwd, rev)


def _hue_set(feats, thr):
    return {i for i, f in enumerate(feats["hues"]) if f >= thr}


def _dil_hues(s):
    return {(h + d) % 12 for h in s for d in (-1, 0, 1)}


def _dil_hue_mask(m):
    out = 0
    for h in range(12):
        if m & (1 << h):
            out |= (1 << ((h - 1) % 12)) | (1 << h) | (1 << ((h + 1) % 12))
    return out


def _spatial_hue_miss(src, dst):
    """Fraction of (cell, hue) bits in src absent from dst's 3x3 cell x +-1 hue neighbourhood."""
    c = len(src)
    tot = miss = 0
    for cy in range(c):
        for cx in range(c):
            m = src[cy][cx]
            if not m:
                continue
            nb = 0
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    nx, ny = cx + dx, cy + dy
                    if 0 <= nx < c and 0 <= ny < c:
                        nb |= dst[ny][nx]
            dnb = _dil_hue_mask(nb)
            for h in range(12):
                if m & (1 << h):
                    tot += 1
                    if not (dnb & (1 << h)):
                        miss += 1
    return (miss / tot) if tot >= 3 else 0.0


def _img_rgb_mae(raster_feats, vec_info):
    """Max 4x4 block-averaged RGB MAE between embedded vector images and raster."""
    rgrid = raster_feats.get("rgb_grid")
    if not rgrid or not vec_info.box or not vec_info.images:
        return 0.0
    rg = len(rgrid)
    bx0, by0, bx1, by1 = vec_info.box
    bw, bh = bx1 - bx0, by1 - by0
    if bw <= 0 or bh <= 0:
        return 0.0
    y_down = bool(vec_info.canvas and vec_info.canvas.y_down)
    worst = 0.0
    for im in vec_info.images:
        feats = im.get("features")
        if not feats or not feats.get("rgb_grid"):
            continue
        igrid = feats["rgb_grid"]
        ig = len(igrid)
        if ig < 4:
            continue
        ix0, iy0, ix1, iy1 = im["box"]
        u0 = (ix0 - bx0) / bw
        u1 = (ix1 - bx0) / bw
        if y_down:
            v0 = (iy0 - by0) / bh
            v1 = (iy1 - by0) / bh
        else:
            v0 = 1.0 - (iy1 - by0) / bh
            v1 = 1.0 - (iy0 - by0) / bh
        if u1 - u0 < 0.08 or v1 - v0 < 0.08:
            continue
        blk = ig // 4
        bdiffs = []
        for by in range(4):
            for bx in range(4):
                ir = ig_ = ib = 0.0
                cnt = 0
                for y in range(by * blk, (by + 1) * blk):
                    for x in range(bx * blk, (bx + 1) * blk):
                        c = igrid[y][x]
                        ir += c[0]
                        ig_ += c[1]
                        ib += c[2]
                        cnt += 1
                ir /= cnt
                ig_ /= cnt
                ib /= cnt
                su0 = u0 + (u1 - u0) * bx / 4
                su1 = u0 + (u1 - u0) * (bx + 1) / 4
                sv0 = v0 + (v1 - v0) * by / 4
                sv1 = v0 + (v1 - v0) * (by + 1) / 4
                rr = rg_ = rb = 0.0
                rc = 0
                for gy in range(max(0, int(sv0 * rg)), min(rg, int(sv1 * rg) + 1)):
                    if gy / rg < v0 or (gy + 1) / rg > v1:
                        continue
                    fy = (gy + 0.5) / rg
                    if not (sv0 <= fy <= sv1):
                        continue
                    for gx in range(max(0, int(su0 * rg)), min(rg, int(su1 * rg) + 1)):
                        if gx / rg < u0 or (gx + 1) / rg > u1:
                            continue
                        fx = (gx + 0.5) / rg
                        if not (su0 <= fx <= su1):
                            continue
                        p = rgrid[gy][gx]
                        rr += p[0]
                        rg_ += p[1]
                        rb += p[2]
                        rc += 1
                if rc:
                    bdiffs.append((abs(rr / rc - ir) + abs(rg_ / rc - ig_) + abs(rb / rc - ib)) / 3.0)
        if len(bdiffs) >= 4:
            mae = sum(bdiffs) / len(bdiffs)
            if mae > worst:
                worst = mae
    return worst


FULL = {
    "ids": "normalized",
    "tex_width": True,
    "dpi": "effective",
    "pseudo": True,
    "drift": "full",
    "signals": ("aspect", "layout", "text", "colour", "time"),
    "aspect_tol": "fixed",
    "dark_layout": True,
    "spatial_colour": True,
}


def collect(paths, tex=None, mtimes=None):
    """Parse every file once. The result feeds evaluate() any number of times."""
    files = scan(paths)
    tex_path = tex
    if tex_path is None:
        texs = [ap for rel, ap in files if ext_of(rel) == "tex"]
        if len(texs) == 1:
            tex_path = texs[0]
    parsed = []
    for rel, ap in files:
        ext = ext_of(rel)
        if ext not in KNOWN_EXT or ext == "tex":
            continue
        entry = {"rel": rel, "abs": ap, "ext": ext, "info": None}
        try:
            if ext in RASTER_EXT:
                entry["info"] = parse_raster(ap)
            elif ext in VECTOR_EXT or ext == "ai":
                entry["info"] = parse_vector(ap)
            elif ext in SOURCE_EXT:
                entry["info"] = parse_source(ap)
        except Exception as exc:  # noqa: BLE001 - report any parser failure as a finding
            entry["error"] = "%s: %s" % (type(exc).__name__, exc)
        mt = (mtimes or {}).get(rel)
        entry["mtime"] = os.stat(ap).st_mtime if mt is None else mt
        parsed.append(entry)
    with_tex = None
    if tex_path:
        with open(tex_path, encoding="utf-8", errors="replace") as fh:
            with_tex = fh.read()
    return {"entries": parsed, "tex_path": tex_path, "tex_text": with_tex}


def audit(paths, tex=None, preset=None, column=None, width=None, kinds=None, mtimes=None, strict=False, cfg=None):
    return evaluate(collect(paths, tex, mtimes), preset, column, width, kinds, strict, cfg)


def evaluate(bundle, preset=None, column=None, width=None, kinds=None, strict=False, cfg=None):
    cfg = dict(FULL, **(cfg or {}))
    presets = load_presets()
    kinds = kinds or {}
    tex_path = bundle["tex_path"]
    tinfo = parse_tex_text(bundle["tex_text"], preset) if tex_path else None
    preset = preset or (tinfo.preset if tinfo else None) or presets["default"]
    journal = presets["journals"][preset]
    col_in = parse_length(journal["column"])
    text_in = parse_length(journal["text"])
    thresholds = presets["thresholds"]
    default_width = None
    width_from = "preset:column"
    if width:
        default_width = parse_length(width)
        if default_width is None or not math.isfinite(default_width) or default_width <= 0:
            raise ValueError("print width must be a finite positive length: %r" % width)
        width_from = "cli"
    elif column == "double":
        default_width = text_in
        width_from = "preset:text"
    else:
        default_width = col_in

    findings = []
    units = {}
    entries = []
    for src in bundle["entries"]:
        entry = dict(src)
        rel, ext, info = entry["rel"], entry["ext"], entry["info"]
        entry["slots"] = slots_for(rel, getattr(info, "inkscape", False))
        if ext == "ai":
            entry["slots"] = ["source"]
        fid = figure_id(rel) if cfg["ids"] == "normalized" else _exact_id(rel)
        if not safe_name(rel):
            findings.append(
                _finding(
                    unit_key(fid) if fid else "-",
                    "bad-filename",
                    "FAIL",
                    [rel],
                    "file name contains spaces or characters outside [A-Za-z0-9._-]",
                )
            )
        if fid is None:
            findings.append(_finding("-", "unmapped-file", "WARN", [rel], "file does not map to a figure number"))
            continue
        entry["unit"] = unit_key(fid)
        entries.append(entry)
        units.setdefault(entry["unit"], []).append(entry)
        err = entry.get("error") or getattr(info, "error", None)
        if err and not (ext in RASTER_EXT and info is not None and info.width):
            findings.append(_finding(entry["unit"], "unreadable", "FAIL", [rel], "cannot parse: %s" % err))

    if not units:
        findings.append(_finding("-", "no-figures", "FAIL", [], "no files map to a numbered figure bundle"))

    # ---- collisions
    for u, ents in units.items():
        by_ext = {}
        for e in ents:
            by_ext.setdefault(e["ext"].replace("tiff", "tif").replace("jpeg", "jpg"), []).append(e["rel"])
        for ext, rels in by_ext.items():
            if len(rels) > 1:
                findings.append(
                    _finding(u, "id-collision", "FAIL", rels, "%d .%s files map to %s" % (len(rels), ext, u))
                )

    # ---- manuscript closure
    unit_width = {}
    unit_width_from = {}
    referenced = set()
    if tinfo:
        relset = {e["rel"].lower(): e for e in entries}
        env_of_unit = {}
        for inc in tinfo.includes:
            target = None
            cands = [inc.path] + [gp.rstrip("/") + "/" + inc.path for gp in tinfo.graphicspath]
            for c in cands:
                c = c.lstrip("./").lower()
                for ext in ("", ".pdf", ".eps", ".png", ".tif", ".svg", ".jpg"):
                    if (c + ext) in relset:
                        target = relset[c + ext]["unit"]
                        break
                    base = os.path.basename(c + ext)
                    hits = [e for r, e in relset.items() if os.path.basename(r) == base]
                    if hits:
                        target = hits[0]["unit"]
                        break
                if target:
                    break
            if target is None and cfg["ids"] == "normalized":
                fid = figure_id(inc.path)
                if fid and unit_key(fid) in units:
                    target = unit_key(fid)
            if target is None:
                fid = figure_id(inc.path) if cfg["ids"] == "normalized" else _exact_id(inc.path)
                findings.append(
                    _finding(
                        unit_key(fid) if fid else "-",
                        "tex-missing-file",
                        "FAIL",
                        [inc.path],
                        "line %d includes %s but no matching file is in the bundle" % (inc.line, inc.path),
                    )
                )
                continue
            referenced.add(target)
            env_of_unit.setdefault(target, []).append(inc)
            w = inc.width_in if cfg["tex_width"] else default_width
            if w is None and inc.height_in is not None:
                asp = _unit_aspect(units.get(target, []))
                if asp:
                    w = inc.height_in * asp
            if w is None:
                w = text_in if inc.env == "figure*" else col_in
            if not cfg["tex_width"]:
                w = default_width
            if w > unit_width.get(target, 0):
                unit_width[target] = w
                unit_width_from[target] = "tex:%d" % inc.line
            if inc.width_in and inc.height_in and not inc.keepaspect:
                asp = _unit_aspect(units.get(target, []))
                if asp:
                    want = inc.width_in / inc.height_in
                    if abs(want / asp - 1) > 0.01:
                        findings.append(
                            _finding(
                                target,
                                "tex-distortion",
                                "FAIL",
                                [inc.path],
                                "line %d forces width/height ratio %.3f but the figure is %.3f" % (inc.line, want, asp),
                                forced=r3(want),
                                actual=r3(asp),
                            )
                        )
        for u, incs in env_of_unit.items():
            if len(incs) > 1 and len({i.line for i in incs}) > 1:
                findings.append(
                    _finding(
                        u,
                        "tex-duplicate",
                        "WARN",
                        sorted({i.path for i in incs}),
                        "%s is included %d times (lines %s)" % (u, len(incs), ", ".join(str(i.line) for i in incs)),
                    )
                )
        for u, ents in units.items():
            parent = u.rstrip("abcdefghijklmnopqrstuvwxyz")
            kids = [k for k in units if k != u and k.rstrip("abcdefghijklmnopqrstuvwxyz") == u]
            if u in referenced or parent in referenced or any(k in referenced for k in kids):
                continue
            findings.append(
                _finding(
                    u, "orphan-figure", "WARN", [e["rel"] for e in ents], "%s is not referenced by the manuscript" % u
                )
            )

    # ---- slots
    for u, ents in units.items():
        slots = {s for e in ents for s in e["slots"]}
        parent = u.rstrip("abcdefghijklmnopqrstuvwxyz")
        kids = [k for k in units if k != u and k.rstrip("abcdefghijklmnopqrstuvwxyz") == u]
        if parent != u and "source" in {s for e in units.get(parent, []) for s in e["slots"]}:
            slots.add("source")
        if kids and slots == {"source"}:
            continue
        if "raster" not in slots:
            findings.append(
                _finding(u, "missing-raster", "FAIL", [e["rel"] for e in ents], "%s has no PNG/TIFF export" % u)
            )
        if "vector" not in slots:
            findings.append(
                _finding(u, "missing-vector", "FAIL", [e["rel"] for e in ents], "%s has no EPS/PDF/SVG export" % u)
            )
        if "source" not in slots:
            findings.append(
                _finding(u, "missing-source", "WARN", [e["rel"] for e in ents], "%s has no editable source" % u)
            )

    # ---- resolution & vector integrity
    dpi_rows = {}
    for e in entries:
        u = e["unit"]
        info = e["info"]
        width_in = unit_width.get(u, default_width)
        if e["ext"] in RASTER_EXT and info is not None and info.width:
            kind = kinds.get(u) or classify(info.features)
            thr = thresholds[kind]
            eff = info.width / width_in
            if cfg["dpi"] == "nominal":
                eff = info.nominal_dpi if info.nominal_dpi else 72.0
            dpi_rows.setdefault(u, []).append(
                {
                    "file": e["rel"],
                    "px": info.width,
                    "eff": r1(eff),
                    "nominal": r1(info.nominal_dpi) if info.nominal_dpi else None,
                    "kind": kind,
                    "threshold": thr,
                }
            )
            if eff < thr:
                nom = " (header claims %s dpi)" % r1(info.nominal_dpi) if info.nominal_dpi else ""
                findings.append(
                    _finding(
                        u,
                        "low-dpi",
                        "FAIL",
                        [e["rel"]],
                        "%d px over %.2f in = %.1f dpi < %d (%s)%s" % (info.width, width_in, r1(eff), thr, kind, nom),
                        eff=r1(eff),
                        threshold=thr,
                        width_in=r3(width_in),
                    )
                )
            if e["ext"] in ("jpg", "jpeg"):
                findings.append(
                    _finding(
                        u, "lossy-raster", "WARN", [e["rel"]], "JPEG compression blurs line art; export PNG or TIFF"
                    )
                )
        if e["ext"] in VECTOR_EXT | {"ai"} and info is not None and info.box:
            box = info.box
            area = (box[2] - box[0]) * (box[3] - box[1])
            big = None
            for im in info.images:
                b = im["box"]
                cov = (
                    max(0.0, min(b[2], box[2]) - max(b[0], box[0]))
                    * max(0.0, min(b[3], box[3]) - max(b[1], box[1]))
                    / area
                )
                if big is None or cov > big[0]:
                    big = (cov, im)
            marks = info.canvas.marks if info.canvas else 0
            if big and big[0] >= 0.85 and marks <= 2 and info.glyphs == 0 and e["ext"] != "ai":
                e["pseudo"] = True
                if cfg["pseudo"]:
                    im = big[1]
                    frac_w = (im["box"][2] - im["box"][0]) / (box[2] - box[0])
                    eff = im["w"] / (width_in * frac_w) if frac_w > 0 else 0.0
                    kind = kinds.get(u) or classify(im["features"])
                    thr = thresholds[kind]
                    level = "FAIL" if eff < thr else "WARN"
                    findings.append(
                        _finding(
                            u,
                            "pseudo-vector",
                            level,
                            [e["rel"]],
                            ".%s wraps a single %dx%d bitmap (%.1f dpi at %.2f in)"
                            % (e["ext"], im["w"], im["h"], r1(eff), width_in),
                            eff=r1(eff),
                            threshold=thr,
                        )
                    )
            if info.fonts_missing:
                findings.append(
                    _finding(
                        u,
                        "font-not-embedded",
                        "WARN",
                        [e["rel"]],
                        "fonts not embedded/outlined: %s" % ", ".join(info.fonts_missing),
                    )
                )

    # ---- drift
    for u, ents in units.items():
        if cfg["drift"] == "full":
            findings.extend(_drift(u, ents, cfg))
        elif cfg["drift"] == "mtime":
            findings.extend(_drift_mtime(u, ents))

    findings.sort(key=lambda f: (natural_key(f["unit"]), f["code"], f["files"]))
    unit_rows = []
    for u in sorted(units, key=natural_key):
        ents = units[u]
        lv = [f["level"] for f in findings if f["unit"] == u]
        status = "FAIL" if "FAIL" in lv else ("WARN" if "WARN" in lv else "PASS")
        unit_rows.append(
            {
                "unit": u,
                "files": {s: sorted(e["rel"] for e in ents if s in e["slots"]) for s in ("source", "vector", "raster")},
                "width_in": r3(unit_width.get(u, default_width)),
                "width_from": unit_width_from.get(u, width_from),
                "dpi": sorted(dpi_rows.get(u, []), key=lambda d: d["file"]),
                "status": status,
            }
        )
    n_fail = sum(1 for f in findings if f["level"] == "FAIL")
    n_warn = sum(1 for f in findings if f["level"] == "WARN")
    return {
        "tool": "figrelease",
        "version": __version__,
        "preset": preset,
        "column_in": r3(col_in),
        "text_in": r3(text_in),
        "tex": os.path.basename(tex_path) if tex_path else None,
        "strict": strict,
        "units": unit_rows,
        "findings": findings,
        "summary": {
            "FAIL": n_fail,
            "WARN": n_warn,
            "units": len(unit_rows),
            "files": len(entries),
            "pass": n_fail == 0 and (not strict or n_warn == 0),
        },
    }


def _unit_aspect(ents):
    for e in sorted(ents, key=lambda e: e["rel"]):
        info = e["info"]
        if e["ext"] in RASTER_EXT and info is not None and info.width and info.height:
            return info.width / info.height
    for e in sorted(ents, key=lambda e: e["rel"]):
        info = e["info"]
        if e["ext"] in VECTOR_EXT and info is not None and info.box:
            b = info.box
            return (b[2] - b[0]) / (b[3] - b[1])
    return None


def _exact_id(rel):
    stem = os.path.basename(rel).rsplit(".", 1)[0].lower()
    return (stem, None)


def _drift_mtime(u, ents):
    ex = [e for e in ents if e["ext"] in RASTER_EXT | VECTOR_EXT | SOURCE_EXT]
    if len(ex) < 2:
        return []
    lo = min(ex, key=lambda e: e["mtime"])
    hi = max(ex, key=lambda e: e["mtime"])
    if hi["mtime"] - lo["mtime"] > TIME_WINDOW:
        return [
            _finding(
                u,
                "drift-time",
                "WARN",
                [lo["rel"], hi["rel"]],
                "modification times differ by %.1f h" % ((hi["mtime"] - lo["mtime"]) / 3600),
            )
        ]
    return []


def _raster_time(info):
    if info.time:
        return info.time
    for key in ("Creation Time", "date:modify", "date:create", "CreationDate"):
        if key in info.text:
            t = parse_date(info.text[key])
            if t:
                return t
    return None


def _drift(u, ents, cfg=FULL):
    out = []
    sig = set(cfg["signals"])
    rasters = [e for e in ents if e["ext"] in RASTER_EXT and e["info"] is not None and e["info"].width]
    vectors = [
        e for e in ents if e["ext"] in VECTOR_EXT | {"ai"} and e["info"] is not None and getattr(e["info"], "box", None)
    ]
    sources = [e for e in ents if e["ext"] in SOURCE_EXT and e["info"] is not None and e["ext"] != "ai"]
    rasters.sort(key=lambda e: e["rel"])
    vectors.sort(key=lambda e: e["rel"])
    sources.sort(key=lambda e: e["rel"])
    # D1 aspect
    aspects = []
    for e in rasters:
        aspects.append((e["rel"], e["info"].width / e["info"].height))
    for e in vectors:
        b = e["info"].box
        aspects.append((e["rel"], (b[2] - b[0]) / (b[3] - b[1])))
    if len(aspects) >= 2 and "aspect" in sig:
        ref = aspects[0]
        bad = [a for a in aspects[1:] if abs(a[1] / ref[1] - 1) > ASPECT_TOL]
        if bad:
            out.append(
                _finding(
                    u,
                    "drift-aspect",
                    "FAIL",
                    [ref[0]] + [b[0] for b in bad],
                    "aspect ratio differs: " + ", ".join("%s %.4f" % (n, a) for n, a in [ref] + bad),
                    aspects={n: r3(a) for n, a in aspects},
                )
            )
    # D2 layout
    grids = []
    dgrids = []
    for e in rasters:
        f = e["info"].features
        if f:
            grids.append((e["rel"], f["grid"]))
            if f.get("dark_grid"):
                dgrids.append((e["rel"], f["dark_grid"]))
    for e in vectors:
        if e.get("pseudo"):
            continue
        c = e["info"].canvas
        if c is not None and (c.marks >= 3 or e["info"].images):
            grids.append((e["rel"], c.grid()))
            dgrids.append((e["rel"], c.dark_grid()))
    if len(grids) >= 2 and "layout" in sig:
        layout_hit = set()
        for other in grids[1:]:
            s = _grid_sim(grids[0][1], other[1])
            if s < LAYOUT_MIN:
                pair = tuple(sorted((grids[0][0], other[0])))
                layout_hit.add(pair)
                out.append(
                    _finding(
                        u,
                        "drift-layout",
                        "WARN",
                        [grids[0][0], other[0]],
                        "layout occupancy agreement %.2f < %.2f" % (s, LAYOUT_MIN),
                        similarity=r3(s),
                    )
                )
        if cfg.get("dark_layout", True) and len(dgrids) >= 2:
            for other in dgrids[1:]:
                pair = tuple(sorted((dgrids[0][0], other[0])))
                if pair in layout_hit:
                    continue
                s = _grid_sim(dgrids[0][1], other[1])
                if s < DARK_LAYOUT_MIN:
                    out.append(
                        _finding(
                            u,
                            "drift-layout",
                            "WARN",
                            [dgrids[0][0], other[0]],
                            "dark-ink structure agreement %.2f < %.2f" % (s, DARK_LAYOUT_MIN),
                            similarity=r3(s),
                        )
                    )
    # D3 text
    vec_tokens = [
        (e["rel"], text_tokens(e["info"].texts)) for e in vectors if e["info"].texts_reliable and e["info"].texts
    ]
    if "text" not in sig:
        vec_tokens, sources_t = [], []
    else:
        sources_t = sources
    for a, b in zip(vec_tokens, vec_tokens[1:]):
        if a[1] != b[1]:
            diff = sorted(a[1] ^ b[1])
            out.append(
                _finding(
                    u,
                    "drift-text",
                    "FAIL",
                    [a[0], b[0]],
                    "text differs between exports: %s" % ", ".join(diff[:8]),
                    tokens=diff,
                )
            )
    for s in sources_t:
        st = text_tokens(s["info"].texts)
        if not st:
            continue
        for name, vt in vec_tokens:
            if s["info"].labels_exact:
                diff = sorted(st ^ vt)
            else:
                diff = sorted(t for t in vt - st if not t.startswith("("))
            if diff:
                out.append(
                    _finding(
                        u,
                        "drift-text",
                        "FAIL",
                        [s["rel"], name],
                        "labels in %s and %s disagree: %s" % (s["rel"], name, ", ".join(diff[:8])),
                        tokens=diff,
                    )
                )
    # D3 colour (global hue + spatial hue + embedded-image colour/luminance)
    colour_views = []
    for e in rasters:
        f = e["info"].features
        if f:
            colour_views.append((e["rel"], _hue_set(f, HUE_MIN), _hue_set(f, 0.001)))
    for e in vectors:
        if e.get("pseudo"):
            continue
        c = e["info"].canvas
        if c is not None and (c.marks or e["info"].images):
            colour_views.append((e["rel"], set(c.hues), set(c.hues)))
    if len(colour_views) >= 2 and "colour" in sig:
        colour_hit = set()
        ref = colour_views[0]
        for other in colour_views[1:]:
            extra = ref[1] - _dil_hues(other[2])
            missing = other[1] - _dil_hues(ref[2])
            if extra or missing:
                pair = tuple(sorted((ref[0], other[0])))
                colour_hit.add(pair)
                reason = "hue sets differ: %s %s vs %s %s" % (
                    ref[0],
                    sorted(ref[1]) or "grayscale",
                    other[0],
                    sorted(other[1]) or "grayscale",
                )
                out.append(_finding(u, "drift-colour", "FAIL", [ref[0], other[0]], reason))
        if cfg.get("spatial_colour", True):
            for r in rasters:
                rf = r["info"].features
                if not rf:
                    continue
                for v in vectors:
                    if v.get("pseudo"):
                        continue
                    c = v["info"].canvas
                    if c is None or not (c.marks or v["info"].images):
                        continue
                    pair = tuple(sorted((r["rel"], v["rel"])))
                    if pair in colour_hit:
                        continue
                    miss_rv = _spatial_hue_miss(rf["hue_strong"], c.hue_grid)
                    miss_vr = _spatial_hue_miss(c.hue_grid, rf["hue_any"])
                    miss = max(miss_rv, miss_vr)
                    if miss > HUE_SPATIAL_MAX:
                        colour_hit.add(pair)
                        out.append(
                            _finding(
                                u,
                                "drift-colour",
                                "FAIL",
                                [r["rel"], v["rel"]],
                                "spatial hue layout disagrees (%.0f%% mismatch)" % (miss * 100),
                                mismatch=r3(miss),
                            )
                        )
                        continue
                    mae = _img_rgb_mae(rf, v["info"])
                    if mae > IMG_MAE_MAX:
                        colour_hit.add(pair)
                        out.append(
                            _finding(
                                u,
                                "drift-colour",
                                "FAIL",
                                [r["rel"], v["rel"]],
                                "embedded image colour/luminance differs (MAE %.1f > %.1f)" % (mae, IMG_MAE_MAX),
                                mae=r1(mae),
                            )
                        )
            for i in range(len(vectors)):
                if vectors[i].get("pseudo"):
                    continue
                ci = vectors[i]["info"].canvas
                if ci is None or not (ci.marks or vectors[i]["info"].images):
                    continue
                for j in range(i + 1, len(vectors)):
                    if vectors[j].get("pseudo"):
                        continue
                    cj = vectors[j]["info"].canvas
                    if cj is None or not (cj.marks or vectors[j]["info"].images):
                        continue
                    pair = tuple(sorted((vectors[i]["rel"], vectors[j]["rel"])))
                    if pair in colour_hit:
                        continue
                    miss = max(_spatial_hue_miss(ci.hue_grid, cj.hue_grid), _spatial_hue_miss(cj.hue_grid, ci.hue_grid))
                    if miss > HUE_SPATIAL_MAX:
                        colour_hit.add(pair)
                        out.append(
                            _finding(
                                u,
                                "drift-colour",
                                "FAIL",
                                [vectors[i]["rel"], vectors[j]["rel"]],
                                "spatial hue layout disagrees (%.0f%% mismatch)" % (miss * 100),
                                mismatch=r3(miss),
                            )
                        )
    # D4 time (embedded metadata timestamps only; filesystem mtime is unreliable across git/sync)
    if "time" not in sig:
        return out
    exports = []
    for e in rasters + vectors:
        t = to_epoch(_raster_time(e["info"]) if e in rasters else e["info"].time)
        if t is not None:
            exports.append((e["rel"], t))
    if len(exports) >= 2:
        lo = min(exports, key=lambda x: x[1][0])
        hi = max(exports, key=lambda x: x[1][0])
        slack = NAIVE_SLACK if (lo[1][1] or hi[1][1]) else 0.0
        if hi[1][0] - lo[1][0] > TIME_WINDOW + slack:
            out.append(
                _finding(
                    u,
                    "drift-time",
                    "WARN",
                    [lo[0], hi[0]],
                    "%s was exported %.1f h after %s" % (hi[0], (hi[1][0] - lo[1][0]) / 3600, lo[0]),
                )
            )
    if exports:
        newest = max(t[0] for _, t in exports)
        naive = any(t[1] for _, t in exports)
        for s in sources:
            t = to_epoch(s["info"].time)
            if t is None:
                continue
            slack = NAIVE_SLACK if (naive or t[1]) else 0.0
            if t[0] > newest + STALE_WINDOW + slack:
                out.append(
                    _finding(
                        u,
                        "drift-time",
                        "WARN",
                        [s["rel"]],
                        "%s was edited %.1f h after the newest export" % (s["rel"], (t[0] - newest) / 3600),
                    )
                )
    return out
