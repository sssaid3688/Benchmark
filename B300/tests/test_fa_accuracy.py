#!/usr/bin/env python3
"""B300 MXFP8 attention correctness and synchronization regression."""
import argparse
import subprocess
import sys

CASES = [
    (1, 1, 1, 1, 1, "no", "qbegin"),
    (1, 1, 1, 127, 127, "no", "qbegin"),
    (1, 1, 1, 128, 128, "no", "qbegin"),
    (1, 1, 1, 129, 129, "no", "qbegin"),
    (1, 1, 1, 255, 255, "no", "qbegin"),
    (1, 1, 1, 256, 256, "no", "qbegin"),
    (1, 1, 1, 257, 257, "no", "qbegin"),
    (2, 4, 4, 1025, 777, "no", "qbegin"),
    (1, 4, 4, 777, 1025, "no", "qbegin"),
    (1, 4, 4, 4095, 4095, "no", "qbegin"),
    (1, 1, 1, 16385, 16385, "no", "qbegin"),
    (1, 1, 1, 128, 128, "causal", "qbegin"),
    (1, 1, 1, 129, 129, "causal", "qbegin"),
    (1, 1, 1, 257, 257, "causal", "qbegin"),
    (1, 4, 4, 1025, 1025, "causal", "qbegin"),
    (1, 4, 4, 4095, 4095, "causal", "qbegin"),
    (1, 1, 1, 129, 257, "causal", "qend"),
    (1, 1, 1, 257, 129, "causal", "qend"),
    (1, 1, 1, 513, 17, "causal", "qend"),
]
STRESS = [(1, 16, 16, q, q, "no", "qbegin") for q in (8192, 8193)]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", required=True, help="Path to the built 2-SM benchmark")
    parser.add_argument("--stress-repetitions", type=int, default=3)
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()
    if args.stress_repetitions < 1 or args.timeout < 1:
        parser.error("repetitions and timeout must be positive")
    failures = 0
    cases = CASES + STRESS * args.stress_repetitions
    for case in cases:
        b, h, hk, q, k, mask, mode = case
        command = [args.exe, f"--b={b}", f"--h={h}", f"--h_k={hk}",
                   f"--q={q}", f"--k={k}", "--d=128", f"--mask={mask}",
                   f"--causal-type={mode}", "--verify", "--warmup_iterations=0",
                   "--iterations=1"]
        try:
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, timeout=args.timeout)
            ok = (result.returncode == 0 and "passed_O: 1" in result.stdout
                  and "passed_LSE: 1" in result.stdout)
            if not ok:
                print(result.stdout, flush=True)
            print(f"{'PASS' if ok else 'FAIL'} {case}", flush=True)
        except subprocess.TimeoutExpired:
            ok = False
            print(f"TIMEOUT {case}", flush=True)
        failures += not ok
    print(f"RESULT {len(cases) - failures}/{len(cases)} passed", flush=True)
    return int(failures != 0)

if __name__ == "__main__":
    sys.exit(main())
