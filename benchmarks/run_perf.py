"""Speed, peak-memory, parity, and SLOC benchmark: refactored v2 vs frozen v1 reference.

python benchmarks/run_perf.py
"""

from __future__ import annotations

import gc
import json
import os
import sys
import time
import tracemalloc
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path[:0] = [str(ROOT / "src"), str(HERE / "reference"), str(ROOT / "scripts")]

import figrelease_ref.audit as ref_audit  # noqa: E402
from loc import count as count_loc  # noqa: E402

import figrelease.audit as new_audit  # noqa: E402


def timed_bundle(engine, figs_dir, tex_path):
    t0 = time.perf_counter()
    rep = engine.audit([str(figs_dir)], tex=str(tex_path))
    return rep, time.perf_counter() - t0


def peak_mem_bundle(engine, figs_dir, tex_path):
    gc.collect()
    tracemalloc.start()
    engine.audit([str(figs_dir)], tex=str(tex_path))
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return peak


def main():
    cases = [
        ("examples/healthy", ROOT / "examples/healthy/figures", ROOT / "examples/healthy/manuscript.tex", False),
        ("examples/broken", ROOT / "examples/broken/figures", ROOT / "examples/broken/manuscript.tex", False),
    ]
    seed0 = HERE / "_data" / "seed0"
    if seed0.is_dir():
        for fam in ("mpl", "drawio", "ai", "rs"):
            for var in ("clean-a", "drift-0"):
                d = seed0 / f"{fam}_00_{var}"
                if d.is_dir():
                    cases.append((f"seed0/{fam}_00_{var}", d / "figures", d / "manuscript.tex", var == "clean-a"))

    rows = []
    tot_ref_s = tot_new_s = 0.0
    mismatches = 0
    for name, figs, tex, do_mem in cases:
        rep_r, t_r = timed_bundle(ref_audit, figs, tex)
        rep_n, t_n = timed_bundle(new_audit, figs, tex)
        eq = rep_r == rep_n
        if not eq:
            mismatches += 1
        tot_ref_s += t_r
        tot_new_s += t_n
        row = {
            "case": name,
            "ref_s": round(t_r, 4),
            "v2_s": round(t_n, 4),
            "speedup": round(t_r / max(t_n, 1e-6), 2),
            "exact_match": eq,
        }
        if do_mem:
            m_r = peak_mem_bundle(ref_audit, figs, tex)
            m_n = peak_mem_bundle(new_audit, figs, tex)
            row["ref_peak_mb"] = round(m_r / (1024 * 1024), 2)
            row["v2_peak_mb"] = round(m_n / (1024 * 1024), 2)
            row["mem_ratio"] = round(m_r / max(m_n, 1), 2)
            mem_s = f"  mem={row['ref_peak_mb']:5.1f}MB->{row['v2_peak_mb']:4.1f}MB ({row['mem_ratio']:4.1f}x)"
        else:
            mem_s = ""
        rows.append(row)
        print(f"{name:22s} ref={t_r:6.2f}s  v2={t_n:6.3f}s  speedup={row['speedup']:5.1f}x  eq={eq}{mem_s}", flush=True)

    # Peak memory on the largest single raster (examples/healthy/figures/Fig2.png, 4296x1440)
    big_png = ROOT / "examples/healthy/figures/Fig2.png"
    import figrelease_ref.raster as ref_r

    import figrelease.raster as new_r

    gc.collect()
    tracemalloc.start()
    ref_r.parse_png(str(big_png))
    _, big_ref_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    gc.collect()
    tracemalloc.start()
    new_r.parse_png(str(big_png))
    _, big_new_mem = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    print(
        f"\nFig2.png (4296x1440) peak memory: ref={big_ref_mem / (1024 * 1024):.1f} MB  "
        f"v2={big_new_mem / (1024 * 1024):.1f} MB  reduction={big_ref_mem / max(big_new_mem, 1):.1f}x",
        flush=True,
    )

    loc_ref = count_loc(HERE / "reference" / "figrelease_ref")
    loc_v2 = count_loc(ROOT / "src" / "figrelease")
    out = {
        "cases": rows,
        "large_png_memory": {
            "file": "examples/healthy/figures/Fig2.png",
            "pixels": "4296x1440",
            "ref_peak_mb": round(big_ref_mem / (1024 * 1024), 2),
            "v2_peak_mb": round(big_new_mem / (1024 * 1024), 2),
            "reduction": round(big_ref_mem / max(big_new_mem, 1), 2),
        },
        "summary": {
            "total_ref_s": round(tot_ref_s, 3),
            "total_v2_s": round(tot_new_s, 3),
            "overall_speedup": round(tot_ref_s / max(tot_new_s, 1e-6), 2),
            "mismatches": mismatches,
            "loc_ref": loc_ref,
            "loc_v2": loc_v2,
        },
    }
    res_path = HERE / "results" / "perf.json"
    if res_path.is_file():
        prev = json.loads(res_path.read_text(encoding="utf-8"))
        if "corpus_960" in prev:
            out["corpus_960"] = prev["corpus_960"]
    os.makedirs(res_path.parent, exist_ok=True)
    res_path.write_text(json.dumps(out, indent=2, sort_keys=True), encoding="utf-8")
    print("\nSummary:", json.dumps(out["summary"], indent=2))


if __name__ == "__main__":
    main()
