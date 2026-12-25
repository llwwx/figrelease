"""Figure-number normalisation and slot grouping."""

from __future__ import annotations

import os
import re

RASTER_EXT = {"png", "tif", "tiff", "jpg", "jpeg"}
VECTOR_EXT = {"eps", "ps", "pdf", "svg", "svgz"}
SOURCE_EXT = {
    "drawio",
    "dio",
    "ai",
    "py",
    "ipynb",
    "m",
    "r",
    "jl",
    "pptx",
    "ppt",
    "vsdx",
    "odg",
    "afdesign",
    "psd",
    "xcf",
    "fig",
    "opj",
    "pzfx",
}
KNOWN_EXT = RASTER_EXT | VECTOR_EXT | SOURCE_EXT | {"tex"}

_PREFIX_RE = re.compile(r"^(?:fig|figure)[\s_\-.]*0*(\d+)(?:[\s_\-.]*([a-z])(?![a-z0-9]))?", re.I)
_ANY_RE = re.compile(r"(?:^|[^a-z0-9])(?:fig|figure)[\s_\-.]*0*(\d+)(?:[\s_\-.]*([a-z])(?![a-z0-9]))?(?![0-9])", re.I)
_SAFE_RE = re.compile(r"^[A-Za-z0-9._-]+$")


def figure_id(filename):
    """Map a filename to ('fig<N>', sub_letter_or_None) or None."""
    stem = os.path.basename(filename)
    if "." in stem:
        stem = stem.rsplit(".", 1)[0]
    if stem.lower().endswith(".drawio"):
        stem = stem[:-7]
    m = _PREFIX_RE.match(stem) or _ANY_RE.search(stem)
    if not m:
        return None
    num = int(m.group(1))
    sub = m.group(2).lower() if m.group(2) else None
    return ("fig%d" % num, sub)


def unit_key(fid):
    return fid[0] + (fid[1] or "")


def natural_key(unit):
    m = re.match(r"fig(\d+)([a-z]?)", unit)
    if not m:
        return (10**9, unit)
    return (int(m.group(1)), m.group(2))


def ext_of(name):
    base = os.path.basename(name).lower()
    return base.rsplit(".", 1)[-1] if "." in base else ""


def slots_for(name, inkscape=False):
    ext = ext_of(name)
    slots = []
    if ext in SOURCE_EXT:
        slots.append("source")
    if ext in VECTOR_EXT:
        slots.append("vector")
        if inkscape and ext in ("svg", "svgz"):
            slots.append("source")
    if ext in RASTER_EXT:
        slots.append("raster")
    return slots


def safe_name(name):
    return bool(_SAFE_RE.match(os.path.basename(name)))


def scan(paths):
    """Collect candidate files from directories/files. Returns list of (relpath, abspath)."""
    out = []
    for root in paths:
        if not (os.path.isfile(root) or os.path.isdir(root)):
            raise FileNotFoundError("figure input does not exist or is not a file/directory: %s" % root)
        if os.path.isfile(root):
            out.append((os.path.basename(root), os.path.abspath(root)))
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d != "__pycache__"]
            for fn in filenames:
                if fn.startswith("."):
                    continue
                ap = os.path.join(dirpath, fn)
                rel = os.path.relpath(ap, root).replace("\\", "/")
                out.append((rel, os.path.abspath(ap)))
    return out
