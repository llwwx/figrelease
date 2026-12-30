"""Node 24 Python <-> JS equivalence tests for space/figrelease.js."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from figrelease.audit import audit
from figrelease.bundle import figure_id, safe_name, unit_key
from figrelease.geometry import text_tokens
from figrelease.report import canonical_name, checklist
from figrelease.tex import parse_tex_text
from figrelease.units import parse_length

ROOT = Path(__file__).resolve().parents[1]
JS_MOD = (ROOT / "space" / "figrelease.js").resolve().as_uri()


def _node(script: str) -> dict:
    if not shutil.which("node"):
        pytest.skip("node not installed")
    res = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        capture_output=True,
        text=True,
        check=True,
        cwd=str(ROOT),
    )
    return json.loads(res.stdout)


def test_js_helpers_match_python():
    cases_len = [
        ("3.5in", None, None, None),
        ("88mm", None, None, None),
        ("7.16cm", None, None, None),
        ("252pt", None, None, None),
        ("0.48\\textwidth", 7.16, 3.5, 3.5),
        ("\\columnwidth", 7.16, 3.5, 7.16),
        ("0.9\\linewidth", 7.16, 3.5, 3.0),
    ]
    cases_fid = ["Fig1.png", "fig_02a.eps", "FIGURE-10b.pdf", "plot_fig03.py", "Fig4.drawio", "draft plot.png"]
    cases_canon = [
        ("plot_fig01.py", ["source"]),
        ("figure-2a.tiff", ["raster"]),
        ("Fig4.drawio", ["source"]),
        ("FIG_3.jpeg", ["raster"]),
    ]
    script = f"""
import * as F from {json.dumps(JS_MOD)};
const lens = {json.dumps(cases_len)}.map(([t, tw, cw, lw]) => F.parseLength(t, tw, cw, lw));
const fids = {json.dumps(cases_fid)}.map((fn) => ({{ fid: F.figureId(fn), safe: F.safeName(fn) }}));
const canons = {json.dumps(cases_canon)}.map(([r, s]) => F.canonicalName(r, s));
const toks = [...F.textTokens(["Re\\ufb01ner", "Re\\ufb02ectance", "(a) Scene"])].sort();
console.log(JSON.stringify({{ lens, fids, canons, toks }}));
"""
    got = _node(script)
    for (t, tw, cw, lw), jv in zip(cases_len, got["lens"]):
        assert jv == pytest.approx(parse_length(t, tw, cw, lw), rel=1e-9)
    for fn, item in zip(cases_fid, got["fids"]):
        pf = figure_id(fn)
        assert (list(pf) if pf else None) == item["fid"]
        assert safe_name(fn) is item["safe"]
        if pf:
            assert unit_key(pf) == item["fid"][0] + (item["fid"][1] or "")
    for (r, s), jv in zip(cases_canon, got["canons"]):
        assert jv == canonical_name(r, s)
    assert got["toks"] == sorted(text_tokens(["Re\ufb01ner", "Re\ufb02ectance", "(a) Scene"]))


@pytest.mark.parametrize("name", ["healthy", "broken"])
def test_js_tex_parser_matches_python(name):
    tex_path = ROOT / "examples" / name / "manuscript.tex"
    raw = tex_path.read_text(encoding="utf-8")
    py = parse_tex_text(raw)
    script = f"""
import fs from "node:fs";
import * as F from {json.dumps(JS_MOD)};
const raw = fs.readFileSync({json.dumps(str(tex_path))}, "utf8");
console.log(JSON.stringify(F.parseTexText(raw)));
"""
    js = _node(script)
    assert js["preset"] == py.preset
    assert js["docclass"] == py.docclass
    assert js["graphicspath"] == py.graphicspath
    assert js["labels"] == py.labels
    assert len(js["includes"]) == len(py.includes)
    for jinc, pinc in zip(js["includes"], py.includes):
        assert jinc["path"] == pinc.path
        assert jinc["env"] == pinc.env
        assert jinc["line"] == pinc.line
        assert jinc["keepaspect"] == pinc.keepaspect
        assert jinc["width_in"] == pytest.approx(pinc.width_in, rel=1e-9)
        if pinc.height_in is not None:
            assert jinc["height_in"] == pytest.approx(pinc.height_in, rel=1e-9)


@pytest.mark.parametrize("name,strict", [("healthy", True), ("broken", False)])
def test_js_bundle_audit_matches_python_examples(name, strict):
    figs = ROOT / "examples" / name / "figures"
    tex = ROOT / "examples" / name / "manuscript.tex"
    py = audit([str(figs)], tex=str(tex), strict=strict)
    script = f"""
import fs from "node:fs";
import path from "node:path";
import * as F from {json.dumps(JS_MOD)};
const figsDir = {json.dumps(str(figs))};
const texPath = {json.dumps(str(tex))};
const files = fs.readdirSync(figsDir).map((fn) => ({{
  rel: fn,
  bytes: new Uint8Array(fs.readFileSync(path.join(figsDir, fn))),
}}));
const rep = await F.auditFiles(files, {{
  texRel: "manuscript.tex",
  texText: fs.readFileSync(texPath, "utf8"),
  strict: {json.dumps(strict)},
}});
const svg = F.dashboardSvg(rep);
console.log(JSON.stringify({{ rep, hasSvg: svg.startsWith("<svg") && svg.includes("</svg>") }}));
"""
    got = _node(script)
    js = got["rep"]
    assert got["hasSvg"] is True
    assert js["preset"] == py["preset"]
    assert js["summary"]["pass"] == py["summary"]["pass"]
    assert [u["unit"] for u in js["units"]] == [u["unit"] for u in py["units"]]
    for ju, pu in zip(js["units"], py["units"]):
        assert ju["width_in"] == pytest.approx(pu["width_in"], abs=1e-3)
        assert ju["files"] == pu["files"]
        assert ju["dpi"] == pu["dpi"]
        assert ju["status"] == pu["status"]
    # Compare all finding codes (excluding drift-layout which is Python 48x48 full-canvas only)
    py_codes = sorted({(f["unit"], f["code"], f["level"]) for f in py["findings"] if f["code"] != "drift-layout"})
    js_codes = sorted({(f["unit"], f["code"], f["level"]) for f in js["findings"] if f["code"] != "drift-layout"})
    assert js_codes == py_codes


def test_empty_browser_bundle_matches_python(tmp_path):
    py = audit([str(tmp_path)])
    js = _node(f"""
import * as F from {json.dumps(JS_MOD)};
const report = await F.auditFiles([]);
console.log(JSON.stringify(report));
""")
    assert js["summary"] == py["summary"]
    assert [f["code"] for f in js["findings"]] == [f["code"] for f in py["findings"]] == ["no-figures"]


def test_checklist_is_identical_for_a_shared_report():
    report = audit([str(ROOT / "examples/broken/figures")], tex=str(ROOT / "examples/broken/manuscript.tex"))
    report["findings"][0]["files"] = ["space name.png", "line\nbreak " + chr(96) * 2 + "end"]
    script = (
        f"import {{checklist}} from {json.dumps(JS_MOD)};\n"
        f"const report={json.dumps(report)};\n"
        "console.log(JSON.stringify([false, true].map(strict => checklist({...report, strict}))));"
    )
    assert _node(script) == [checklist({**report, "strict": strict}) for strict in (False, True)]
