"""Equivalence tests (v2 core vs frozen v1 reference oracle) and zero-dependency AST audit."""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
REF_DIR = ROOT / "benchmarks" / "reference"
if str(REF_DIR) not in sys.path:
    sys.path.insert(0, str(REF_DIR))

import figrelease_ref.audit as ref_audit  # noqa: E402

import figrelease.audit as new_audit  # noqa: E402


def test_zero_runtime_dependencies_ast():
    """Every module in src/figrelease/ must import only Python stdlib or relative modules."""
    stdlib = sys.stdlib_module_names
    pkg_dir = ROOT / "src" / "figrelease"
    py_files = sorted(pkg_dir.glob("*.py"))
    assert len(py_files) >= 10
    third_party = []
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    if top not in stdlib and top != "figrelease":
                        third_party.append((path.name, top))
            elif isinstance(node, ast.ImportFrom):
                if node.level == 0 and node.module:
                    top = node.module.split(".")[0]
                    if top not in stdlib and top != "figrelease":
                        third_party.append((path.name, top))
    assert third_party == [], f"Unexpected third-party imports in stdlib-only core: {third_party}"


@pytest.mark.parametrize("name,strict", [("healthy", True), ("broken", False)])
def test_v2_matches_reference_on_examples(name, strict):
    figs = [str(ROOT / "examples" / name / "figures")]
    tex = str(ROOT / "examples" / name / "manuscript.tex")
    assert new_audit.audit(figs, tex=tex, strict=strict) == ref_audit.audit(figs, tex=tex, strict=strict)


def test_v2_matches_reference_on_benchmark_families():
    """When benchmark corpus is present, verify exact report parity across all 4 families."""
    seed0 = ROOT / "benchmarks" / "_data" / "seed0"
    if not seed0.is_dir():
        pytest.skip("benchmark corpus not generated")
    checked = 0
    for fam in ("mpl", "drawio", "ai", "rs"):
        for var in ("clean-a", "clean-b", "drift-0", "drift-1", "pseudo", "lowdpi", "slot", "tex"):
            d = seed0 / f"{fam}_00_{var}"
            if not d.is_dir():
                continue
            figs = [str(d / "figures")]
            tex = str(d / "manuscript.tex")
            assert new_audit.audit(figs, tex=tex) == ref_audit.audit(figs, tex=tex), f"Mismatch on {d.name}"
            checked += 1
    assert checked >= 28
