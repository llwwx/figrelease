"""End-to-end verification of the bundled healthy and broken examples."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from figrelease.audit import audit

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = json.loads((ROOT / "examples" / "expected.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_example_bundles_match_expected(name):
    exp = EXPECTED[name]
    rep = audit(
        [str(ROOT / "examples" / name / "figures")],
        tex=str(ROOT / "examples" / name / "manuscript.tex"),
        strict=exp["strict"],
    )
    assert rep["summary"]["pass"] is exp["pass"]
    assert rep["summary"]["FAIL"] == exp["FAIL"]
    assert rep["summary"]["WARN"] == exp["WARN"]
    assert [u["unit"] for u in rep["units"]] == exp["units"]
    assert sorted({f["code"] for f in rep["findings"]}) == exp["codes"]


def test_healthy_effective_dpi_and_slots():
    rep = audit(
        [str(ROOT / "examples/healthy/figures")],
        tex=str(ROOT / "examples/healthy/manuscript.tex"),
        strict=True,
    )
    by_u = {u["unit"]: u for u in rep["units"]}
    assert by_u["fig1"]["width_in"] == pytest.approx(3.5, abs=1e-3)
    assert by_u["fig2"]["width_in"] == pytest.approx(7.16, abs=1e-3)
    for u in by_u.values():
        assert u["status"] == "PASS"
        assert u["files"]["source"] and u["files"]["vector"] and u["files"]["raster"]
        assert all(d["eff"] >= d["threshold"] for d in u["dpi"])


def test_broken_effective_dpi_defeats_forged_header():
    rep = audit(
        [str(ROOT / "examples/broken/figures")],
        tex=str(ROOT / "examples/broken/manuscript.tex"),
    )
    fig2_dpi = [f for f in rep["findings"] if f["unit"] == "fig2" and f["code"] == "low-dpi"]
    assert len(fig2_dpi) == 1
    assert fig2_dpi[0]["data"]["eff"] == pytest.approx(125.7, abs=0.2)
    assert "800.0 dpi" in fig2_dpi[0]["message"]
