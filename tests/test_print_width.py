"""Prevent a report request from replacing the assets being audited."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from figrelease.cli import main

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("target", ["figure", "manuscript", "other-report"])
def test_preflight_preserves_source_and_does_not_partially_write(tmp_path, target, capsys):
    figures = tmp_path / "figures"
    figures.mkdir()
    fig = figures / "Fig2.png"
    fig.write_bytes((ROOT / "examples/broken/figures/Fig2.png").read_bytes())
    tex = tmp_path / "paper.tex"
    tex.write_text(r"\includegraphics{Fig2.png}", encoding="utf-8")
    before = (fig.read_bytes(), tex.read_bytes())
    svg = tmp_path / "out.svg"
    manifest = {"figure": fig, "manuscript": tex, "other-report": svg}[target]
    assert main(["audit", str(figures), "--tex", str(tex), "--svg", str(svg), "--manifest", str(manifest)]) == 2
    assert "conflict" in capsys.readouterr().err
    assert not svg.exists()
    assert (fig.read_bytes(), tex.read_bytes()) == before


def test_installed_report_exposes_width_and_class_gate(capsys):
    root = ROOT / "examples/broken"
    assert main(["audit", str(root / "figures"), "--tex", str(root / "manuscript.tex"), "--json", "--strict"]) == 1
    report = json.loads(capsys.readouterr().out)
    row = next(f for f in report["findings"] if f["unit"] == "fig2" and f["code"] == "low-dpi")
    assert row["data"] == {"eff": 125.7, "threshold": 600, "width_in": 7.16}
    assert row["level"] == "FAIL"
