<div align="center">

<img src="assets/banner.svg" width="100%" alt="figrelease · Measure the pixels on the page.">

**English** · [简体中文](README.zh-CN.md) · [CI](https://github.com/llwwx/figrelease/actions/workflows/ci.yml) · [License](LICENSE)

**Audit LaTeX figures at their printed size. Catch missing exports, stale files and images whose DPI metadata overstates their resolution.**

</div>

**One minute · Turn a submission audit into a review list.** From a checkout with Python 3.10+, check the bundled figures at their LaTeX print widths. The 900 px export of Fig2 claims 800 DPI. Across 7.16 inches it delivers only 125.7 DPI.

```bash
python -m pip install .
figrelease audit examples/broken/figures --tex examples/broken/manuscript.tex --checklist review.md
```

```text
6 figure(s), 17 file(s): 10 FAIL, 6 WARN -> FAIL
```

This example returns `1`. Open `review.md` for a checkbox per finding, including unnumbered files and missing TeX references. `--strict` moves warnings into the blocking group. The list reflects the audit, leaves your artwork untouched and cannot certify journal acceptance.

For the [browser demo](space/index.html), run `python -m http.server 8000 --bind 127.0.0.1 --directory space` and open `http://127.0.0.1:8000/`. The live example reports **10 FAIL, 5 WARN**. Python also checks full-canvas layout drift for Fig1. Select **Download checklist** to save the 15 browser findings.

**Earlier interface** · [Download demo · 34.2 s · 1080p · 4.3 MB](https://github.com/llwwx/figrelease/releases/download/demo-20261230/figrelease-demo.mp4) · [Bilingual captions](https://github.com/llwwx/figrelease/releases/download/demo-20261230/figrelease-demo.vtt) · [Actual export `figure-review.md`](https://github.com/llwwx/figrelease/releases/download/demo-20261230/figure-review.md) · [Release](https://github.com/llwwx/figrelease/releases/tag/demo-20261230)

<a href="https://github.com/llwwx/figrelease/releases/tag/demo-20261230"><img src="assets/preview.webp" alt="Does the figure deliver 800 DPI in print?" width="880"></a>

Open [assets/watch.html](assets/watch.html) in your local copy to play by chapter or watch a downloaded MP4 offline.

<div align="center">

[Why figrelease?](#why-figrelease) · [Quick start](#quick-start) · [Reading the result](#reading-the-result) · [Input, output and exit codes](#input-output-and-exit-codes) · [Release checks](#release-checks)

</div>

## Why figrelease?


During camera-ready revision, scientific figures quietly break in ways that LaTeX compilation and standard DPI checkers never catch:

- **Cross-format version drift**: you update `Fig1.py` or `Fig4.drawio` and re-export the PNG, forgetting the EPS/PDF—the manuscript PDF and the journal's production archive silently ship **two different versions of the same figure**.
- **Forged or meaningless DPI headers**: Photoshop or Pillow writes `800 dpi` in the PNG `pHYs` chunk, while the actual `900 px` bitmap stretched across a `7.16 in` `\textwidth` double-column float prints at **`125.7 dpi`**.
- **Pseudo-vector wrappers**: a low-resolution raster bitmap wrapped inside `.eps` or `.pdf` passes naive extension checks while printing blurry.
- **Unreliable filesystem timestamps**: `git checkout`, archive extraction, Overleaf sync, and PNG optimizers (`optipng`) rewrite filesystem `mtime`, making `mtime`-based staleness checks fail on clean bundles (**50% clean-bundle false alarms** on our benchmark) while missing checked-out drift.
- **Manuscript & packaging drift**: broken `\includegraphics` paths, forced non-proportional `width=`+`height=` distortion, missing editable sources, duplicate figure-ID collisions (`Fig5.png` vs `fig_05.png`), orphan figures, and unsafe filenames.

`figrelease` audits the entire submission folder + `.tex` manuscript in **pure Python stdlib** (zero runtime dependencies—no Pillow, Ghostscript, Poppler, or NumPy required).

---

<p align="center">
  <img src="assets/concept.svg" width="960" alt="The same printed width exposes a low-resolution export">
</p>

## Quick start

Requires Python 3.10+ and Git. No image-processing dependencies are needed at runtime.

```bash
# Install from source
git clone https://github.com/llwwx/figrelease.git
cd figrelease
python -m pip install .

# Audit a figure folder with manuscript closure (auto-detects single .tex or pass --tex)
figrelease audit examples/healthy/figures --tex examples/healthy/manuscript.tex --strict
```

Actual healthy-example summary:

```text
4 figure(s), 13 file(s): 0 FAIL, 0 WARN -> PASS
```

The intentionally broken example exits **1**, generating an SVG dashboard and a SHA-256 manifest:

```bash
# Audit a broken bundle and emit the SVG dashboard + SHA-256 submission manifest
figrelease audit examples/broken/figures --tex examples/broken/manuscript.tex \
  --svg dashboard.svg --manifest MANIFEST.md

# Machine-readable JSON (for CI gates)
figrelease audit figures/ --tex manuscript.tex --json

# List built-in journal column presets (IEEE, Elsevier, Springer Nature, Nature, ACM, APS)
figrelease presets

# Inspect everything figrelease extracts from a single file
figrelease inspect examples/broken/figures/Fig4.drawio
```

Exit codes: `0` = PASS, `1` = FAIL (or WARN under `--strict`), `2` = CLI/input error. Empty or unmapped bundles fail explicitly; a nonexistent path is never a passing audit.

### CLI output excerpt (`examples/broken`)

```text
figrelease 1.0.0  preset=ieee  column=3.50in  text=7.16in  tex=manuscript.tex
Figure  Src  Vec  Ras  Width   Eff.DPI  Drift                 Status
------  ---  ---  ---  ------  -------  --------------------  ------
fig1    +    +    +    3.50in  788.6    aspect,colour,layout  FAIL
fig2    +    +    +    7.16in  125.7    -                     FAIL
fig3    +    +    +    3.50in  68.6     -                     FAIL
fig4    +    +    +    3.50in  600.0    text,time             FAIL
fig5    -    +    +    3.50in  600.0    -                     FAIL
fig7    -    +    +    3.50in  600.0    -                     WARN

6 figure(s), 17 file(s): 10 FAIL, 6 WARN -> FAIL
```

Healthy bundle (`examples/healthy`, passes `--strict` with `0 FAIL, 0 WARN`):

<img src="docs/figures/dashboard_healthy.svg" alt="figrelease SVG acceptance dashboard on examples/healthy" width="100%"/>

---

<p align="center">
  <img src="assets/demo.svg" width="960" alt="examples/broken · manuscript.tex">
</p>

Run the illustrated command in `examples/broken/`. See the [complete dashboard](docs/figures/dashboard_broken.svg) for the remaining findings.

## Reading the result

Divide exported pixels by the physical width requested in the manuscript. Raising only the DPI metadata leaves this result unchanged. Re-export the figure at the required dimensions and rerun the audit.

```python
from figrelease.audit import audit

report = audit(["examples/broken/figures"], tex="examples/broken/manuscript.tex")
bad = [f for f in report["findings"] if f["code"] == "low-dpi"]
fig2 = next(f for f in bad if f["unit"] == "fig2")
assert fig2["data"]["eff"] == 125.7
```

After installing the package, this command can gate a CI job.

```bash
figrelease audit examples/healthy/figures --tex examples/healthy/manuscript.tex --strict
```

## Input, output and exit codes

| Item | Contract |
| --- | --- |
| `audit PATH...` | Files or directories. Use `--tex` to specify the manuscript explicitly. |
| `--width` / `--kind` | Positive physical length. Override a class with `fig2=line`, `mixed` or `photo`. |
| `--svg` / `--manifest` / `--checklist` | Pick separate paths for the dashboard, submission manifest and Markdown review list. Existing reports are replaced. Inputs are protected. |

`0` accepted · `1` FAIL or WARN under `--strict` · `2` invalid request or file error.

Selected `data` fields from the `fig2` finding

```json
{"eff":125.7,"threshold":600,"width_in":7.16}
```

## Architecture

`figrelease` audits every bundle across three orthogonal modules (`M1`–`M3`), all built on pure-Python parsers for **PNG, TIFF (raw/LZW/Deflate/PackBits), JPEG, EPS/PS, PDF/AI, SVG/SVGZ, draw.io (plain & compressed), Python/Jupyter/MATLAB/R scripts, and LaTeX**:

| Module | Checks | Key mechanisms |
|---|---|---|
| **M1: Closure & Packaging** | `id-collision`, `missing-source/vector/raster`, `tex-missing-file`, `tex-distortion`, `tex-duplicate`, `orphan-figure`, `bad-filename` | Figure-number normalization (`Fig1`, `fig_01`, `plot_fig01.py`, `figure-1a`); LaTeX `\documentclass` preset detection, `\graphicspath`, nested `figure*`/`subfigure`/`minipage` width resolution. |
| **M2: Resolution & Vector Integrity** | `low-dpi`, `pseudo-vector`, `lossy-raster`, `font-not-embedded` | Effective print DPI = `pixel_width / tex_print_width_in` (ignoring forged `pHYs`/TIFF headers); automatic `line` (600 dpi) / `mixed` (500 dpi) / `photo` (300 dpi) classification; structural bitmap-wrapper detection inside EPS/PDF/SVG. |
| **M3: Cross-format Version Drift** | `drift-aspect`, `drift-layout`, `drift-text`, `drift-colour`, `drift-time` | **5 complementary signals**: (1) page aspect ratio, (2) 48×48 dual-layer occupancy (all-ink + dark-ink structure with PDF/EPS/SVG clipping support), (3) ligature-normalized text tokens (PDF `/ToUnicode` + `/Differences`, EPS baseline-merged `glyphshow`, SVG comments/text, `.drawio`/script strings), (4) global hue + 8×8 spatial hue layout + 4×4 block-averaged embedded-image RGB MAE, (5) embedded metadata timestamps only (immune to `git checkout` and file sync). |

---

## Benchmark & Ablation Study (960 Bundles, 3 Seeds)

The archived benchmark used a 960-bundle defect-injection corpus spanning 4 authoring families (`mpl`, `drawio`, `ai`, `rs`), 18 mutation types (panel swaps, colormaps, box additions/moves, legend/spacing/font-size/crop/recolor/label edits), and 3 realistic export timelines (`session`, `git checkout`, and `touched` sync/optimizer). Thresholds were calibrated strictly on `seed0`; `seed1` and `seed2` are held out.

<img src="docs/figures/Fig1_ablation.png" alt="960-bundle ablation study and mutation-by-signal attribution heatmap" width="100%"/>

| Configuration | Drift R | Drift FPR | Drift F1 | Pseudo R | Low-DPI R | Low-DPI FPR | Slot FPR | Clean Pass |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| **Full model** | **0.898 ± 0.006** | **0.000 ± 0.000** | **0.946 ± 0.004** | **1.000** | **1.000** | **0.000** | **0.000** | **1.000 ± 0.000** |
| *Held-out seeds (`seed1, seed2`)* | *0.902 ± 0.004* | *0.000 ± 0.000* | *0.949 ± 0.002* | *1.000* | *1.000* | *0.000* | *0.000* | *1.000 ± 0.000* |
| M1 → exact stem, no TeX width | 0.849 ± 0.004 | 0.000 ± 0.000 | 0.918 ± 0.002 | 1.000 | 0.969 | 0.941 | 0.396 | 0.000 ± 0.000 |
| M2 → header DPI, suffix vector | 0.898 ± 0.006 | 0.000 ± 0.000 | 0.946 ± 0.004 | 0.000 | 0.479 | 0.459 | 0.000 | 0.521 ± 0.039 |
| M3 → `mtime` only | 0.695 ± 0.028 | 0.167 ± 0.000 | 0.715 ± 0.018 | 1.000 | 1.000 | 0.000 | 0.000 | 0.500 ± 0.000 |
| M3 → file existence only | 0.000 ± 0.000 | 0.000 ± 0.000 | 0.000 ± 0.000 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 layout → all-ink only | 0.854 ± 0.004 | 0.000 ± 0.000 | 0.921 ± 0.002 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 colour → global hue only | 0.836 ± 0.006 | 0.000 ± 0.000 | 0.911 ± 0.004 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 without layout | 0.714 ± 0.021 | 0.000 ± 0.000 | 0.833 ± 0.014 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 without colour | 0.695 ± 0.006 | 0.000 ± 0.000 | 0.820 ± 0.004 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 without text | 0.839 ± 0.010 | 0.000 ± 0.000 | 0.912 ± 0.006 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |
| M3 without time | 0.891 ± 0.006 | 0.000 ± 0.000 | 0.942 ± 0.004 | 1.000 | 1.000 | 0.000 | 0.000 | 1.000 ± 0.000 |

See [`benchmarks/results/ablation.md`](benchmarks/results/ablation.md) for the complete 17-row table and held-out breakdown.

### Honest Scope & Boundaries

The 39 missed drift bundles (out of 384 drift bundles across 960 total) fall cleanly into two well-defined boundaries:
1. **Equal-width single-word label swap on raster-only stale export** (30 cases): when only the PNG/TIFF is stale and a single label changes to a same-width word (e.g. `Urban` → `Water`) while source and vector already match, detecting the text change inside the raster requires OCR (deliberately outside a zero-dependency tool) or an embedded raster timestamp.
2. **Subtle font-size bump (`+2 pt`) within 1-cell dilation tolerance** (8 cases) and **adjacent-hue recolor within ±30°** (1 case).

---

## Streaming v2 Performance vs. Frozen Reference v1

The refactored v2 engine replaces naive full-image decoding with **incremental `zlib.decompressobj()` scanline streaming**, **exact sparse zero-run PNG unfiltering (Paeth/Up/Sub)**, **identical-row caching**, **C-regex background-run skipping**, fast bit-buffered LZW decoding, and `bytes.fromhex` / `base64.a85decode` for inline vector images.

<img src="docs/figures/Fig2_perf.png" alt="v1 reference vs v2 streaming latency and peak memory comparison" width="100%"/>

| Workload | v1 Reference | v2 Streaming | Gain | Parity |
|---|---:|---:|---:|---|
| `examples/broken` (6 figs, 17 files) | 12.21 s | **1.37 s** | **8.9× faster** | Bit-exact (`eq=True`) |
| `examples/healthy` (4 figs, 13 files) | 12.61 s | **2.46 s** | **5.1× faster** | Bit-exact (`eq=True`) |
| `seed0` `mpl` / `draw.io` bundles | 0.69 s / 0.58 s | **0.072 s / 0.065 s** | **9.6× / 8.9× faster** | Bit-exact (`eq=True`) |
| Full 960-bundle corpus (parse CPU) | 1,798.0 s | **285.4 s** | **6.3× faster** | **0 / 16,320 mismatches** |
| Peak RAM: `Fig2.png` (`4296×1440`) | 477.0 MB | **1.35 MB** | **353× less RAM** | Bit-exact |
| Peak RAM: `mpl` / `draw.io` bundles | 87.7 MB / 68.8 MB | **1.33 MB / 1.03 MB** | **66× / 67× less RAM** | Bit-exact |

---

## Offline Browser Demo (`space/`)

Serve the bundled static frontend locally (no uploads, no remote server or API):

```bash
python -m http.server 8000 --bind 127.0.0.1 --directory space
```

Open `http://127.0.0.1:8000` and drag in your figure folder and manuscript. No model/API keys are needed. [The JS engine](space/figrelease.js) and Python share audit rules and presets. [Node 24 tests](tests/test_js_parity.py) compare their common findings. The 48 × 48 full-canvas `drift-layout` check runs only in Python.

## Reproducing Benchmarks & Tests

```bash
python -m pip install -e ".[dev]"
python -m pytest                                                        # unit, Hypothesis, v1<->v2 parity, zero-dep AST, Node JS parity
ruff check src tests benchmarks scripts                       # lint check
python scripts/make_examples.py                               # regenerate examples/healthy & examples/broken
python benchmarks/generate.py --seeds 0 1 2 --bases 8         # regenerate 960-bundle corpus
python benchmarks/run_ablation.py --engine core               # run full 960-bundle ablation
python benchmarks/run_perf.py                                 # run v1 vs v2 speed & memory benchmark
python scripts/make_figures.py                                # regenerate 800 dpi PNG + EPS + dashboard SVGs
```

## Troubleshooting & contribution

- **Low DPI:** check pixel count against the true print width, then regenerate from the original editable source. Editing only the DPI header does not improve resolution.
- **No figures / missing path:** use valid inputs and numbered names such as `Fig1.png`; ensure the manuscript includes the corresponding figure.
- **Preset mismatch:** inspect `figrelease presets`, select `--preset` or pass a finite positive `--width 88mm`. Built-in thresholds and column dimensions are starting points, not a journal guarantee. Verify the target journal requirements.
- **False drift alarm:** use the dashboard and visual/manual review; the benchmark is a controlled synthetic defect corpus, not a guarantee for every scientific figure.

Contribute a minimal fixture and expected audit result; run the test suite and preserve the [frozen oracle](benchmarks/reference/figrelease_ref/) and [design rules](AGENTS.md).

## Release checks

<img src="assets/badges.svg" alt="figrelease 1.0.0 · Python · stdlib · Ruff">

Run from a fresh checkout in an isolated environment. See the [workflow](.github/workflows/ci.yml) for the full platform matrix.

Install Node.js for the browser parity tests.

```bash
python -m pip install ".[dev]" build "ruff==0.17.8"
ruff check .
ruff format --check .
python -m pytest -v
python -m build
python tools/check_release.py dist
```

## License

MIT — see [LICENSE](LICENSE).
