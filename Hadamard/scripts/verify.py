#!/usr/bin/env python3
"""Compare exact FP4 and scale bytes in separate baseline/optimized processes."""
import argparse
import json
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", default=os.environ.get("CONTAINER", "te-base"))
    parser.add_argument("--te-root", default=os.environ.get("TE_ROOT", "/workspace/hadamard_opti/TransformerEngine"))
    parser.add_argument("--baseline-dir", default="/tmp/benchmark_hadamard_small_opti/baseline")
    parser.add_argument("--optimized-dir", default="/tmp/benchmark_hadamard_small_opti/optimized")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    records = {}
    for name, build in [("baseline", args.baseline_dir), ("optimized", args.optimized_dir)]:
        bench = build + "/verify_benchmark.py"
        subprocess.run(["docker", "cp", str(ROOT / "scripts/benchmark.py"),
                        f"{args.container}:{bench}"], check=True)
        p = subprocess.run(
            ["docker", "exec", "-e", f"PYTHONPATH={args.te_root}", "-e", "NVTE_USE_FAST_MATH=1",
             "-e", f"LD_PRELOAD={build}/libtransformer_engine_hadamard.so",
             args.container, "python3", bench, "--verify"],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        if p.returncode:
            raise RuntimeError(p.stdout + p.stderr)
        rows = [line for line in p.stdout.splitlines() if line.startswith("DIGEST ")]
        if len(rows) != 9:
            raise RuntimeError(f"{name}: expected 9 cases, got {len(rows)}")
        records[name] = rows
    if records["baseline"] != records["optimized"]:
        raise RuntimeError(json.dumps(records, indent=2))
    result = {"bitwise_equal": True, "cases": 9, "digests": records["optimized"]}
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n")
    print("PASS: FP4 and scale are byte-identical for all 9 cases.")


if __name__ == "__main__":
    main()
