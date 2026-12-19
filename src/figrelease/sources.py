"""Editable source files: draw.io diagrams, plotting scripts, notebooks."""
from __future__ import annotations

import ast
import base64
import json
import re
import urllib.parse
import zlib

from .vector import parse_date, unescape, xml_events


class SourceInfo:
    def __init__(self, path, fmt):
        self.path = path
        self.format = fmt
        self.texts = []
        self.time = None
        self.embedded_bitmaps = 0
        self.labels_exact = False
        self.error = None

    def to_dict(self):
        return {
            "format": self.format,
            "texts": list(self.texts),
            "time": self.time,
            "embedded_bitmaps": self.embedded_bitmaps,
            "labels_exact": self.labels_exact,
            "error": self.error,
        }


def _strip_html(s):
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return unescape(s).replace("\xa0", " ").strip()


def _drawio_xml(text):
    """Return the uncompressed diagram XML bodies contained in an mxfile."""
    bodies = []
    depth = 0
    buf = []
    for kind, name, attrs in xml_events(text):
        if name == "diagram":
            if kind == "start":
                depth = 1
                buf = []
            elif kind == "end":
                depth = 0
                inner = "".join(buf).strip()
                if inner and "<" not in inner:
                    try:
                        raw = zlib.decompress(base64.b64decode(inner), -15)
                        bodies.append(urllib.parse.unquote(raw.decode("utf-8", "replace")))
                    except (ValueError, zlib.error):
                        pass
            continue
        if depth and kind == "text":
            buf.append(attrs)
    bodies.append(text)
    return bodies


def parse_drawio(path):
    info = SourceInfo(path, "drawio")
    info.labels_exact = True
    with open(path, "rb") as fh:
        text = fh.read().decode("utf-8", "replace")
    m = re.search(r"<mxfile\b[^>]*\bmodified=\"([^\"]+)\"", text)
    if m:
        info.time = parse_date(m.group(1))
    labels = []
    for body in _drawio_xml(text):
        for kind, name, attrs in xml_events(body):
            if kind in ("start", "empty") and name in ("mxCell", "object", "UserObject"):
                val = attrs.get("value") if name == "mxCell" else attrs.get("label")
                if val:
                    s = _strip_html(val)
                    if s:
                        labels.append(s)
                style = attrs.get("style") or ""
                if "image=data:image" in style:
                    info.embedded_bitmaps += 1
    info.texts = labels
    return info


def _py_strings(code):
    out = []
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return [s for _q, s in re.findall(r"([\"'])((?:(?!\1).)*)\1", code)]
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            out.append(node.value)
    return out


def parse_script(path):
    ext = path.rsplit(".", 1)[-1].lower()
    info = SourceInfo(path, ext)
    with open(path, "rb") as fh:
        text = fh.read().decode("utf-8", "replace")
    if ext == "py":
        info.texts = _py_strings(text)
    elif ext == "ipynb":
        try:
            nb = json.loads(text)
            code = "\n".join(
                "".join(c.get("source", [])) for c in nb.get("cells", []) if c.get("cell_type") == "code"
            )
            code = "\n".join(line for line in code.splitlines() if not line.lstrip().startswith(("%", "!")))
            info.texts = _py_strings(code)
        except (ValueError, AttributeError):
            info.error = "unreadable notebook"
    else:
        info.texts = [s for _q, s in re.findall(r"([\"'])((?:(?!\1).)*)\1", text)]
    return info


def parse_source(path):
    ext = path.rsplit(".", 1)[-1].lower()
    if ext in ("drawio", "dio"):
        return parse_drawio(path)
    if ext in ("py", "ipynb", "m", "r", "jl"):
        return parse_script(path)
    return SourceInfo(path, ext)
