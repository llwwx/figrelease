"""CLI exit codes, report renderers (JSON/SVG/Manifest), and parser edge cases."""

from __future__ import annotations

import base64
import json
import xml.etree.ElementTree as ET
import zlib
from pathlib import Path

import pytest

from figrelease.audit import audit
from figrelease.cli import main
from figrelease.report import canonical_name, checklist, dashboard_svg, manifest
from figrelease.sources import parse_source
from figrelease.vector import parse_vector

ROOT = Path(__file__).resolve().parents[1]


def test_cli_exit_codes_and_outputs(tmp_path, capsys):
    # Healthy passes --strict -> 0
    svg_out = tmp_path / "dash.svg"
    man_out = tmp_path / "manifest.md"
    rc = main(
        [
            "audit",
            str(ROOT / "examples/healthy/figures"),
            "--tex",
            str(ROOT / "examples/healthy/manuscript.tex"),
            "--strict",
            "--json",
            "--svg",
            str(svg_out),
            "--manifest",
            str(man_out),
        ]
    )
    assert rc == 0
    rep = json.loads(capsys.readouterr().out)
    assert rep["summary"]["pass"] is True
    # Valid XML SVG dashboard
    svg_txt = svg_out.read_text(encoding="utf-8")
    root = ET.fromstring(svg_txt)
    assert root.tag.endswith("svg")
    assert "#2a8c82" in svg_txt  # PASS token
    # Valid manifest with SHA-256 hashes
    man_txt = man_out.read_text(encoding="utf-8")
    assert "| Fig1.png |" not in man_txt  # backtick-formatted
    assert "`Fig1.png`" in man_txt
    assert "`Fig1_source.py`" in man_txt

    # Broken fails -> 1
    rc = main(["audit", str(ROOT / "examples/broken/figures"), "--tex", str(ROOT / "examples/broken/manuscript.tex")])
    assert rc == 1
    out = capsys.readouterr().out
    assert "10 FAIL, 6 WARN -> FAIL" in out

    # Presets subcommand -> 0
    assert main(["presets"]) == 0
    assert "IEEE Transactions" in capsys.readouterr().out

    # Inspect subcommand -> 0
    assert main(["inspect", str(ROOT / "examples/healthy/figures/Fig4.drawio")]) == 0
    insp = json.loads(capsys.readouterr().out)
    assert insp["format"] == "drawio" and "Spectral Encoder" in insp["texts"]

    # Usage / bad args -> 2
    assert main([]) == 2
    assert main(["audit", str(ROOT / "examples/healthy/figures"), "--preset", "unknown"]) == 2
    assert main(["audit", str(ROOT / "examples/healthy/figures"), "--width", "invalid"]) == 2
    assert main(["audit", str(ROOT / "examples/healthy/figures"), "--kind", "fig1=bogus"]) == 2
    assert main(["--version"]) == 0


def test_canonical_naming():
    assert canonical_name("plot_fig01.py", ["source"]) == "Fig1_source.py"
    assert canonical_name("figure-2a.tiff", ["raster"]) == "Fig2a.tif"
    assert canonical_name("FIG_03.jpeg", ["raster"]) == "Fig3.jpg"
    assert canonical_name("fig4.drawio", ["source"]) == "Fig4_source.drawio"


def test_corrupt_files_reported_as_unreadable(tmp_path):
    figs = tmp_path / "figures"
    figs.mkdir()
    for name in ("Fig1.png", "Fig1.tif", "Fig1.jpg", "Fig1.eps", "Fig1.pdf", "Fig1.svg"):
        (figs / name).write_bytes(b"not valid content at all")
    rep = audit([str(figs)])
    codes = [f["code"] for f in rep["findings"]]
    assert codes.count("unreadable") == 6


def test_compressed_drawio_and_notebook_sources(tmp_path):
    # Compressed draw.io diagram (deflate raw + base64)
    inner = '<mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/><mxCell id="2" value="Spectral&lt;br/&gt;Head" vertex="1" parent="1"/></root></mxGraphModel>'
    co = zlib.compressobj(wbits=-15)
    blob = base64.b64encode(co.compress(inner.encode("utf-8")) + co.flush()).decode("ascii")
    dio = tmp_path / "Fig1.drawio"
    dio.write_text(
        f'<mxfile modified="2026-11-02T08:00:00Z"><diagram id="d1">{blob}</diagram></mxfile>', encoding="utf-8"
    )
    si = parse_source(str(dio))
    assert si.labels_exact is True
    assert si.texts == ["Spectral Head"]
    assert si.time == "2026-11-02T08:00:00Z"

    # Jupyter notebook source
    nb = tmp_path / "Fig2.ipynb"
    nb.write_text(
        json.dumps({"cells": [{"cell_type": "code", "source": ["%matplotlib inline\n", 'xlabel = "Reflectance"\n']}]}),
        encoding="utf-8",
    )
    ni = parse_source(str(nb))
    assert "Reflectance" in ni.texts


def test_eps_ligature_merge_and_svg_defs_transform(tmp_path):
    eps = tmp_path / "Fig1.eps"
    eps.write_text(
        "%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 100 50\n"
        "/DejaVuSans-0 10.0 selectfont\n"
        "gsave 10 20 translate 0 rotate 0 0 moveto /R glyphshow 6 0 moveto /e glyphshow grestore\n"
        "/DejaVuSans-1 10.0 selectfont\n"
        "gsave 10 20 translate 0 rotate 12 0 moveto /fi glyphshow grestore\n"
        "/DejaVuSans-0 10.0 selectfont\n"
        "gsave 10 20 translate 0 rotate 18 0 moveto /n glyphshow 24 0 moveto /e glyphshow 30 0 moveto /r glyphshow grestore\n"
        "showpage\n",
        encoding="latin-1",
    )
    vi = parse_vector(str(eps))
    assert vi.texts == ["Refiner"]

    svg = tmp_path / "Fig2.svg"
    svg.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 100 100">'
        '<defs><path id="g1" d="M 0 0 L 640 0 L 640 640 L 0 640 z" transform="scale(0.015625)"/>'
        '<clipPath id="c1"><rect x="10" y="10" width="40" height="40"/></clipPath></defs>'
        '<g clip-path="url(#c1)"><rect x="0" y="0" width="100" height="100" fill="#36507a"/></g>'
        '<use xlink:href="#g1" x="60" y="60" fill="#1d2433"/></svg>',
        encoding="utf-8",
    )
    si = parse_vector(str(svg))
    g = si.canvas.grid()
    # Clipped rect must NOT paint (0, 0) outside clipPath [10..50, 10..50]
    assert g[0][0] == "0"
    # Clipped rect MUST paint inside [10..50, 10..50] (e.g. cell 14,14 -> ~30,30)
    assert g[14][14] == "1"
    # Scaled <use> glyph at (60..70, 60..70) MUST land inside [28..34] not fly off page
    assert any(g[y][x] == "1" for y in range(28, 35) for x in range(28, 35))


def test_dashboard_svg_and_manifest_helpers():
    rep = audit([str(ROOT / "examples/broken/figures")], tex=str(ROOT / "examples/broken/manuscript.tex"))
    svg = dashboard_svg(rep)
    assert ET.fromstring(svg).tag.endswith("svg")
    assert "#b8323a" in svg  # FAIL token
    md = manifest(rep, [str(ROOT / "examples/broken/figures")])
    assert "Result: FAIL." in md


def test_missing_paths_and_empty_inputs_do_not_pass(tmp_path, capsys):
    missing = tmp_path / "missing"
    with pytest.raises(FileNotFoundError):
        audit([str(tmp_path), str(missing)])
    assert main(["audit", str(tmp_path), str(missing)]) == 2
    assert "does not exist" in capsys.readouterr().err
    assert main(["inspect", str(missing / "Fig1.png")]) == 2
    assert "figrelease:" in capsys.readouterr().err
    assert main(["audit", str(tmp_path), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["summary"]["pass"] is False
    assert "no-figures" in {f["code"] for f in report["findings"]}


@pytest.mark.parametrize("width", ["0mm", "-1in", ("9" * 400) + "in"])
def test_invalid_print_width_is_usage_error(tmp_path, capsys, width):
    with pytest.raises(ValueError, match="finite positive"):
        audit([str(tmp_path)], width=width)
    assert main(["audit", str(tmp_path), "--width=" + width]) == 2
    assert "finite positive" in capsys.readouterr().err


@pytest.mark.parametrize("strict", [False, True])
def test_checklist_covers_every_finding_and_preserves_json(tmp_path, capsys, strict):
    base = ROOT / "examples/broken"
    args = ["audit", str(base / "figures"), "--tex", str(base / "manuscript.tex"), "--json"]
    if strict:
        args.append("--strict")
    assert main(args) == 1
    report = json.loads(capsys.readouterr().out)
    path = tmp_path / "review.md"
    assert main([*args, "--checklist", str(path)]) == 1
    assert json.loads(capsys.readouterr().out) == report
    text = path.read_text(encoding="utf-8")
    assert text == checklist(report)
    assert text.count("- [ ]") == len(report["findings"])
    assert "tex-missing-file" in text and "unmapped-file" in text and "125.7 dpi" in text
    blocking, advisory = text.split("## Advisory")
    assert ("**WARN**" in blocking) == strict
    assert ("**WARN**" in advisory) != strict
    assert "**FAIL**" not in advisory


def test_checklist_protects_sources_and_other_reports(tmp_path, capsys):
    source = tmp_path / "Fig1.svg"
    source.write_text("<svg/>", encoding="utf-8")
    args = ["audit", str(source), "--checklist"]
    assert main([*args, str(source)]) == 2
    assert source.read_text(encoding="utf-8") == "<svg/>"
    report = tmp_path / "report.md"
    assert main([*args, str(report), "--manifest", str(report)]) == 2
    assert not report.exists()


def test_checklist_handles_empty_and_untrusted_paths():
    report = {"strict": False, "summary": {"pass": True}, "findings": []}
    assert "Result · PASS" in checklist(report) and "- [ ]" not in checklist(report)
    odd = "a\n- [ ] injected <img> " + chr(96) * 2
    report["findings"].append({"unit": "-", "level": "WARN", "files": [odd], "code": "unsafe", "message": odd})
    lines = checklist(report).splitlines()
    assert sum(line.startswith("- [ ]") for line in lines) == 1
    assert chr(96) * 3 in lines[-1]
