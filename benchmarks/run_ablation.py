"""Ablation study on the defect-injection corpus.

Every bundle is parsed once; each configuration re-evaluates the same parse,
so all rows share data, splits and seeds. Metrics are reported per seed and as
mean +- std over seeds.

    python benchmarks/run_ablation.py --engine reference   # the frozen ablation engine
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from concurrent.futures import ProcessPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(HERE, "_data")

CODES = {
    "drift": {"drift-aspect", "drift-layout", "drift-text", "drift-colour", "drift-time"},
    "pseudo": {"pseudo-vector"},
    "lowdpi": {"low-dpi"},
    "slot": {"missing-source", "missing-vector", "missing-raster", "tex-missing-file"},
    "tex": {"tex-distortion"},
}
CLASSES = list(CODES)
SIGNALS = ("aspect", "layout", "text", "colour", "time")

CONFIGS = {
    "Full model": {},
    "M1 closure -> exact stem, no TeX width": {"ids": "exact", "tex_width": False},
    "M2 resolution -> header DPI, suffix vector": {"dpi": "nominal", "pseudo": False},
    "M3 drift -> mtime only": {"drift": "mtime"},
    "M3 drift -> file existence only": {"drift": "none"},
    "M3 layout -> all-ink only": {"dark_layout": False},
    "M3 colour -> global hue only": {"spatial_colour": False},
}
for s in SIGNALS:
    CONFIGS["M3 without %s" % s] = {"signals": tuple(x for x in SIGNALS if x != s)}
for s in SIGNALS:
    CONFIGS["M3 %s only" % s] = {"signals": (s,)}

_ENGINE = None


def _engine(name):
    global _ENGINE
    if _ENGINE is None:
        if name == "reference":
            sys.path.insert(0, os.path.join(HERE, "reference"))
            import figrelease_ref.audit as mod
        else:
            sys.path.insert(0, os.path.join(ROOT, "src"))
            import figrelease.audit as mod
        _ENGINE = mod
    return _ENGINE


def run_bundle(args):
    path, engine, configs = args
    mod = _engine(engine)
    t = time.perf_counter()
    b = mod.collect([os.path.join(path, "figures")], tex=os.path.join(path, "manuscript.tex"))
    parse_s = time.perf_counter() - t
    out = {}
    for name, cfg in configs.items():
        rep = mod.evaluate(b, cfg=cfg)
        out[name] = sorted({f["code"] for f in rep["findings"]})
    with open(os.path.join(path, "label.json"), encoding="utf-8") as fh:
        label = json.load(fh)
    return {"path": os.path.relpath(path, DATA).replace("\\", "/"), "label": label, "codes": out, "parse_s": parse_s}


def metrics(rows, config):
    res = {}
    for c in CLASSES:
        tp = fp = fn = tn = 0
        for r in rows:
            truth = c in r["label"]["defects"]
            det = bool(CODES[c] & set(r["codes"][config]))
            tp += truth and det
            fn += truth and not det
            fp += (not truth) and det
            tn += (not truth) and not det
        rec = tp / (tp + fn) if tp + fn else float("nan")
        prec = tp / (tp + fp) if tp + fp else 1.0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) else 0.0
        res[c] = {"recall": rec, "fpr": fp / (fp + tn) if fp + tn else 0.0, "precision": prec, "f1": f1}
    clean = [r for r in rows if not r["label"]["defects"]]
    res["clean_pass"] = sum(1 for r in clean if not r["codes"][config]) / max(1, len(clean))
    return res


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", choices=["reference", "core"], default="core")
    ap.add_argument("--seeds", nargs="*", default=None)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--out", default=os.path.join(HERE, "results", "ablation.json"))
    ap.add_argument("--save-rows", action="store_true", help="Include per-bundle rows in JSON output")
    a = ap.parse_args(argv)
    seeds = a.seeds or sorted(d for d in os.listdir(DATA) if d.startswith("seed"))
    jobs = []
    for s in seeds:
        for b in sorted(os.listdir(os.path.join(DATA, s))):
            jobs.append((os.path.join(DATA, s, b), a.engine, CONFIGS))
    t = time.perf_counter()
    with ProcessPoolExecutor(a.workers) as ex:
        rows = list(ex.map(run_bundle, jobs, chunksize=4))
    wall = time.perf_counter() - t
    table = _aggregate(rows, seeds)
    heldout = [s for s in seeds if s != "seed0"]
    table_heldout = _aggregate(rows, heldout) if heldout else {}
    # drift attribution by mutation x signal (full model)
    attrib = {}
    for r in rows:
        if "drift" not in r["label"]["defects"]:
            continue
        key = "%s/%s" % (r["label"]["family"], r["label"]["mutation"])
        a_ = attrib.setdefault(key, {"n": 0, "detected": 0, **{s: 0 for s in SIGNALS}})
        a_["n"] += 1
        codes = set(r["codes"]["Full model"])
        a_["detected"] += bool(codes & CODES["drift"])
        for s in SIGNALS:
            a_[s] += ("drift-" + s) in codes
    clean_fp = {}
    for r in rows:
        if not r["label"]["defects"]:
            for c in r["codes"]["Full model"]:
                clean_fp[c] = clean_fp.get(c, 0) + 1
    missed = [
        r["path"]
        for r in rows
        if r["label"]["defects"] and not any(CODES[c] & set(r["codes"]["Full model"]) for c in r["label"]["defects"])
    ]
    out = {
        "engine": a.engine,
        "bundles": len(rows),
        "seeds": seeds,
        "heldout_seeds": heldout,
        "wall_s": wall,
        "parse_s_total": sum(r["parse_s"] for r in rows),
        "table": table,
        "table_heldout": table_heldout,
        "attribution": attrib,
        "clean_false_alarms": clean_fp,
        "missed": missed,
    }
    if a.save_rows:
        out["rows"] = rows
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, sort_keys=True)
    md_path = os.path.splitext(a.out)[0] + ".md"
    with open(md_path, "w", encoding="utf-8") as fh:
        fh.write(format_markdown(out))
    print_table(out)


def _aggregate(rows, seeds):
    table = {}
    for name in CONFIGS:
        per_seed = [metrics([r for r in rows if r["path"].startswith(s + "/")], name) for s in seeds]
        agg = {}
        for key in per_seed[0]:
            if key == "clean_pass":
                vals = [m[key] for m in per_seed]
                agg[key] = {"mean": statistics.mean(vals), "std": statistics.pstdev(vals)}
            else:
                agg[key] = {}
                for mk in per_seed[0][key]:
                    vals = [m[key][mk] for m in per_seed]
                    agg[key][mk] = {"mean": statistics.mean(vals), "std": statistics.pstdev(vals)}
        table[name] = agg
    return table


def format_markdown(out):
    lines = ["# Ablation Results (%d bundles, engine=%s)" % (out["bundles"], out["engine"]), ""]
    for title, tbl in [
        ("All seeds (%s)" % ", ".join(out["seeds"]), out["table"]),
        ("Held-out seeds (%s)" % ", ".join(out.get("heldout_seeds", [])), out.get("table_heldout", {})),
    ]:
        if not tbl:
            continue
        lines += [
            "## " + title,
            "",
            "| Config | Drift R | Drift FPR | Drift F1 | Pseudo R | Low-DPI R | Low-DPI FPR | Slot R | Slot FPR | TeX R | Clean Pass |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
        for name in CONFIGS:
            if name not in tbl:
                continue
            t = tbl[name]
            lines.append(
                "| %s | %s | %s | %s | %s | %s | %s | %s | %s | %s | %s |"
                % (
                    name,
                    fmt(t["drift"]["recall"]),
                    fmt(t["drift"]["fpr"]),
                    fmt(t["drift"]["f1"]),
                    fmt(t["pseudo"]["recall"]),
                    fmt(t["lowdpi"]["recall"]),
                    fmt(t["lowdpi"]["fpr"]),
                    fmt(t["slot"]["recall"]),
                    fmt(t["slot"]["fpr"]),
                    fmt(t["tex"]["recall"]),
                    fmt(t["clean_pass"]),
                )
            )
        lines.append("")
    lines += [
        "## Drift Attribution (Full Model)",
        "",
        "| Mutation | N | Detected | Aspect | Layout | Text | Colour | Time |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for k, v in sorted(out["attribution"].items()):
        lines.append(
            "| %s | %d | %d | %d | %d | %d | %d | %d |"
            % (k, v["n"], v["detected"], v["aspect"], v["layout"], v["text"], v["colour"], v["time"])
        )
    lines += [
        "",
        "Clean false alarms: `%s`" % out["clean_false_alarms"],
        "",
        "Missed bundles: %d" % len(out["missed"]),
        "",
    ]
    return "\n".join(lines)


def fmt(m):
    return "%.3f±%.3f" % (m["mean"], m["std"])


def print_table(out):
    print(
        "bundles=%d seeds=%s wall=%.1fs parse=%.1fs"
        % (out["bundles"], ",".join(out["seeds"]), out["wall_s"], out["parse_s_total"])
    )
    hdr = [
        "config",
        "drift R",
        "drift FPR",
        "drift F1",
        "pseudo R",
        "lowdpi R",
        "lowdpi FPR",
        "slot R",
        "slot FPR",
        "tex R",
        "clean pass",
    ]
    print(" | ".join(hdr))
    for name, t in out["table"].items():
        print(
            " | ".join(
                [
                    name,
                    fmt(t["drift"]["recall"]),
                    fmt(t["drift"]["fpr"]),
                    fmt(t["drift"]["f1"]),
                    fmt(t["pseudo"]["recall"]),
                    fmt(t["lowdpi"]["recall"]),
                    fmt(t["lowdpi"]["fpr"]),
                    fmt(t["slot"]["recall"]),
                    fmt(t["slot"]["fpr"]),
                    fmt(t["tex"]["recall"]),
                    fmt(t["clean_pass"]),
                ]
            )
        )
    print("\nattribution (full model):")
    for k, v in sorted(out["attribution"].items()):
        print("  %-18s n=%3d det=%3d  " % (k, v["n"], v["detected"]) + " ".join("%s=%d" % (s, v[s]) for s in SIGNALS))
    print("\nclean false alarms:", out["clean_false_alarms"])
    print("missed:", len(out["missed"]), out["missed"][:12])


if __name__ == "__main__":
    main()
