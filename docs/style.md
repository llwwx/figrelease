# Visual Style Tokens

Shared design tokens used across the SVG acceptance dashboard (`src/figrelease/report.py`),
publication figures (`scripts/make_figures.py`), and the browser demo (`space/`).

## Palette

| Token   | Hex       | Role                                              |
| ------- | --------- | ------------------------------------------------- |
| `INK`   | `#1d2433` | Primary text, axes, threshold ticks               |
| `MUTED` | `#6b7385` | Secondary captions, column headers, metadata      |
| `RULE`  | `#d5d9e2` | Hairlines, empty tracks, inactive drift dots      |
| `PANEL` | `#f3f4f7` | Alternating table rows, card surfaces             |
| `PASS`  | `#2a8c82` | Passing status, adequate DPI bars, healthy series |
| `WARN`  | `#d99a2b` | Warning badges, non-blocking findings             |
| `FAIL`  | `#b8323a` | Failing status, sub-threshold DPI, drift alerts   |
| `SLOT`  | `#36507a` | Present slot pills, primary data series           |

## Typography

- Primary sans-serif stack: `Helvetica, Arial, sans-serif` (matplotlib fallback: `DejaVu Sans`)
- Monospace (code, hashes, CLI output): `ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`
- Tabular numerals for DPI, percentages, and latency tables.

## Figure Conventions

- Export every documentation/paper figure at `800 dpi` PNG and vector `EPS` (or `SVG` for web).
- Open top and right spines, thin axes rules (`0.8 pt`), direct value labels where space permits.
- Colorblind-safe status encoding: always pair colour with shape, text label, or fill/outline contrast.
