# Frozen Reference Engine (`figrelease_ref`)

This directory holds the frozen v1 reference implementation of `figrelease` used as the
ground-truth oracle for:

1. The 960-bundle defect-injection ablation study (`benchmarks/run_ablation.py --engine reference`).
2. Bit-for-bit / report-for-report equivalence testing against the refactored v2 engine in
   `src/figrelease/` (`tests/test_equivalence.py`).
3. Speed, peak-memory, and SLOC benchmarking (`benchmarks/run_perf.py`).

Do not modify this directory after freezing.
