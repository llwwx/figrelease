"""Length parsing for LaTeX-style dimensions, converted to inches."""
from __future__ import annotations

import json
import os
import re

UNIT_TO_INCH = {
    "in": 1.0,
    "cm": 1 / 2.54,
    "mm": 1 / 25.4,
    "pt": 1 / 72.27,
    "bp": 1 / 72.0,
    "pc": 12 / 72.27,
    "dd": (1238 / 1157) / 72.27,
    "cc": 12 * (1238 / 1157) / 72.27,
    "px": 1 / 72.0,
    "sp": 1 / (65536 * 72.27),
}

RELATIVE = ("textwidth", "columnwidth", "linewidth", "hsize")

_LEN_RE = re.compile(
    r"^\s*([+-]?(?:\d+\.?\d*|\.\d+))?\s*(?:\\(textwidth|columnwidth|linewidth|hsize)|([a-z]{2}))\s*$"
)


def parse_length(text, textwidth=None, columnwidth=None, linewidth=None):
    """Parse a LaTeX length such as '0.48\\textwidth' or '88mm'. Returns inches or None."""
    if text is None:
        return None
    m = _LEN_RE.match(text)
    if not m:
        return None
    coef_s, rel, unit = m.groups()
    coef = float(coef_s) if coef_s not in (None, "", "+", "-") else 1.0
    if rel:
        base = {
            "textwidth": textwidth,
            "columnwidth": columnwidth,
            "linewidth": linewidth,
            "hsize": linewidth,
        }[rel]
        if base is None:
            return None
        return coef * base
    if unit not in UNIT_TO_INCH:
        return None
    if coef_s is None:
        return None
    return coef * UNIT_TO_INCH[unit]


def load_presets():
    path = os.path.join(os.path.dirname(__file__), "presets.json")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def preset_widths(name):
    presets = load_presets()
    journal = presets["journals"][name]
    return parse_length(journal["column"]), parse_length(journal["text"])
