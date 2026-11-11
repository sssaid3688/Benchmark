#!/usr/bin/env python3
"""Summarize main-kernel samples only, excluding the requested warmup count."""
import argparse
import json
import sqlite3
import statistics
from pathlib import Path

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("sqlite", type=Path)
parser.add_argument("--warmup", type=int, required=True)
parser.add_argument("--iters", type=int, required=True)
parser.add_argument("--elements", type=int, required=True)
args = parser.parse_args()
with sqlite3.connect(f"file:{args.sqlite.resolve()}?mode=ro", uri=True) as db:
    rows = db.execute(
        "SELECT s.value, k.start, k.end FROM CUPTI_ACTIVITY_KIND_KERNEL k "
        "JOIN StringIds s ON s.id=k.shortName ORDER BY k.start"
    ).fetchall()
main = [(end-start)/1000 for name, start, end in rows if "row_col_rht_gemm_device" in name]
amax = [name for name, _, _ in rows if "HadamardAmaxTmaKernel" in name]
if len(main) != args.warmup + args.iters or len(amax) != len(main):
    raise RuntimeError(f"Unexpected kernel counts: main={len(main)}, AMAX={len(amax)}")
samples = main[args.warmup:]
median = statistics.median(samples)
print(json.dumps({
    "samples": len(samples), "median_us": median, "min_us": min(samples),
    "max_us": max(samples), "logical_bytes": args.elements * 41 // 16,
    "logical_TB_s": (args.elements * 41 // 16) / median / 1e6,
    "samples_us": samples,
}, indent=2))
