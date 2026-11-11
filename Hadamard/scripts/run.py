#!/usr/bin/env python3
"""Run the private small-shape library in the TE container."""
import argparse
from datetime import datetime
import os
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SHAPES = [(8192, 2048), (8192, 4096), (16384, 2048)]


def run(*args):
    subprocess.run(list(args), check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--nsys", action="store_true")
    parser.add_argument("--shape-idx", type=int, choices=range(3))
    parser.add_argument("--fm", type=int, choices=[1], default=1)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--iters", type=int, default=30)
    args = parser.parse_args()
    if args.nsys and args.shape_idx is None:
        parser.error("--nsys requires --shape-idx")
    if args.warmup < 0 or args.iters <= 0:
        parser.error("invalid warmup/iters")
    container = os.environ.get("CONTAINER", "te-base")
    te = os.environ.get("TE_ROOT", "/workspace/hadamard_opti/TransformerEngine")
    variant = os.environ.get("HADAMARD_VARIANT", "optimized")
    if variant not in ("optimized", "baseline"):
        parser.error("HADAMARD_VARIANT must be optimized or baseline")
    build = os.environ.get("HADAMARD_BUILD_DIR", f"/tmp/benchmark_hadamard_small_opti/{variant}")
    scripts = build + "/scripts"
    run("docker", "exec", container, "test", "-f", build + "/libtransformer_engine_hadamard.so")
    run("docker", "exec", container, "mkdir", "-p", scripts)
    run("docker", "cp", str(ROOT / "scripts/benchmark.py"), f"{container}:{scripts}/benchmark.py")
    env = ["docker", "exec", "-e", f"PYTHONPATH={te}", "-e", "NVTE_USE_FAST_MATH=1",
           "-e", f"LD_PRELOAD={build}/libtransformer_engine_hadamard.so", container]
    app = ["python3", scripts + "/benchmark.py", "--warmup", str(args.warmup),
           "--iters", str(args.iters), "--fm", "1"]
    if args.shape_idx is not None:
        app += ["--shape-idx", str(args.shape_idx)]
    if not args.nsys:
        run(*(env + app))
        return
    tag = f"{variant}_shape{args.shape_idx}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"
    stem = build + "/" + tag
    run(*(env + ["nsys", "profile", "--trace=cuda,nvtx", "--sample=none",
                 "--cpuctxsw=none", "--stats=false", "-o", stem] + app + ["--nsys"]))
    run("docker", "exec", container, "nsys", "export", "--type=sqlite",
        "--output", stem + ".sqlite", stem + ".nsys-rep")
    reports = ROOT / "nsys_reports"
    reports.mkdir(exist_ok=True)
    for suffix in (".nsys-rep", ".sqlite"):
        run("docker", "cp", f"{container}:{stem}{suffix}", str(reports / (tag + suffix)))
    m, k = SHAPES[args.shape_idx]
    run("python3", str(ROOT / "scripts/summarize_nsys.py"), str(reports / (tag + ".sqlite")),
        "--warmup", str(args.warmup), "--iters", str(args.iters), "--elements", str(m*k))


if __name__ == "__main__":
    main()
