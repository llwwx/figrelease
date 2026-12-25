"""LaTeX manuscript parsing: figure environments, \\includegraphics widths, labels."""

from __future__ import annotations

import re

from .units import load_presets, parse_length

_COMMENT_RE = re.compile(r"(?<!\\)%.*")
_ENV_RE = re.compile(r"\\begin\{(figure\*?|subfigure|minipage|wrapfigure)\}", re.S)
_INC_RE = re.compile(r"\\includegraphics\s*(?:\[([^\]]*)\])?\s*\{([^}]*)\}")
_LABEL_RE = re.compile(r"\\label\{([^}]*)\}")


class Include:
    def __init__(self, path, env, line, width_in, height_in, keepaspect, width_expr):
        self.path = path
        self.env = env
        self.line = line
        self.width_in = width_in
        self.height_in = height_in
        self.keepaspect = keepaspect
        self.width_expr = width_expr

    def to_dict(self):
        return {
            "path": self.path,
            "env": self.env,
            "line": self.line,
            "width_in": self.width_in,
            "height_in": self.height_in,
            "keepaspect": self.keepaspect,
            "width_expr": self.width_expr,
        }


class TexInfo:
    def __init__(self):
        self.docclass = None
        self.preset = None
        self.graphicspath = []
        self.includes = []
        self.labels = []
        self.twocolumn = False


def strip_comments(text):
    return "\n".join(_COMMENT_RE.sub("", line) for line in text.split("\n"))


def _split_opts(s):
    out = {}
    depth = 0
    cur = ""
    parts = []
    for ch in s or "":
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    for p in parts:
        if "=" in p:
            k, v = p.split("=", 1)
            out[k.strip()] = v.strip().strip("{}").strip()
        elif p.strip():
            out[p.strip()] = "true"
    return out


def _env_spans(text):
    """Return list of (env_name, start, end, arg) for figure-like environments."""
    spans = []
    for m in _ENV_RE.finditer(text):
        name = m.group(1)
        end_tag = "\\end{%s}" % name
        depth = 1
        pos = m.end()
        while depth and pos < len(text):
            nb = text.find("\\begin{%s}" % name, pos)
            ne = text.find(end_tag, pos)
            if ne < 0:
                pos = len(text)
                break
            if 0 <= nb < ne:
                depth += 1
                pos = nb + 1
            else:
                depth -= 1
                pos = ne + len(end_tag)
        arg = None
        if name in ("subfigure", "minipage", "wrapfigure"):
            rest = text[m.end() :]
            am = re.match(r"\s*(?:\[[^\]]*\]\s*)*\{([^}]*)\}", rest)
            if am:
                arg = am.group(1)
        spans.append((name, m.start(), pos, arg))
    return spans


def parse_tex(path, preset=None):
    with open(path, encoding="utf-8", errors="replace") as fh:
        raw = fh.read()
    return parse_tex_text(raw, preset)


def parse_tex_text(raw, preset=None):
    info = TexInfo()
    text = strip_comments(raw)
    m = re.search(r"\\documentclass\s*(?:\[([^\]]*)\])?\s*\{([^}]*)\}", text)
    presets = load_presets()
    if m:
        opts = [o.strip() for o in (m.group(1) or "").split(",")]
        info.docclass = m.group(2).strip()
        info.twocolumn = "twocolumn" in opts or info.docclass in ("IEEEtran", "revtex4-2", "revtex4-1")
        for key, j in presets["journals"].items():
            if info.docclass in j["classes"]:
                info.preset = key
    preset = preset or info.preset or presets["default"]
    j = presets["journals"][preset]
    column = parse_length(j["column"])
    textw = parse_length(j["text"])
    gp = re.search(r"\\graphicspath\s*\{((?:\{[^}]*\})+)\}", text)
    if gp:
        info.graphicspath = re.findall(r"\{([^}]*)\}", gp.group(1))
    spans = _env_spans(text)
    line_starts = [0]
    for i, ch in enumerate(text):
        if ch == "\n":
            line_starts.append(i + 1)

    def line_of(pos):
        lo, hi = 0, len(line_starts) - 1
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if line_starts[mid] <= pos:
                lo = mid
            else:
                hi = mid - 1
        return lo + 1

    for im in _INC_RE.finditer(text):
        pos = im.start()
        enclosing = [s for s in spans if s[1] <= pos < s[2]]
        enclosing.sort(key=lambda s: s[1])
        env = None
        linewidth = column
        for name, _s, _e, arg in enclosing:
            if name == "figure*":
                env = "figure*"
                linewidth = textw
            elif name == "figure":
                env = "figure"
                linewidth = column
            elif name in ("subfigure", "minipage", "wrapfigure") and arg:
                w = parse_length(arg, textw, column, linewidth)
                if w:
                    linewidth = w
        opts = _split_opts(im.group(1))
        wexpr = opts.get("width")
        width = parse_length(wexpr, textw, column, linewidth) if wexpr else None
        height = parse_length(opts.get("height"), textw, column, linewidth) if opts.get("height") else None
        if width is not None and "scale" in opts:
            pass
        info.includes.append(
            Include(
                im.group(2).strip(),
                env,
                line_of(pos),
                width,
                height,
                opts.get("keepaspectratio") == "true",
                wexpr,
            )
        )
    for lm in _LABEL_RE.finditer(text):
        info.labels.append(lm.group(1))
    info.preset = preset
    return info
