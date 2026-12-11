"""Staged GPU runner for the recompiled nine-arm correction-policy matrix.

Default is a printed plan. Only --run launches work. Prerequisites are the
completed base smoke and uniform-P oracle gates. Every selected patched binary
gets a fresh exact-module identity check. Optional longperf is a four-arm series.
GPU processes cause immediate exit; at most 3 seconds are allowed for a
process-free utilization counter to settle. Watchdog stops only our group.
"""

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import statistics
import subprocess
import sys
import time
import traceback


HERE = Path(__file__).resolve().parent
PARENTS = ["native_publication_control", "softmax_oneadd", "softmax_bypass"]
POLICIES = ["native", "skip", "execute"]
SMOKE_Q = [129, 8193]
LONG_PARENTS = ["native_publication_control", "softmax_bypass"]
LONG_POLICIES = ["skip", "execute"]
ACTIVE_PHASE_CONTEXT = None


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def require_idle(gpu_state, path, clock=time.monotonic, sleep=time.sleep):
    """Allow only utilization sampling lag, never wait for another process."""
    assert not path.exists(), "Retain previous preflight evidence; use a fresh output directory"
    samples = []
    began = clock()
    while True:
        state = gpu_state()
        samples.append(state)
        elapsed = clock() - began
        write_json(path, dict(elapsed_seconds=elapsed, samples=samples,
                             scope="at most 3 seconds of utilization sampling lag with no GPU processes"))
        assert not state["apps"], "GPU process present; no job queued or started"
        if int(state["gpu"].split(",")[0]) <= 5:
            return
        assert elapsed < 3.0, "GPU utilization did not settle within 3 seconds; no job started"
        sleep(min(0.25, 3.0 - elapsed))


def digest(text):
    values = re.findall(r"\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)", text)
    assert len(values) == 2 and {x[0] for x in values} == {"O", "LSE"}, "Missing/ambiguous output digests"
    return {name: dict(bytes=int(size), fnv1a=int(value)) for name, size, value in values}


def diagnostics(text):
    diag = re.findall(r"\[FA_DIAG\] (\S+) candidate_nonfinite=(\d+) reference_nonfinite=(\d+) first_index=(\d+)", text)
    assert len(diag) == 2 and {x[0] for x in diag} == {"O", "LSE"}, "Expected full O/LSE finite diagnostics"
    exit_codes = re.findall(r"RECOMPILED_APPLICATION_EXIT (-?\d+)", text)
    assert len(exit_codes) == 1
    code = int(exit_codes[0])
    assert code in (0, 1, 255), f"Application crashed or unexpected status {code}"
    errors = re.findall(r"(O|lse) max_diff:([^,]+), mean_diff:([^\s]+)", text)
    assert len(errors) == 2
    numbers = {name: dict(max_abs=float(mx), mean_abs=float(mean)) for name, mx, mean in errors}
    assert all(math.isfinite(value) for row in numbers.values() for value in row.values())
    finite = all(int(a) == int(b) == 0 for _, a, b, _ in diag)
    assert finite, "Candidate or reference contains nonfinite values"
    if code:
        assert "[FAIL]" in text and ("passed_O: 0" in text or "passed_LSE: 0" in text), "Nonzero status is not an expected numeric verification failure"
    return dict(application_exit=code, all_candidate_reference_finite=finite, finite_diagnostics=diag,
                errors=numbers, passed_O="passed_O: 1" in text, passed_LSE="passed_LSE: 1" in text)


def application(exe, q, *, verify=False, warm=0, iterations=1):
    command = [str(exe), "--b=1", "--h=16", f"--q={q}", f"--k={q}", "--d=128", "--mask=no",
               "--tensor_ring_buffers=1", f"--warmup_iterations={warm}", f"--iterations={iterations}"]
    if verify:
        command.append("--verify")
    return command


def base_digest(smoke, parent, q):
    if parent == "native_publication_control":
        selected = [x for x in smoke["results"] if x.get("arm") == parent and x.get("q") == q and x.get("golden") is True]
    else:
        selected = [x for x in smoke["results"] if x.get("arm") == parent and x.get("q") == q and x.get("ones") is False]
    assert selected, f"No base random-input digest for {parent}, q={q}"
    result = selected[0]["digests"]
    assert all(x["digests"] == result for x in selected), "Base repetitions were not identical"
    return result


def performance_comparisons(rows):
    """Summarize valid within-policy contrasts without equating different FA semantics."""
    summaries = {}
    for row in rows:
        key = (row["q"], row["parent_arm"], row["policy"])
        summaries.setdefault(key, []).extend(row["ms"])
    estimates = {key: dict(best_ms=min(values), median_ms=statistics.median(values), samples=len(values))
                 for key, values in summaries.items()}
    contrasts = []

    def contrast(q, reference, treatment, kind, interpretation):
        a, b = (q, *reference), (q, *treatment)
        if a not in estimates or b not in estimates:
            return
        base, trial = estimates[a], estimates[b]
        contrasts.append(dict(q=q, kind=kind, reference=dict(parent=reference[0], policy=reference[1], **base),
                              treatment=dict(parent=treatment[0], policy=treatment[1], **trial),
                              best_latency_reduction_pct=100*(1-trial["best_ms"]/base["best_ms"]),
                              best_throughput_gain_pct=100*(base["best_ms"]/trial["best_ms"]-1),
                              median_latency_reduction_pct=100*(1-trial["median_ms"]/base["median_ms"]),
                              interpretation=interpretation))

    for q in sorted({row["q"] for row in rows}):
        for policy in POLICIES:
            controlled = policy in LONG_POLICIES
            for reference, treatment in [(PARENTS[0], PARENTS[1]), (PARENTS[0], PARENTS[2]), (PARENTS[1], PARENTS[2])]:
                contrast(q, (reference, policy), (treatment, policy), "same_correction_policy",
                         ("Correction body frequency is forced equal; other algorithm and pipeline changes remain." if controlled else
                          "Native correction frequency may differ; this contrast alone does not control O skip rate."))
        for parent in PARENTS:
            for reference, treatment in [("execute", "skip"), ("native", "skip"), ("execute", "native")]:
                contrast(q, (parent, reference), (parent, treatment), "same_parent_policy_effect",
                         "Whole O correction body and overlap effect, including TMEM traffic, scaling, and fence; not multiply-only cost.")
    return dict(results=contrasts,
                limitation="Uniform-P probes and forced-skip native are not production-correct FA. Equal output checks apply only within the documented digest groups; cross-parent native/probe digests intentionally differ.")


def main():
    global ACTIVE_PHASE_CONTEXT
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", required=True, choices=["smoke", "identity", "perf", "longperf"])
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--patch-manifest", type=Path, default=HERE / "recompiled_corr_policy_v1/recompiled_corr_policy_static_audit.json")
    parser.add_argument("--base-build-manifest", type=Path, default=HERE / "softmax_bypass_build/build_manifest.json")
    parser.add_argument("--base-runs-dir", type=Path, default=HERE / "softmax_bypass_runs")
    parser.add_argument("--out-dir", type=Path, default=HERE / "recompiled_corr_policy_runs")
    parser.add_argument("--old-dir", type=Path, default=HERE.parent / "ldred_model_20261127")
    parser.add_argument("--parents", default=",".join(PARENTS))
    parser.add_argument("--ncu", default="/opt/nvidia/nsight-compute/2025.3.1/ncu")
    parser.add_argument("--nsys", default="nsys")
    parser.add_argument("--pipeline-boost-state", choices=["stable", "omit"], default="stable")
    parser.add_argument("--clock-control", choices=["base", "none"], default="base",
                        help="Use none with --pipeline-boost-state omit for identity checks without clock control.")
    parser.add_argument("--performance-q", nargs="+", type=int,
                        help="Default: perf=170100; longperf=510300. Overrides must match that stage.")
    parser.add_argument("--iterations", type=int, default=10)
    args = parser.parse_args()
    assert args.clock_control != "none" or args.pipeline_boost_state == "omit", "No clock control requires omitting pipeline boost control"
    parents = args.parents.split(",")
    assert parents and len(set(parents)) == len(parents) and set(parents) <= set(PARENTS)
    policies = POLICIES
    if args.phase == "longperf":
        assert parents == PARENTS or parents == LONG_PARENTS, "longperf fixes the two required parents"
        parents, policies = LONG_PARENTS, LONG_POLICIES
    args.performance_q = args.performance_q or ([510300] if args.phase == "longperf" else [170100])
    assert args.performance_q == ([510300] if args.phase == "longperf" else [170100]), "Use the bounded stage shape; longperf is explicitly scheduled separately"
    assert args.iterations > 0 and all(q > 0 for q in args.performance_q)
    plan = dict(phase=args.phase, GPU_execution_requested=args.run, parents=parents, policies=policies,
                clock_control=args.clock_control, pipeline_boost_state=args.pipeline_boost_state,
                smoke_shapes=SMOKE_Q, performance_shapes=args.performance_q, warmups_performance=10,
                iterations=args.iterations, patch_manifest=str(args.patch_manifest),
                base_build_manifest=str(args.base_build_manifest), base_runs_dir=str(args.base_runs_dir),
                busy_policy="GPU apps: immediate exit; no-app utilization lag: at most 3 seconds, sampled every 250 ms; no queue/retry", SourceCounters=False,
                measurement_processes=len(parents)*len(policies)*(len(SMOKE_Q) if args.phase == "smoke" else 1 if args.phase == "identity" else 2),
                prerequisites="base smoke/oracle PASS with exact parent SHA; identity needs new smoke; perf needs new smoke+identity; longperf additionally needs completed S170100 matrix")
    if not args.run:
        print(json.dumps(plan, indent=2))
        return
    assert sys.platform.startswith("linux"), "GPU execution mode is intended for the B300 Linux environment"
    sys.path.insert(0, str(args.old_dir))
    from run_ablation import gpu_state, process_identity, kernel_times
    from run_keep_score_load_nop import clock_state

    build = json.loads(args.base_build_manifest.read_text())
    assert build["status"].startswith("COMPILED_ONLY_STATIC_ROLE_COUNTS_PASS")
    base = {x["arm"]: x for x in build["arms"]}
    expected_base_hashes = {name: row["executable_sha256"] for name, row in base.items()}
    assert set(PARENTS) <= base.keys()
    base_gates, base_gate_hashes = {}, {}
    for name in ("smoke", "oracle"):
        path = args.base_runs_dir / (name + ".complete.json")
        gate = json.loads(path.read_text())
        assert gate["status"] == "PASS", f"Base {name} gate not complete"
        assert gate["binary_sha256"] == expected_base_hashes, f"Base {name} gate belongs to different binaries"
        base_gates[name] = gate
        base_gate_hashes[name] = sha(path.read_bytes())
    # The uniform-P oracle must actually have passed both implementations for
    # all three nontrivial cases, not merely have a manually written PASS flag.
    for parent in ("softmax_oneadd", "softmax_bypass"):
        for q in (129, 257, 8193):
            rows = [x for x in base_gates["oracle"]["results"] if x.get("arm") == parent and x.get("q") == q]
            assert len(rows) == 1 and rows[0].get("oracle_status") == "PASS"
    for q in SMOKE_Q:
        assert base_digest(base_gates["smoke"], "softmax_oneadd", q) == base_digest(base_gates["smoke"], "softmax_bypass", q)
    for parent in parents:
        assert sha(Path(base[parent]["executable"]).read_bytes()) == expected_base_hashes[parent]

    patched = json.loads(args.patch_manifest.read_text())
    assert patched["status"] == "STATIC_PREDICATE_PATCH_PASS_RUNTIME_PENDING"
    assert patched["build_manifest_sha256"] == sha(args.base_build_manifest.read_bytes())
    reference = json.loads((args.old_dir / "binary_audit.json").read_text())["ldred32"]["function"]
    all_variants = {(x["parent_arm"], x["policy"]): x for x in patched["variants"]}
    assert len(all_variants) == 9 and set(all_variants) == {(parent, policy) for parent in PARENTS for policy in POLICIES}
    variants = [all_variants[(parent, policy)] for parent in parents for policy in policies]
    texts = {}
    for row in all_variants.values():
        assert row["original_sha256"] == expected_base_hashes[row["parent_arm"]]
        assert all(row[k] is True for k in ("unselected_functions_unchanged", "all_other_file_bytes_identical",
                                           "embedded_ptx_identical", "resources_identical", "controls_identical"))
        assert sha(Path(row["executable"]).read_bytes()) == row["sha256"]
        if row["policy"] == "native":
            assert row["sha256"] == row["original_sha256"] and row["changed_bytes"] == 0
        else:
            assert row["changed_bytes"] == len(row["functions"]) == len(row["changes"])
            assert row["sha256"] != row["original_sha256"]
        function = row["functions"][reference]
        words = (args.patch_manifest.parent / function["text_filename"]).read_bytes()
        assert sha(words) == function["text_sha256"] and len(words) == function["bytes"]
        assert len(words) % 16 == 0 and words
        texts[row["arm"]] = words
    binary_hashes = {x["arm"]: x["sha256"] for x in variants}
    patch_hash = sha(args.patch_manifest.read_bytes())
    out = args.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    completed = out / (args.phase + ".complete.json")
    started = out / (args.phase + ".started.json")
    assert not completed.exists() and not started.exists(), "Prior phase evidence exists; use a new series, never overwrite/retry silently"

    def require_phase(name):
        gate = json.loads((out / (name + ".complete.json")).read_text())
        assert gate["status"] == "PASS" and gate["patch_manifest_sha256"] == patch_hash
        assert gate["base_gate_sha256"] == base_gate_hashes
        assert all(gate["binary_sha256"].get(k) == v for k, v in binary_hashes.items()), "Phase gate does not cover selected binaries"
        return gate

    smoke_gate = None
    if args.phase in ("identity", "perf", "longperf"):
        smoke_gate = require_phase("smoke")
    if args.phase in ("perf", "longperf"):
        require_phase("identity")
    if args.phase == "longperf":
        short_gate = require_phase("perf")
        short_rows = [x for x in short_gate["results"] if x.get("q") == 170100]
        assert {(x["parent_arm"], x["policy"], x["sweep"]) for x in short_rows} == {(p, s, r) for p in PARENTS for s in POLICIES for r in (0, 1)}, "Longperf requires the full completed S170100 matrix"
    require_idle(gpu_state, out / (args.phase + ".preflight.json"))
    write_json(started, dict(plan=plan, pid=os.getpid(), time=time.time(), patch_manifest_sha256=patch_hash,
                            base_gate_sha256=base_gate_hashes, binary_sha256=binary_hashes))
    ACTIVE_PHASE_CONTEXT = dict(out=out, phase=args.phase, started=time.time(), patch_manifest_sha256=patch_hash)
    env = dict(os.environ, FA_OUTPUT_DIGEST="1", FA_VERIFY_DIAG="1")
    for name in ("CUDA_DISABLE_PTX_JIT", "CUDA_FORCE_PTX_JIT", "FA_UNIFORM_DUMP_PREFIX"):
        env.pop(name, None)
    results = []

    def save(row):
        results.append(row)
        ACTIVE_PHASE_CONTEXT["retained_rows"] = len(results)
        write_json(out / (args.phase + ".partial.json"), dict(plan=plan, results=results))
        print("RECORDED", row["key"], flush=True)

    def run(command, key, timeout):
        prefix = out / key
        assert not any(prefix.with_suffix(suffix).exists() for suffix in (".log", ".sqlite", ".nsys-rep", ".ncu-rep"))
        require_idle(gpu_state, prefix.with_suffix(".settling.json"))
        initial_config = clock_state()
        with prefix.with_suffix(".log").open("w") as log, prefix.with_suffix(".telemetry.jsonl").open("w") as telemetry:
            log.write("COMMAND " + json.dumps(command) + "\n")
            log.flush()
            proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
            owned = {}
            identity = process_identity(proc.pid)
            if identity:
                owned[proc.pid] = identity["start_ticks"]
            began = time.monotonic()
            failure = None

            def stop_owned():
                # Popen created this process group; never signal a PID from
                # the foreign-process list returned by the GPU monitor.
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()

            try:
                while proc.poll() is None:
                    state = dict(**gpu_state(proc.pid, owned), clock_config=clock_state(), observed_monotonic_ns=time.monotonic_ns())
                    telemetry.write(json.dumps(state) + "\n")
                    telemetry.flush()
                    if state["foreign"]:
                        failure = "foreign GPU task appeared"
                    if args.phase in ("perf", "longperf") and state["clock_config"]["value"] != initial_config["value"]:
                        failure = "configured clock or power limit changed during performance process"
                    if time.monotonic() - began > timeout:
                        failure = "bounded watchdog timeout"
                    if failure:
                        stop_owned()
                        break
                    time.sleep(0.25)
                final_state = dict(**gpu_state(proc.pid, owned), clock_config=clock_state(), observed_monotonic_ns=time.monotonic_ns())
                telemetry.write(json.dumps(dict(final_observation=True, **final_state)) + "\n")
                telemetry.flush()
                if final_state["foreign"]:
                    failure = "foreign GPU task appeared in final observation"
                if args.phase in ("perf", "longperf") and final_state["clock_config"]["value"] != initial_config["value"]:
                    failure = "configured clock or power limit changed in final observation"
            except BaseException:
                if proc.poll() is None:
                    stop_owned()
                raise
            assert not failure, f"{key}: {failure}; retained evidence, no retry"
            assert proc.returncode == 0, f"{key}: exit={proc.returncode}; inspect retained evidence"
        text = prefix.with_suffix(".log").read_text()
        return prefix, text, digest(text)

    if args.phase == "smoke":
        for q in SMOKE_Q:
            by_arm = {}
            for row in variants:
                parent, policy, name = row["parent_arm"], row["policy"], row["arm"]
                key = f"smoke_q{q}_{name}"
                if parent == "native_publication_control":
                    command = [sys.executable, str(Path(__file__).resolve()), "--child"] + application(row["executable"], q, verify=True)
                    _, text, actual = run(command, key, 600)
                    info = diagnostics(text)
                    if policy in ("native", "execute"):
                        assert info["application_exit"] == 0 and info["passed_O"] and info["passed_LSE"], "Native/execute golden failed"
                        assert actual == base_digest(base_gates["smoke"], parent, q), "Native/execute output changed from validated baseline"
                    save(dict(key=key, arm=name, parent_arm=parent, policy=policy, q=q, digests=actual,
                              **info, interpretation="normal FA golden" if policy != "skip" else "finite/termination gate only; skip is not generally correct FA"))
                else:
                    _, _, actual = run(application(row["executable"], q), key, 180)
                    assert actual == base_digest(base_gates["smoke"], parent, q), "Patched probe differs from host-oracle validated native-policy probe"
                    save(dict(key=key, arm=name, parent_arm=parent, policy=policy, q=q, digests=actual,
                              uniform_probe_base_digest_identical=True, finite_inherited_from_oracle=True,
                              interpretation="uniform-P finite oracle inherited through identical O/LSE output digest"))
                by_arm[(parent, policy)] = actual
            if "native_publication_control" in parents:
                assert by_arm[("native_publication_control", "native")] == by_arm[("native_publication_control", "execute")]
            probes = [actual for (parent, _), actual in by_arm.items() if parent.startswith("softmax_")]
            assert not probes or all(actual == probes[0] for actual in probes)

    elif args.phase == "identity":
        for row in variants:
            name = row["arm"]
            key = f"identity_q8193_{name}"
            command = [args.ncu, "--config-file", "off", "--clock-control", args.clock_control, "--cache-control", "none",
                       "--kernel-name-base", "demangled", "--kernel-name", "regex:Sm100FmhaFwdKernelTmaWarpspecialized",
                       "--launch-skip", "0", "--launch-count", "1", "--metrics",
                       "gpu__time_duration.sum,gpc__cycles_elapsed.avg.per_second,sm__cycles_elapsed.avg",
                       "--export", str(out / key)]
            if args.pipeline_boost_state != "omit":
                command += ["--pipeline-boost-state", args.pipeline_boost_state]
            command += application(row["executable"], 8193)
            prefix, _, actual = run(command, key, 180)
            report = prefix.with_suffix(".ncu-rep").read_bytes()
            assert report.count(texts[name]) == 1, "Expected exact native function absent or duplicated"
            for other, words in texts.items():
                if words != texts[name]:
                    assert report.count(words) == 0, "Another parent/policy function appears in loaded module: " + other
            prior = [x for x in smoke_gate["results"] if x["arm"] == name and x["q"] == 8193]
            assert len(prior) == 1 and actual == prior[0]["digests"], "Profiler changed output digest"
            with prefix.with_suffix(".csv").open("w") as stream:
                subprocess.run([args.ncu, "--config-file", "off", "--import", str(prefix.with_suffix(".ncu-rep")),
                                "--page", "raw", "--csv", "--print-units", "base"], stdout=stream, check=True)
            save(dict(key=key, arm=name, parent_arm=row["parent_arm"], policy=row["policy"], q=8193,
                      exact_module=True, exact_function=reference, function_sha256=sha(texts[name]),
                      report_sha256=sha(report), digests=actual))

    else:
        performance_digests = {}
        for q in args.performance_q:
            for sweep, ordered in enumerate((variants, list(reversed(variants)))):
                for row in ordered:
                    key = f"perf_q{q}_s{sweep}_{row['arm']}"
                    command = [args.nsys, "profile", "--trace=cuda", "--sample=none", "--cpuctxsw=none", "--export=sqlite",
                               "--output=" + str(out / key)] + application(row["executable"], q, warm=10, iterations=args.iterations)
                    prefix, _, actual = run(command, key, 900)
                    times, attrs, kernel = kernel_times(prefix.with_suffix(".sqlite"), args.iterations)
                    assert "ResidualMask" in kernel and "VariableLength" not in kernel
                    assert len(times) == args.iterations and all(math.isfinite(value) and value > 0 for value in times)
                    group = ("uniform-P" if row["parent_arm"].startswith("softmax_") else
                             "native-skip" if row["policy"] == "skip" else "native-valid")
                    digest_key = (q, group)
                    if digest_key in performance_digests:
                        assert actual == performance_digests[digest_key], "Large-shape output digest changed within matched policies/sweeps"
                    else:
                        performance_digests[digest_key] = actual
                    save(dict(key=key, arm=row["arm"], parent_arm=row["parent_arm"], policy=row["policy"],
                              q=q, h=16, sweep=sweep, ms=times, best_ms=min(times), median_ms=statistics.median(times),
                              kernel=kernel, attributes=attrs, digests=actual,
                              timing="main-kernel GPU spans only; 10 warmups excluded; host/launch-wait/init/golden excluded",
                              semantics="native FA" if row["parent_arm"] == "native_publication_control" and row["policy"] != "skip" else "intentional ablation probe"))
    if args.phase in ("perf", "longperf"):
        write_json(out / (args.phase + ".comparisons.json"), performance_comparisons(results))
    write_json(completed, dict(status="PASS", phase=args.phase, patch_manifest_sha256=patch_hash,
                               base_gate_sha256=base_gate_hashes, binary_sha256=binary_hashes,
                               time=time.time(), parents=parents, policies=policies, plan=plan, results=results))
    ACTIVE_PHASE_CONTEXT = None
    print("PHASE_COMPLETE", args.phase, flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--child":
        child = subprocess.run(sys.argv[2:])
        print("RECOMPILED_APPLICATION_EXIT", child.returncode, flush=True)
        # Preserve an expected numeric verification failure as data. Signals,
        # illegal instructions, and other unexpected statuses are still errors.
        sys.exit(0 if child.returncode in (0, 1, 255) else 93)
    try:
        main()
    except (Exception, KeyboardInterrupt) as error:
        if ACTIVE_PHASE_CONTEXT:
            context = dict(ACTIVE_PHASE_CONTEXT)
            out = context.pop("out")
            write_json(out / (context["phase"] + ".stopped.json"),
                       dict(status="STOPPED", **context, error=repr(error), traceback=traceback.format_exc(),
                            automatic_retry=False, time=time.time()))
        raise
