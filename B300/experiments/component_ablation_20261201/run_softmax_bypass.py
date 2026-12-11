"""Explicitly gated GPU runner and CPU uniform-P oracle.

No GPU work without --run. A busy GPU causes immediate failure, never queueing.
Phases: smoke, oracle, identity, perf. Preparation/compilation is separate.
CPU-only raw-output validation: --phase check-dump --dump-prefix PATH.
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
import struct
import subprocess
import sys
import time

import prepare_allhw_exp as core


P = Path(__file__).resolve().parent
DEFAULT_NCU = "/opt/nvidia/nsight-compute/2025.3.1/ncu"


def output_digest(text):
    rows = re.findall(r"\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)", text)
    assert len(rows) == 2 and {r[0] for r in rows} == {"O", "LSE"}, rows
    return {label: dict(bytes=int(size), fnv1a=int(value)) for label, size, value in rows}


def fnv1a(data):
    value = 14695981039346656037
    for byte in data:
        value = ((value ^ byte) * 1099511628211) & ((1 << 64) - 1)
    return value


def validate_existing_oracle_dump(prefix, expected_command, q, expected_digest, artifact_identity):
    """CPU-only reuse gate. Never launches a process or overwrites old evidence."""
    prefix = Path(prefix)
    log_path = prefix.with_suffix(".log")
    telemetry_path = prefix.with_suffix(".telemetry.jsonl")
    assert log_path.is_file() and telemetry_path.is_file(), "Existing oracle run lacks log or telemetry"
    text = log_path.read_text()
    command_lines = [line[len("COMMAND "):] for line in text.splitlines() if line.startswith("COMMAND ")]
    assert len(command_lines) == 1 and json.loads(command_lines[0]) == expected_command, "Existing log belongs to another launch command"
    assert re.findall(r"^\[UNIFORM_DUMP\] prefix=(.*)$", text, re.M) == [str(prefix)], "Missing or mismatched completed dump marker"
    # Older runs did not save the process exit status. Their normal success
    # row is printed after the final cudaDeviceSynchronize, after the dumps.
    # Require it, both output digests and no crash/failure marker; future runs
    # additionally have an explicit completion record below.
    assert re.search(r"^\s*\[(?:--|OK)\].*TFLOPS/s\s*$", text, re.M), "No normal successful host completion row"
    assert not re.search(r"\[FAIL\]|Traceback|Segmentation fault|terminate called|illegal memory|cuda error|Failed to |error:", text, re.I), "Existing log contains a failure marker"
    digest = output_digest(text)
    assert digest == expected_digest, "Dump output differs from the passed same-shape random-input smoke gate"
    states = [json.loads(line) for line in telemetry_path.read_text().splitlines() if line.strip()]
    assert states and all("foreign" in state and not state["foreign"] for state in states), "Telemetry missing or contaminated by another GPU task"
    settling_path = prefix.with_suffix(".settling.json")
    if settling_path.exists():
        settling = json.loads(settling_path.read_text())
        assert settling["samples"] and all(not sample["apps"] for sample in settling["samples"]), "Preflight encountered another GPU process"
    launch_path = prefix.with_suffix(".launch.json")
    if launch_path.exists():
        launch = json.loads(launch_path.read_text())
        assert launch["command"] == expected_command
        assert launch["artifact_identity"] == artifact_identity, "Original launch artifact SHA differs"
    completion_path = prefix.with_suffix(".completion.json")
    assert launch_path.exists() == completion_path.exists(), "Incomplete launch/completion sidecar pair; preserve and inspect the stopped attempt"
    if completion_path.exists():
        completion = json.loads(completion_path.read_text())
        assert completion["returncode"] == 0 and completion["failure"] is None, "Prior process did not complete successfully"
        assert completion["digests"] == digest
    meta_path = Path(str(prefix) + ".meta.json")
    meta = json.loads(meta_path.read_text())
    assert {key: meta[key] for key in ("q", "k", "h", "b", "d")} == dict(q=q, k=q, h=16, b=1, d=128)
    expected_sizes = dict(V=16*q*128, SFV=16*((q+127)//128)*512, O=16*q*128*2, LSE=16*q*4)
    hashes = {"log": core.sha(log_path.read_bytes()), "telemetry": core.sha(telemetry_path.read_bytes()),
              "metadata": core.sha(meta_path.read_bytes())}
    for label, path in (("settling", settling_path), ("launch", launch_path), ("completion", completion_path)):
        if path.exists():
            hashes[label] = core.sha(path.read_bytes())
    for label, expected_bytes in expected_sizes.items():
        path = Path(str(prefix) + "." + label + ".bin")
        assert path.is_file() and path.stat().st_size == expected_bytes == meta[label.lower() + "_bytes"], "Incomplete raw export: " + label
        raw = path.read_bytes()
        hashes[label] = core.sha(raw)
        if label in ("O", "LSE"):
            assert digest[label] == dict(bytes=len(raw), fnv1a=fnv1a(raw)), "Raw output export does not match the original log digest"
    evidence = dict(status="EXISTING_DUMPS_CPU_REUSE_VALIDATED", GPU_launches=0,
                    prefix=str(prefix), artifact_identity=artifact_identity, command=expected_command,
                    normal_host_completion_verified=True, telemetry_samples=len(states), foreign_tasks=0,
                    recorded_launch_SHA_available=launch_path.exists(), recorded_exit_status_available=completion_path.exists(),
                    legacy_provenance=None if launch_path.exists() and completion_path.exists() else
                        "Historical runner lacked launch/exit sidecars; exact command, post-synchronize success row, clean telemetry, original build SHA chain and passed-smoke output digests were checked",
                    immutable_evidence_sha256=hashes, digests=digest)
    audit_path = prefix.with_suffix(".reuse.audit.json")
    if audit_path.exists():
        assert json.loads(audit_path.read_text()) == evidence, "Existing reuse audit differs; preserve and inspect the original artifacts"
    else:
        with audit_path.open("x", encoding="utf-8") as file:
            json.dump(evidence, file, indent=2)
            file.write("\n")
    return prefix, text, digest


def uniform_oracle(prefix):
    """Decode the ACTUAL quantized V/SFV export; no random-seed recreation."""
    import numpy as np
    prefix = Path(prefix)
    meta = json.loads(Path(str(prefix) + ".meta.json").read_text())
    q, k, h, d, b = [meta[x] for x in ("q", "k", "h", "d", "b")]
    assert b == 1 and d == 128 and q > 0 and k > 0
    n = (k + 127) // 128
    padded_k = n * 128
    sf_per_head = n * 512
    paths = {name: Path(str(prefix) + "." + name + ".bin") for name in ("V", "SFV", "O", "LSE")}
    expected_bytes = dict(V=h*k*d, SFV=h*sf_per_head, O=h*q*d*2, LSE=h*q*4)
    for name, path in paths.items():
        assert path.stat().st_size == expected_bytes[name] == meta[name.lower() + "_bytes"], (name, path.stat().st_size, expected_bytes[name])
    vraw = np.memmap(paths["V"], mode="r", dtype=np.uint8, shape=(h, k, d))
    sfraw = np.memmap(paths["SFV"], mode="r", dtype=np.uint8)
    out = np.memmap(paths["O"], mode="r", dtype="<f2", shape=(h, q, d))
    lse = np.memmap(paths["LSE"], mode="r", dtype="<f4", shape=(h, q))
    # E4M3 finite format: exponent 15 is finite except mantissa 7 (NaN).
    f8 = np.empty(256, dtype=np.float64)
    for bits in range(256):
        sign, exponent, mantissa = (-1 if bits & 128 else 1), (bits >> 3) & 15, bits & 7
        f8[bits] = (float("nan") if exponent == 15 and mantissa == 7 else
                    sign * math.ldexp(mantissa / 8, -6) if exponent == 0 else
                    sign * math.ldexp(1 + mantissa / 8, exponent - 7))
    sf = np.array([math.ldexp(1.0, x - 127) for x in range(255)] + [float("nan")], dtype=np.float64)
    assert f8[0x38] == 1 and f8[0x3b] == 1.375 and sf[127] == 1
    rows = np.arange(d, dtype=np.int64)
    kg = np.arange(k, dtype=np.int64) // 32
    indices = ((rows % 32) * 16 + (rows // 32) * 4)[None, :] + (kg % 4)[:, None] + (kg // 4)[:, None] * 512
    assert int(indices.max()) < sf_per_head
    summaries = []
    for head in range(h):
        values = f8[vraw[head]] * sf[sfraw[indices + head * sf_per_head]]
        assert bool(np.isfinite(values).all()), "Nonfinite quantized V/SFV in oracle input"
        expected = np.sum(values, axis=0, dtype=np.float64) * (float(meta["scale_output"]) / padded_k)
        actual = np.asarray(out[head], dtype=np.float64)
        error = np.abs(actual - expected[None, :])
        rounded = expected.astype(np.float16)
        spacing = np.maximum(np.abs(np.nextafter(rounded, np.float16(np.inf), dtype=np.float16).astype(np.float64) - rounded),
                             np.abs(rounded.astype(np.float64) - np.nextafter(rounded, np.float16(-np.inf), dtype=np.float16).astype(np.float64)))
        # Two FP16 ULPs plus a small FP32 summation allowance. Report measured
        # errors, not only a pass bit; the two implementations also require
        # exact O/LSE digest equality independently of this tolerance.
        tolerance = 2 * spacing + 5e-6
        finite = np.isfinite(actual)
        passed = finite & (error <= tolerance[None, :])
        worst = np.unravel_index(int(np.nanargmax(np.where(finite, error, np.inf))), error.shape)
        summaries.append(dict(head=head, passed=bool(passed.all()), failed_elements=int((~passed).sum()),
                              nonfinite=int((~finite).sum()), max_abs_error=float(np.nanmax(error)),
                              mean_abs_error=float(np.nanmean(error)), worst_row=int(worst[0]), worst_d=int(worst[1]),
                              worst_actual=float(actual[worst]), worst_expected=float(expected[worst[1]]),
                              worst_tolerance=float(tolerance[worst[1]])))
    lse_error = np.abs(np.asarray(lse, dtype=np.float64) - math.log(padded_k))
    lse_pass = bool(np.isfinite(lse).all() and (lse_error <= 2e-5).all())
    result = dict(status="PASS" if all(x["passed"] for x in summaries) and lse_pass else "FAIL",
                  q=q, k=k, h=h, d=d, n_kv_tiles=n, denominator=padded_k,
                  reference="FP64 sum of actual E4M3 V times actual E8M0 SFV, zero padding, scale_output/(128*N)",
                  tolerance="O: two FP16 ULPs + 5e-6; LSE: absolute 2e-5", heads=summaries,
                  LSE=dict(passed=lse_pass, expected=math.log(padded_k), max_abs_error=float(np.nanmax(lse_error))),
                  input_sha256={name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in paths.items()},
                  caveat="Uniform-P simplified algorithm; not an FA golden. Zero-filled V padding is tested by this reference, not assumed to pass.")
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--phase", choices=["smoke", "oracle", "identity", "perf", "check-dump"], required=True)
    ap.add_argument("--run", action="store_true", help="Execute the requested GPU phase now; never queue it")
    ap.add_argument("--resume-oracle", "--reuse-existing-oracle-dumps", dest="resume_oracle", action="store_true",
                    help="Oracle phase only: validate and CPU-check completed existing dumps without relaunching them; then run only missing cases")
    ap.add_argument("--build-manifest", type=Path, default=P / "softmax_bypass_build/build_manifest.json")
    ap.add_argument("--oracle-manifest", type=Path, default=P / "uniform_oracle_build/oracle_build_manifest.json")
    ap.add_argument("--publication-control-manifest", type=Path,
                    help="Reuse a completed native publication-control binary for a 3-arm keep-score-loads build")
    ap.add_argument("--out-dir", type=Path, default=P / "softmax_bypass_runs")
    ap.add_argument("--old-dir", type=Path, default=P.parent / "ldred_model_20261127")
    ap.add_argument("--ncu", default=DEFAULT_NCU)
    ap.add_argument("--cuobjdump", default="/usr/local/cuda/bin/cuobjdump")
    ap.add_argument("--dump-prefix", type=Path)
    ap.add_argument("--performance-q", type=int, nargs="+", default=[170100, 510300])
    ap.add_argument("--iterations", type=int, default=10)
    args = ap.parse_args()
    assert not args.resume_oracle or args.phase == "oracle", "--resume-oracle is restricted to the oracle phase"
    if args.phase == "check-dump":
        assert args.dump_prefix and not args.run
        result = uniform_oracle(args.dump_prefix)
        print(json.dumps(result, indent=2))
        sys.exit(0 if result["status"] == "PASS" else 1)
    plan = dict(phase=args.phase, GPU_execution_requested=args.run,
                resume_existing_oracle_dumps=args.resume_oracle,
                preflight_shapes=[127, 129, 257, 8193], heads=16, warmup_performance=10,
                busy_policy="immediate exit; no automatic waiting or retry", build_manifest=str(args.build_manifest),
                oracle_manifest=str(args.oracle_manifest), prerequisites="perf requires complete smoke, oracle and exact-module identity gates")
    if not args.run:
        print(json.dumps(plan, indent=2))
        return
    assert sys.platform.startswith("linux")
    sys.path.insert(0, str(args.old_dir))
    from run_ablation import gpu_state, process_identity, kernel_times
    audit = json.loads(args.build_manifest.read_text())
    assert audit["status"].startswith("COMPILED_ONLY_STATIC_ROLE_COUNTS_PASS"), audit["status"]
    selected_names = ["native_overlay_off", "native_publication_control", "softmax_oneadd", "softmax_bypass"]
    arms = {x["arm"]: x for x in audit["arms"] if x["arm"] in selected_names}
    if "native_publication_control" not in arms and args.publication_control_manifest:
        previous = json.loads(args.publication_control_manifest.read_text())
        assert previous["status"].startswith("COMPILED_ONLY_STATIC_ROLE_COUNTS_PASS")
        assert previous["overlay_sha256"] == audit["overlay_sha256"], "Source overlay differs; cannot reuse native publication control"
        assert previous["original_baseline_sha256"] == audit["original_baseline_sha256"]
        controls = [x for x in previous["arms"] if x["arm"] == "native_publication_control"]
        assert len(controls) == 1 and controls[0]["added_defines"] == ["-DMXFP8_COMPONENT_SAFE_PUBLICATION"]
        arms["native_publication_control"] = controls[0]
    assert set(arms) == set(selected_names), "Compile the publication-control arm before this experiment"
    for rec in arms.values():
        assert hashlib.sha256(Path(rec["executable"]).read_bytes()).hexdigest() == rec["executable_sha256"]
    out = args.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    complete = out / (args.phase + ".complete.json")
    assert not complete.exists(), "Retain prior evidence; choose another output directory for a new series"
    env = dict(os.environ, FA_OUTPUT_DIGEST="1")
    env.pop("CUDA_DISABLE_PTX_JIT", None)
    env.pop("CUDA_FORCE_PTX_JIT", None)
    env.pop("FA_UNIFORM_DUMP_PREFIX", None)
    results = []
    partial_path = out / (args.phase + ".partial.json")
    if args.resume_oracle and partial_path.exists():
        backup = out / ("oracle.partial.before_resume_" + str(time.time_ns()) + ".json")
        with backup.open("xb") as file:
            file.write(partial_path.read_bytes())

    def require_gate(name):
        file = out / (name + ".complete.json")
        assert file.exists(), f"Required {name} gate missing"
        gate = json.loads(file.read_text())
        assert gate["status"] == "PASS"
        assert gate["binary_sha256"] == {name: rec["executable_sha256"] for name, rec in arms.items()}, "Gate belongs to different binaries"

    def save(row):
        results.append(row)
        core.write_json(out / (args.phase + ".partial.json"), dict(plan=plan, results=results))
        print("RECORDED", row["key"], flush=True)

    def run(command, key, timeout, extra_env=None, artifact_identity=None):
        prefix = out / key
        assert not prefix.with_suffix(".log").exists(), "Do not overwrite a stopped attempt"
        settling_path = prefix.with_suffix(".settling.json")
        assert not settling_path.exists(), "Retain prior preflight evidence; use a fresh output directory"
        settling = []
        settling_start = time.monotonic()
        while True:
            before = gpu_state()
            settling.append(before)
            elapsed = time.monotonic() - settling_start
            core.write_json(settling_path, dict(elapsed_seconds=elapsed, samples=settling,
                                               scope="at most 3 seconds of utilization sampling lag with no GPU processes"))
            assert not before["apps"], "GPU process present; no job queued or started"
            if int(before["gpu"].split(",")[0]) <= 5:
                break
            assert elapsed < 3.0, "GPU utilization did not settle within 3 seconds; no job started"
            time.sleep(min(0.25, 3.0 - elapsed))
        child_env = dict(env, **(extra_env or {}))
        if artifact_identity is not None:
            with prefix.with_suffix(".launch.json").open("x", encoding="utf-8") as file:
                json.dump(dict(command=command, artifact_identity=artifact_identity), file, indent=2)
                file.write("\n")
        with prefix.with_suffix(".log").open("w") as log, prefix.with_suffix(".telemetry.jsonl").open("w") as telemetry:
            log.write("COMMAND " + json.dumps(command) + "\n")
            log.flush()
            proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=child_env, start_new_session=True)
            owned = {}
            ident = process_identity(proc.pid)
            if ident:
                owned[proc.pid] = ident["start_ticks"]
            start = time.monotonic()
            failure = None
            while proc.poll() is None:
                state = gpu_state(proc.pid, owned)
                telemetry.write(json.dumps(state) + "\n")
                telemetry.flush()
                if state["foreign"]:
                    failure = "foreign GPU task appeared"
                if time.monotonic() - start > timeout:
                    failure = "bounded watchdog timeout"
                if failure:
                    os.killpg(proc.pid, signal.SIGTERM)
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait()
                    break
                time.sleep(0.25)
            assert not failure, f"{key}: {failure}; stopped own process group and retained evidence"
            assert proc.returncode == 0, f"{key}: exit {proc.returncode}; inspect log, no automatic retry"
        text = prefix.with_suffix(".log").read_text()
        digest = output_digest(text)
        if artifact_identity is not None:
            with prefix.with_suffix(".completion.json").open("x", encoding="utf-8") as file:
                json.dump(dict(returncode=proc.returncode, failure=failure, digests=digest), file, indent=2)
                file.write("\n")
        return prefix, text, digest

    def command(exe, q, *, verify=False, ones=False, warm=0, iters=1):
        result = [str(exe), "--b=1", "--h=16", f"--q={q}", f"--k={q}", "--d=128", "--mask=no",
                  "--tensor_ring_buffers=1", f"--warmup_iterations={warm}", f"--iterations={iters}"]
        if verify:
            result.append("--verify")
        if ones:
            result += ["--init-style=1", "--init-style-sfq=1", "--init-style-sfk=1", "--init-style-sfv=1"]
        return result

    if args.phase == "smoke":
        # Abort at first failing small case. Native controls use ordinary FA
        # golden. Probe controls use full-one inputs, a known uniform-P O,
        # exact pair digests, then repeated random-input pair digests.
        for q in [127, 129, 257, 8193]:
            uniform_value = q / (((q + 127) // 128) * 128)
            uniform_bytes = struct.pack("<e", uniform_value) * (16 * q * 128)
            ones_expected = dict(bytes=len(uniform_bytes), fnv1a=fnv1a(uniform_bytes))
            del uniform_bytes
            native_digest = {}
            for name in selected_names[:2]:
                key = f"smoke_native_q{q}_{name}"
                _, text, digest = run(command(arms[name]["executable"], q, verify=True), key, 600)
                assert "passed_O: 1" in text and "passed_LSE: 1" in text
                native_digest[name] = digest
                save(dict(key=key, arm=name, q=q, golden=True, digests=digest))
            assert native_digest[selected_names[0]] == native_digest[selected_names[1]], "Publication control changed native output"
            for ones in [True, False]:
                by_arm = {}
                for repeat in range(2):
                    for name in selected_names[2:]:
                        key = f"smoke_probe_q{q}_{'ones' if ones else 'random'}_r{repeat}_{name}"
                        _, _, digest = run(command(arms[name]["executable"], q, ones=ones), key, 180)
                        if ones:
                            assert digest["O"] == ones_expected, "Uniform all-one O oracle failed"
                        by_arm.setdefault(name, []).append(digest)
                        save(dict(key=key, arm=name, q=q, ones=ones, repeat=repeat, digests=digest))
                all_digests = [x for values in by_arm.values() for x in values]
                assert all(x == all_digests[0] for x in all_digests), "Oneadd/bypass or repetition output mismatch"

    elif args.phase == "oracle":
        require_gate("smoke")
        # Check the CPU reference dependency before any new GPU export. A
        # missing/broken NumPy environment must never consume another launch.
        import numpy as _numpy_oracle_dependency
        oracle = json.loads(args.oracle_manifest.read_text())
        assert oracle["status"] == "HOST_EXPORT_COMPILED_ALL_DEVICE_WORDS_IDENTICAL_RUNTIME_PENDING"
        assert oracle["source_manifest_sha256"] == core.sha(args.build_manifest.read_bytes()), "Host export build came from another source manifest"
        export_arms = {x["arm"]: x for x in oracle["arms"]}
        assert set(export_arms) == set(selected_names[2:])
        smoke_path = out / "smoke.complete.json"
        smoke = json.loads(smoke_path.read_text())
        for q in [129, 257, 8193]:
            pair = {}
            for name in selected_names[2:]:
                rec = export_arms[name]
                assert rec["original_executable_sha256"] == arms[name]["executable_sha256"]
                assert rec["every_device_function_machine_words_identical"]
                assert hashlib.sha256(Path(rec["executable"]).read_bytes()).hexdigest() == rec["executable_sha256"]
                key = f"oracle_random_q{q}_{name}"
                prefix = out / key
                expected_command = command(rec["executable"], q)
                identity = dict(build_manifest_sha256=core.sha(args.build_manifest.read_bytes()),
                                oracle_manifest_sha256=core.sha(args.oracle_manifest.read_bytes()),
                                smoke_gate_sha256=core.sha(smoke_path.read_bytes()),
                                original_executable_sha256=arms[name]["executable_sha256"],
                                export_executable_sha256=rec["executable_sha256"],
                                all_device_words_identical=True)
                prior_outputs = [row["digests"] for row in smoke["results"]
                                 if row.get("arm") == name and row.get("q") == q and row.get("ones") is False]
                assert len(prior_outputs) == 2 and prior_outputs[0] == prior_outputs[1], "Passed random-input smoke pair missing"
                suffixes = (".log", ".telemetry.jsonl", ".settling.json", ".launch.json", ".completion.json",
                            ".meta.json", ".V.bin", ".SFV.bin", ".O.bin", ".LSE.bin", ".oracle.json", ".reuse.audit.json")
                existing = any(Path(str(prefix) + suffix).exists() for suffix in suffixes)
                reused = bool(existing and args.resume_oracle)
                if reused:
                    prefix, _, digest = validate_existing_oracle_dump(prefix, expected_command, q, prior_outputs[0], identity)
                else:
                    assert not existing, "Existing oracle artifacts require explicit --resume-oracle; nothing was overwritten"
                    prefix, _, digest = run(expected_command, key, 180,
                        {"FA_UNIFORM_DUMP_PREFIX": str(prefix)}, artifact_identity=identity)
                    assert digest == prior_outputs[0], "Host export output differs from the passed random-input smoke pair"
                check = uniform_oracle(prefix)
                check_path = out / (key + ".oracle.json")
                if check_path.exists():
                    previous_check = json.loads(check_path.read_text())
                    assert args.resume_oracle and previous_check["input_sha256"] == check["input_sha256"], "Prior CPU check belongs to different dumps"
                    if previous_check != check:
                        core.write_json(out / (key + ".oracle.recheck_" + str(time.time_ns()) + ".json"), check)
                else:
                    core.write_json(check_path, check)
                assert check["status"] == "PASS", f"Uniform-P reference failed: {key}"
                pair[name] = (digest, check)
                save(dict(key=key, arm=name, q=q, digests=digest, oracle_status=check["status"], reused_existing_dump=reused,
                          max_abs_O=max(x["max_abs_error"] for x in check["heads"]), max_abs_LSE=check["LSE"]["max_abs_error"]))
            assert pair[selected_names[2]][0] == pair[selected_names[3]][0]
            for field in ["V", "SFV", "O", "LSE"]:
                assert pair[selected_names[2]][1]["input_sha256"][field] == pair[selected_names[3]][1]["input_sha256"][field]

    elif args.phase == "identity":
        require_gate("smoke")
        selected_function = json.loads((args.old_dir / "binary_audit.json").read_text())["ldred32"]["function"]
        texts = {}
        for name, rec in arms.items():
            sass = subprocess.check_output([args.cuobjdump, "--dump-sass", rec["executable"]], text=True)
            functions = core.sass_sections(sass)
            assert selected_function in functions, "Regular ResidualMask specialization changed identity"
            texts[name] = b"".join(x["lo"].to_bytes(8, "little") + x["hi"].to_bytes(8, "little") for x in functions[selected_function])
        for name, rec in arms.items():
            key = f"identity_q8193_{name}"
            cmd = [args.ncu, "--clock-control", "base", "--pipeline-boost-state", "stable", "--cache-control", "none",
                   "--kernel-name-base", "demangled", "--kernel-name", "regex:Sm100FmhaFwdKernelTmaWarpspecialized",
                   "--launch-skip", "0", "--launch-count", "1", "--metrics",
                   "gpu__time_duration.sum,gpc__cycles_elapsed.avg.per_second,sm__cycles_elapsed.avg",
                   "--export", str(out / key)] + command(rec["executable"], 8193)
            prefix, _, digest = run(cmd, key, 180)
            report = prefix.with_suffix(".ncu-rep").read_bytes()
            assert report.count(texts[name]) == 1, "Expected full native function missing/duplicated in NCU module"
            for other, text in texts.items():
                if text != texts[name]:
                    assert report.count(text) == 0, "Wrong native implementation present: " + other
            save(dict(key=key, arm=name, exact_module=True, function_sha256=core.sha(texts[name]), digests=digest))

    elif args.phase == "perf":
        for gate in ["smoke", "oracle", "identity"]:
            require_gate(gate)
        assert args.iterations > 0
        for q in args.performance_q:
            for sweep, order in enumerate([selected_names, list(reversed(selected_names))]):
                for name in order:
                    key = f"perf_q{q}_s{sweep}_{name}"
                    cmd = ["nsys", "profile", "--trace=cuda", "--sample=none", "--cpuctxsw=none", "--export=sqlite",
                           "--output=" + str(out / key)] + command(arms[name]["executable"], q, warm=10, iters=args.iterations)
                    prefix, _, digest = run(cmd, key, 900)
                    times, attrs, kernel = kernel_times(prefix.with_suffix(".sqlite"), args.iterations)
                    save(dict(key=key, arm=name, q=q, h=16, sweep=sweep, ms=times, best_ms=min(times),
                              median_ms=statistics.median(times), kernel=kernel, attributes=attrs, digests=digest,
                              workload="native FA" if name.startswith("native") else "uniform-P simplified probe"))
    core.write_json(complete, dict(status="PASS", phase=args.phase, time=time.time(),
                                   binary_sha256={name: rec["executable_sha256"] for name, rec in arms.items()}, results=results))
    print("PHASE_COMPLETE", args.phase, flush=True)


if __name__ == "__main__":
    main()
