"""Command-line interface.

Exit codes: 0 = bundle passes, 1 = at least one FAIL (or WARN with --strict),
2 = usage error.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

from . import __version__
from .audit import audit
from .bundle import RASTER_EXT, SOURCE_EXT, VECTOR_EXT, ext_of, scan
from .report import checklist, dashboard_svg, manifest, table, to_json
from .units import load_presets, parse_length


def _inspect(path):
    from .raster import parse_raster
    from .sources import parse_source
    from .vector import parse_vector

    ext = ext_of(path)
    if ext in RASTER_EXT:
        return parse_raster(path).to_dict()
    if ext in VECTOR_EXT or ext == "ai":
        return parse_vector(path).to_dict()
    if ext in SOURCE_EXT:
        return parse_source(path).to_dict()
    raise ValueError("unsupported file type: %s" % path)


def build_parser():
    p = argparse.ArgumentParser(
        prog="figrelease", description="Pre-submission cross-format figure bundle and version-drift auditor."
    )
    p.add_argument("--version", action="version", version="figrelease " + __version__)
    sub = p.add_subparsers(dest="cmd")
    a = sub.add_parser("audit", help="audit a figure folder (and optional .tex manuscript)")
    a.add_argument("paths", nargs="+", help="figure folders or files")
    a.add_argument("--tex", help="LaTeX manuscript; auto-detected when exactly one .tex is in the paths")
    a.add_argument("--preset", help="journal preset (see `figrelease presets`)")
    a.add_argument("--column", choices=["single", "double"], help="print width when no .tex sets it")
    a.add_argument("--width", help="explicit print width, e.g. 3.5in, 88mm, 252pt")
    a.add_argument(
        "--kind", action="append", default=[], metavar="FIG=KIND", help="override figure class: line, mixed or photo"
    )
    a.add_argument("--strict", action="store_true", help="treat WARN as failure")
    a.add_argument("--json", action="store_true", help="print the machine-readable report")
    a.add_argument("--svg", metavar="FILE", help="write the SVG acceptance dashboard")
    a.add_argument("--manifest", metavar="FILE", help="write the submission manifest (Markdown)")
    a.add_argument("--checklist", metavar="FILE", help="write a Markdown checklist grouped by release impact")
    sub.add_parser("presets", help="list journal column presets")
    i = sub.add_parser("inspect", help="dump what figrelease parses from one file")
    i.add_argument("file")
    return p


def _check_outputs(args):
    outputs = [Path(p) for p in (args.svg, args.manifest, args.checklist) if p]
    if not outputs:
        return
    originals = [Path(path) for _, path in scan(args.paths)]
    if args.tex:
        originals.append(Path(args.tex))
    used = []
    for out in outputs:
        if out.resolve() in used or (out.exists() and any(out.samefile(p) for p in originals if p.exists())):
            raise ValueError(f"report path conflicts with an input or another report: {out}")
        if out.exists() and not out.is_file():
            raise ValueError(f"output must be a regular file: {out}")
        used.append(out.resolve())
        originals.append(out)


def main(argv=None):
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    if args.cmd == "presets":
        pr = load_presets()
        for k, j in pr["journals"].items():
            print(
                "%-9s %-24s column %-7s text %-7s classes: %s"
                % (k, j["name"], j["column"], j["text"], ", ".join(j["classes"]))
            )
        print("thresholds (dpi): " + ", ".join("%s=%d" % kv for kv in pr["thresholds"].items()))
        return 0
    if args.cmd == "inspect":
        try:
            print(json.dumps(_inspect(args.file), indent=2, sort_keys=True, default=str))
        except (OSError, ValueError) as exc:
            print("figrelease: %s" % exc, file=sys.stderr)
            return 2
        return 0
    if args.cmd != "audit":
        parser.print_help()
        return 2
    presets = load_presets()
    if args.preset and args.preset not in presets["journals"]:
        print("figrelease: unknown preset %r" % args.preset, file=sys.stderr)
        return 2
    if args.width:
        width = parse_length(args.width)
        if width is None or not math.isfinite(width) or width <= 0:
            print("figrelease: expected finite positive width, got %r" % args.width, file=sys.stderr)
            return 2
    kinds = {}
    for kv in args.kind:
        k, _, v = kv.partition("=")
        if not k.strip() or v not in ("line", "mixed", "photo"):
            print("figrelease: --kind expects FIG=line|mixed|photo", file=sys.stderr)
            return 2
        kinds[k.strip().lower()] = v
    try:
        _check_outputs(args)
        report = audit(
            args.paths,
            tex=args.tex,
            preset=args.preset,
            column=args.column,
            width=args.width,
            kinds=kinds,
            strict=args.strict,
        )
        if args.svg:
            with open(args.svg, "w", encoding="utf-8") as fh:
                fh.write(dashboard_svg(report))
        if args.manifest:
            with open(args.manifest, "w", encoding="utf-8") as fh:
                fh.write(manifest(report, args.paths))
        if args.checklist:
            Path(args.checklist).write_text(checklist(report), encoding="utf-8")
    except (OSError, ValueError) as exc:
        print("figrelease: %s" % exc, file=sys.stderr)
        return 2
    print(to_json(report) if args.json else table(report))
    return 0 if report["summary"]["pass"] else 1
