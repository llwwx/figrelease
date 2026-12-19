# AGENTS.md — figrelease

## Repository Layout
- `src/figrelease/` — zero-dependency streaming v2 core (`raster.py`, `vector.py`, `geometry.py`, `sources.py`, `tex.py`, `bundle.py`, `units.py`, `audit.py`, `report.py`, `cli.py`, `presets.json`).
- `benchmarks/reference/figrelease_ref/` — frozen v1 reference oracle (do not modify).
- `benchmarks/` — 960-bundle corpus generator (`generate.py`), ablation runner (`run_ablation.py`), speed/memory benchmark (`run_perf.py`), and JSON/Markdown results (`results/`).
- `space/` — standalone static browser demo (`index.html`, `style.css`, `figrelease.js`, `demo_data.js`).
- `tests/` — unit, Hypothesis, v1↔v2 equivalence, AST zero-dep, CLI, and Node 24 JS parity tests.

## Core Invariants
- **Zero runtime dependencies**: every `.py` module under `src/figrelease/` must import only Python standard library or relative package modules (enforced by `tests/test_equivalence.py::test_zero_runtime_dependencies_ast`).
- **Frozen oracle**: never edit `benchmarks/reference/figrelease_ref/`. Any algorithmic optimization in `src/figrelease/` must preserve parity with `figrelease_ref` (or explicitly justify and re-run the 960-bundle ablation).
- **Shared visual tokens**: keep `src/figrelease/report.py`, `scripts/make_figures.py`, `space/figrelease.js`, and `space/style.css` aligned with `docs/style.md`.
- **Browser/Node parity**: keep `space/figrelease.js` zero-dependency ESM compatible with modern browsers and Node 24; verify with `pytest tests/test_js_parity.py`.

## Common Commands
- Run full test suite: `pytest -v`
- Lint: `ruff check src tests benchmarks scripts`
- Regenerate examples: `python scripts/make_examples.py`
- Run 960-bundle ablation: `python benchmarks/run_ablation.py --engine core`
- Run v1 vs v2 benchmark: `python benchmarks/run_perf.py`
- Regenerate figures & web demo data: `python scripts/make_figures.py && python scripts/build_space_demo.py`
