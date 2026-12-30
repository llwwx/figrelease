"""Report renderers: terminal matrix, JSON, submission manifest, SVG dashboard."""

from __future__ import annotations

import hashlib
import json
import re

from .bundle import ext_of, figure_id, scan

DRIFT_CODES = ("drift-aspect", "drift-layout", "drift-text", "drift-colour", "drift-time")

# Visual tokens shared with the figures and space/ (see docs/style.md).
INK = "#1d2433"
MUTED = "#6b7385"
RULE = "#d5d9e2"
PANEL = "#f3f4f7"
PASS = "#2a8c82"
WARN = "#d99a2b"
FAIL = "#b8323a"
SLOT = "#36507a"
FONT = "Helvetica, Arial, sans-serif"


def to_json(report):
    return json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False)


def _literal(value):
    """Keep paths and diagnostics inside one Markdown code span, even with backticks."""
    text = re.sub(r"[\r\n]+", " ", value)
    fence = "`" * (1 + max(map(len, re.findall(r"`+", text)), default=0))
    return f"{fence} {text} {fence}"


def checklist(report):
    """Include bundle-wide findings and missing TeX references without a matching unit."""
    groups = {"Blocking": [], "Advisory": []}
    for item in report["findings"]:
        section = "Blocking" if item["level"] == "FAIL" or report["strict"] else "Advisory"
        files = ", ".join(map(_literal, item["files"]))
        label = _literal(item["unit"] if item["unit"] != "-" else "bundle")
        line = f"- [ ] **{item['level']}** {label} · {_literal(item['code'])} · {_literal(item['message'])}"
        groups[section].append(f"{line} — {files}" if files else line)
    lines = ["# Figure review", "", "Result · " + ("PASS" if report["summary"]["pass"] else "FAIL")]
    for title, rows in groups.items():
        lines.extend(["", f"## {title} ({len(rows)})", "", *(rows or ["None."])])
    return "\n".join(lines) + "\n"


def table(report):
    rows = [("Figure", "Src", "Vec", "Ras", "Width", "Eff.DPI", "Drift", "Status")]
    for u in report["units"]:
        f = u["files"]
        effs = [d["eff"] for d in u["dpi"]]
        drift = sorted(
            {
                x["code"].split("-", 1)[1]
                for x in report["findings"]
                if x["unit"] == u["unit"] and x["code"] in DRIFT_CODES
            }
        )
        rows.append(
            (
                u["unit"],
                "+" if f["source"] else "-",
                "+" if f["vector"] else "-",
                "+" if f["raster"] else "-",
                "%.2fin" % u["width_in"],
                ("%.1f" % min(effs)) if effs else "-",
                ",".join(drift) or "-",
                u["status"],
            )
        )
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    lines = ["  ".join(c.ljust(widths[i]) for i, c in enumerate(r)).rstrip() for r in rows]
    lines.insert(1, "  ".join("-" * w for w in widths))
    out = [
        "figrelease %s  preset=%s  column=%.2fin  text=%.2fin%s"
        % (
            report["version"],
            report["preset"],
            report["column_in"],
            report["text_in"],
            ("  tex=" + report["tex"]) if report["tex"] else "",
        )
    ]
    out += lines
    if report["findings"]:
        out.append("")
        for x in report["findings"]:
            out.append("%-4s %-6s %-18s %s" % (x["level"], x["unit"], x["code"], x["message"]))
    s = report["summary"]
    out.append("")
    out.append(
        "%d figure(s), %d file(s): %d FAIL, %d WARN -> %s"
        % (s["units"], s["files"], s["FAIL"], s["WARN"], "PASS" if s["pass"] else "FAIL")
    )
    return "\n".join(out)


def canonical_name(rel, slots):
    fid = figure_id(rel)
    if fid is None:
        return None
    num = fid[0][3:]
    sub = fid[1] or ""
    ext = ext_of(rel).replace("tiff", "tif").replace("jpeg", "jpg")
    if "source" in slots and "vector" not in slots and "raster" not in slots:
        return "Fig%s%s_source.%s" % (num, sub, ext)
    return "Fig%s%s.%s" % (num, sub, ext)


def manifest(report, paths):
    absmap = {rel: ap for rel, ap in scan(paths)}
    lines = [
        "# Submission figure manifest",
        "",
        "Preset: %s (column %.2f in, text %.2f in). Result: %s."
        % (report["preset"], report["column_in"], report["text_in"], "PASS" if report["summary"]["pass"] else "FAIL"),
        "",
        "| Figure | Slot | File | Submit as | SHA-256 (first 16) | Status |",
        "|---|---|---|---|---|---|",
    ]
    for u in report["units"]:
        for slot in ("source", "vector", "raster"):
            for rel in u["files"][slot]:
                if slot == "source" and rel in u["files"]["vector"]:
                    continue
                ap = absmap.get(rel)
                digest = "-"
                if ap:
                    h = hashlib.sha256()
                    with open(ap, "rb") as fh:
                        for chunk in iter(lambda: fh.read(1 << 20), b""):
                            h.update(chunk)
                    digest = h.hexdigest()[:16]
                slots = [s for s in ("source", "vector", "raster") if rel in u["files"][s]]
                lines.append(
                    "| %s | %s | `%s` | `%s` | `%s` | %s |"
                    % (u["unit"], slot, rel, canonical_name(rel, slots) or rel, digest, u["status"])
                )
    return "\n".join(lines) + "\n"


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def dashboard_svg(report):
    units = report["units"]
    row_h = 30
    top = 92
    width = 880
    height = top + row_h * max(1, len(units)) + 64
    col = {"unit": 24, "slots": 120, "dpi": 300, "drift": 590, "status": 800}
    status_c = {"PASS": PASS, "WARN": WARN, "FAIL": FAIL}
    s = report["summary"]
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" font-family="%s">'
        % (width, height, width, height, FONT),
        '<rect width="%d" height="%d" fill="#ffffff"/>' % (width, height),
        '<text x="24" y="32" font-size="17" font-weight="700" fill="%s">Figure bundle acceptance</text>' % INK,
        '<text x="24" y="52" font-size="11" fill="%s">figrelease %s · preset %s · column %.2f in · text %.2f in%s</text>'
        % (
            MUTED,
            _esc(report["version"]),
            _esc(report["preset"]),
            report["column_in"],
            report["text_in"],
            (" · " + _esc(report["tex"])) if report["tex"] else "",
        ),
        '<text x="%d" y="32" font-size="13" font-weight="700" fill="%s" text-anchor="end">%s</text>'
        % (width - 24, PASS if s["pass"] else FAIL, "PASS" if s["pass"] else "FAIL"),
        '<text x="%d" y="52" font-size="11" fill="%s" text-anchor="end">%d figures · %d FAIL · %d WARN</text>'
        % (width - 24, MUTED, s["units"], s["FAIL"], s["WARN"]),
    ]
    hy = top - 14
    for key, label in (
        ("unit", "Figure"),
        ("slots", "Source · Vector · Raster"),
        ("dpi", "Effective DPI at print width"),
        ("drift", "Cross-format drift"),
        ("status", "Status"),
    ):
        out.append(
            '<text x="%d" y="%d" font-size="10" font-weight="700" fill="%s">%s</text>' % (col[key], hy, MUTED, label)
        )
    out.append(
        '<line x1="24" y1="%d" x2="%d" y2="%d" stroke="%s" stroke-width="1"/>' % (top - 8, width - 24, top - 8, RULE)
    )
    for i, u in enumerate(units):
        y = top + i * row_h
        cy = y + row_h / 2
        if i % 2 == 0:
            out.append('<rect x="16" y="%d" width="%d" height="%d" fill="%s"/>' % (y, width - 32, row_h, PANEL))
        out.append(
            '<text x="%d" y="%.1f" font-size="12" font-weight="700" fill="%s">%s</text>'
            % (col["unit"], cy + 4, INK, _esc(u["unit"]))
        )
        for k, slot in enumerate(("source", "vector", "raster")):
            x = col["slots"] + k * 56
            have = bool(u["files"][slot])
            out.append(
                '<rect x="%d" y="%.1f" width="48" height="16" rx="3" fill="%s" stroke="%s"/>'
                % (x, cy - 8, SLOT if have else "#ffffff", SLOT if have else FAIL)
            )
            out.append(
                '<text x="%d" y="%.1f" font-size="9" text-anchor="middle" fill="%s">%s</text>'
                % (x + 24, cy + 3, "#ffffff" if have else FAIL, slot[:3].upper())
            )
        bar_x, bar_w = col["dpi"], 250
        out.append(
            '<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="%s" stroke-width="4" stroke-linecap="round"/>'
            % (bar_x, cy, bar_x + bar_w, cy, RULE)
        )
        if u["dpi"]:
            d = min(u["dpi"], key=lambda r: r["eff"] / r["threshold"])
            scale = bar_w / (d["threshold"] * 2.0)
            tx = bar_x + d["threshold"] * scale
            ex = bar_x + min(d["eff"], d["threshold"] * 2.0) * scale
            colr = PASS if d["eff"] >= d["threshold"] else FAIL
            out.append(
                '<line x1="%d" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="4" stroke-linecap="round"/>'
                % (bar_x, cy, ex, cy, colr)
            )
            out.append(
                '<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" stroke-width="1.2"/>'
                % (tx, cy - 7, tx, cy + 7, INK)
            )
            out.append(
                '<text x="%.1f" y="%.1f" font-size="9" fill="%s">%.0f / %d dpi (%s)</text>'
                % (bar_x + bar_w + 6, cy + 3, colr, d["eff"], d["threshold"], d["kind"])
            )
        codes = {f["code"]: f["level"] for f in report["findings"] if f["unit"] == u["unit"]}
        for k, code in enumerate(DRIFT_CODES):
            x = col["drift"] + 24 + k * 38
            lvl = codes.get(code)
            fill = status_c[lvl] if lvl else "#ffffff"
            out.append(
                '<circle cx="%d" cy="%.1f" r="6" fill="%s" stroke="%s" stroke-width="1"/>'
                % (x, cy, fill, status_c[lvl] if lvl else RULE)
            )
        out.append(
            '<rect x="%d" y="%.1f" width="54" height="18" rx="9" fill="%s"/>'
            % (col["status"], cy - 9, status_c[u["status"]])
        )
        out.append(
            '<text x="%d" y="%.1f" font-size="10" font-weight="700" text-anchor="middle" fill="#ffffff">%s</text>'
            % (col["status"] + 27, cy + 3.5, u["status"])
        )
    ly = top + row_h * max(1, len(units)) + 22
    for k, code in enumerate(DRIFT_CODES):
        x = col["drift"] + 24 + k * 38
        out.append(
            '<text x="%d" y="%d" font-size="8.5" text-anchor="middle" fill="%s">%s</text>'
            % (x, top - 22, MUTED, code.split("-")[1])
        )
    out.append(
        '<text x="24" y="%d" font-size="9.5" fill="%s">Bar: effective DPI = pixel width / print width; tick = threshold for the detected figure class.'
        " Dots: aspect, layout, text, colour, time drift signals.</text>" % (ly, MUTED)
    )
    out.append("</svg>")
    return "\n".join(out) + "\n"
