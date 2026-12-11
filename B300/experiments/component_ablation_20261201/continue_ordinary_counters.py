"""Continue the specific one-result ordinary-counter series after its 4-pass gate.

Default: plan only. --audit-only / --prepare read files on CPU, never invoke NCU,
NVML, nvidia-smi, CUDA, or another command. Only --run launches remaining work.
This is not a general resume tool: any other failed/started item is rejected.
"""

import argparse
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time


HERE = Path(__file__).resolve().parent
FIRST = "ordinary_compute_h16_q170100_native"
ORIGIN_PLAN_SHA = "adbbf4bb4480d0200cea693ed254f428a90128344c66bd562cbd7adcc710c0fd"
ORIGIN_REPORT_SHA = "ab42be3a87cc4ac2ef74d4953954fbf2232c14fbb60f5e1d1fcc21f18fbb55e2"
ORIGIN_RUNNER_SHA = "6d4e8b1f9da2bdbc9a5dfadc6a55fa2227a52ed2e27bb0284a39e3241ee9277c"
MAX_PASSES = 5


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def jobs(plan):
    result = []
    for index, q in enumerate(plan["shapes"]):
        arms = plan["arms"] if index == 0 else list(reversed(plan["arms"]))
        for pack, metrics in plan["selected_metrics"].items():
            for arm in arms:
                result.append(dict(key=f"ordinary_{pack}_h{plan['h']}_q{q}_{arm['name']}",
                                   q=q, pack=pack, metrics=metrics, arm=arm))
    return result


def command(plan, job, prefix):
    result = [plan["ncu"], "--devices", str(plan["device"]), "--clock-control", plan["clock_control"],
              "--cache-control", "none", "--kernel-name-base", "demangled", "--kernel-name",
              "regex:Sm100FmhaFwdKernelTmaWarpspecialized", "--launch-skip", "10", "--launch-count", "1",
              "--metrics", ",".join(job["metrics"]), "--export", str(prefix)]
    for flag in ("--config-file", "--disable-extra-suffixes"):
        if plan["supported_options"][flag]:
            result += [flag, "off"] if flag == "--config-file" else [flag]
    if plan["pipeline_boost_state"] != "omit":
        result += ["--pipeline-boost-state", plan["pipeline_boost_state"]]
    q = job["q"]
    return result + [job["arm"]["binary"], "--b=1", f"--h={plan['h']}", f"--q={q}", f"--k={q}",
                     "--d=128", "--mask=no", "--warmup_iterations=10", "--iterations=1"]


def verify_result(plan, job, prefix, source, core, saved=None):
    log = prefix.with_suffix(".log").read_text()
    lines = [line for line in log.splitlines() if "==PROF== Profiling" in line]
    assert len(lines) == 1 and "==PROF== Disconnected from process" in log and "==PROF== Report:" in log
    assert "==ERROR==" not in log, "Profiler error in saved evidence"
    match = re.search(r"(\d+)\s+passes?\b", lines[0])
    assert match, "Cannot determine replay count"
    passes = int(match[1])
    arm = job["arm"]
    specialization = "NoMask" if job["q"] % 256 == 0 else "ResidualMask"
    expected = arm["functions"][specialization]
    report = prefix.with_suffix(".ncu-rep").read_bytes()
    assert report.count((source / expected["file"]).read_bytes()) == 1, "Exact target text missing/duplicated"
    for other in plan["arms"]:
        alternative = other["functions"][specialization]
        if alternative["sha256"] != expected["sha256"]:
            assert report.count((source / alternative["file"]).read_bytes()) == 0, "Other arm text found"
    values, units = core.read_raw_csv(prefix.with_suffix(".csv"))
    assert specialization in values["Kernel Name"] and "VariableLength" not in values["Kernel Name"]
    for metric in job["metrics"]:
        assert metric in values and math.isfinite(float(values[metric].replace(",", ""))), metric
    telemetry = [json.loads(line) for line in prefix.with_suffix(".telemetry.jsonl").read_text().splitlines()]
    assert telemetry and all(not row["foreign"] for row in telemetry), "Foreign task in telemetry"
    record = dict(key=job["key"], q=job["q"], h=plan["h"], arm=arm["name"], pack=job["pack"], passes=passes,
                  exact_loaded_text_sha256=expected["sha256"], report_sha256=sha(report),
                  metrics={m: values[m] for m in job["metrics"]}, units={m: units[m] for m in job["metrics"]},
                  command=command(plan, job, prefix), diagnostic_duration_only=True)
    assert log.splitlines()[0] == "COMMAND " + json.dumps(record["command"]), "Recorded launch command differs"
    if saved is not None:
        assert record == saved, "Saved result differs from independent report/CSV/log validation"
    return record


def audit_origin(source, runner):
    assert sha(runner.read_bytes()) == ORIGIN_RUNNER_SHA, "Original runner changed; requires a new review"
    core = load_module(runner, "ordinary_origin_cpu_helpers")
    assert sha((source / "plan.json").read_bytes()) == ORIGIN_PLAN_SHA, "Only the explicitly reviewed original plan is resumable"
    plan = json.loads((source / "plan.json").read_text())
    started = json.loads((source / "run_started.json").read_text())
    assert started["plan_sha256"] == ORIGIN_PLAN_SHA and not (source / "complete.json").exists()
    if sys.platform.startswith("linux"):
        assert not Path(f"/proc/{started['pid']}").exists(), "Original runner PID still exists; inspect before continuing"
    scheduled = jobs(plan)
    assert len(scheduled) == 8 and scheduled[0]["key"] == FIRST and plan["max_passes"] == 4
    records = json.loads((source / "runs.json").read_text())
    assert len(records) == 1 and records[0]["key"] == FIRST and records[0]["passes"] == MAX_PASSES
    expected_files = {FIRST + suffix for suffix in (".log", ".ncu-rep", ".csv", ".telemetry.jsonl")}
    actual_files = {p.name for p in source.glob("ordinary_*")}
    assert actual_files == expected_files, "Another item has started or failed; this amendment cannot skip it"
    for arm in plan["arms"]:
        assert sha(Path(arm["binary"]).read_bytes()) == arm["sha256"]
        for function in arm["functions"].values():
            data = (source / function["file"]).read_bytes()
            assert sha(data) == function["sha256"] and len(data) == function["bytes"]
    for path, expected in ((plan["ncu"], plan["ncu_sha256"]), (plan["monitor_module"], plan["monitor_module_sha256"]),
                           (plan["query_manifest"], plan["query_manifest_sha256"])):
        assert sha(Path(path).read_bytes()) == expected, path
    for metrics in plan["selected_metrics"].values():
        core.validate_metrics(metrics)
    assert sha((source / (FIRST + ".ncu-rep")).read_bytes()) == ORIGIN_REPORT_SHA
    verify_result(plan, scheduled[0], source / FIRST, source, core, records[0])
    # In the exact pinned original script this is the immediate next statement
    # after the successfully persisted runs.json record. No other item started.
    original = runner.read_text()
    assert 'assert passes <= plan["max_passes"], "Pass budget exceeded:' in original
    files = {p.name: sha(p.read_bytes()) for p in source.iterdir() if p.is_file() and not p.name.endswith(".sass")}
    evidence = dict(status="FIRST_RESULT_VALID_ONLY_PASS_BUDGET_STOP", origin_plan_sha256=ORIGIN_PLAN_SHA,
                    origin_runner_sha256=ORIGIN_RUNNER_SHA, source_files_sha256=files,
                    reused_key=FIRST, reused_report_sha256=ORIGIN_REPORT_SHA, observed_passes=MAX_PASSES,
                    old_pass_budget=4, amended_pass_budget=MAX_PASSES,
                    remaining_keys=[job["key"] for job in scheduled[1:]],
                    stop_evidence="Pinned original code saved the independently validated record immediately before its failing 5<=4 assertion; no other attempt files exist",
                    no_NCU_query_or_import=True, no_GPU_access=True)
    return plan, records[0], scheduled[1:], evidence, core


def require_idle(state_function, path):
    assert not path.exists(), "Retain previous preflight evidence"
    began, samples = time.monotonic(), []
    while True:
        state = state_function()
        samples.append(state)
        elapsed = time.monotonic() - began
        write_json(path, dict(elapsed_seconds=elapsed, samples=samples))
        assert not state["apps"], "GPU process present; do not queue continuation"
        if int(state["gpu"].split(",")[0]) <= 5:
            return
        assert elapsed < 3, "Process-free GPU utilization did not settle within 3 seconds"
        time.sleep(min(.25, 3 - elapsed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    for mode in ("audit-only", "prepare", "run"):
        modes.add_argument("--" + mode, action="store_true")
    parser.add_argument("--source-plan-dir", type=Path, default=HERE / "ordinary_native_allhw_v1")
    parser.add_argument("--source-runner", type=Path, default=HERE / "prepare_ordinary_counter_run.py")
    parser.add_argument("--out-dir", type=Path, default=HERE / "ordinary_native_allhw_continue_v2")
    args = parser.parse_args()
    if not any((args.audit_only, args.prepare, args.run)):
        print(json.dumps(dict(status="PLAN_ONLY_NO_FILE_OR_GPU_ACCESS", reuse=FIRST, remaining_processes=7,
                              max_passes=MAX_PASSES, metrics="unchanged compute/memory packs", original_evidence="never modified",
                              commands=["--audit-only", "--prepare", "--run (only explicit GPU mode)"]), indent=2))
        return
    source, runner, out = args.source_plan_dir.resolve(), args.source_runner.resolve(), args.out_dir.resolve()
    plan, first, remaining, evidence, core = audit_origin(source, runner)
    if args.audit_only:
        print(json.dumps(evidence, indent=2))
        return
    if args.prepare:
        assert not out.exists(), "Use a new output directory; never overwrite evidence"
        out.mkdir(parents=True)
        write_json(out / "amendment.json", dict(status="AMENDED_PLAN_NO_GPU_LAUNCH", source_plan_dir=str(source),
                   source_runner=str(runner), continuation_script_sha256=sha(Path(__file__).read_bytes()),
                   evidence=evidence, reused_result=first, unchanged_plan=plan, max_passes=MAX_PASSES,
                   remaining_keys=[job["key"] for job in remaining], automatic_retry=False))
        print("PREPARED", out, "remaining=7 max_passes=5; no GPU access")
        return
    assert sys.platform.startswith("linux")
    amendment_path = out / "amendment.json"
    amendment = json.loads(amendment_path.read_text())
    assert amendment["status"] == "AMENDED_PLAN_NO_GPU_LAUNCH" and amendment["evidence"] == evidence
    assert amendment["continuation_script_sha256"] == sha(Path(__file__).read_bytes())
    assert amendment["unchanged_plan"] == plan and amendment["reused_result"] == first
    assert amendment["max_passes"] == MAX_PASSES and amendment["remaining_keys"] == [x["key"] for x in remaining]
    assert not (out / "run_started.json").exists() and not (out / "complete.json").exists(), "No automatic resume/retry of this continuation"
    module = load_module(Path(plan["monitor_module"]), "ordinary_continuation_monitor")
    require_idle(module.gpu_state, out / "preflight.json")
    write_json(out / "run_started.json", dict(pid=os.getpid(), amendment_sha256=sha(amendment_path.read_bytes())))
    env = dict(os.environ)
    env.pop("CUDA_DISABLE_PTX_JIT", None)
    env.pop("CUDA_FORCE_PTX_JIT", None)
    results = []
    for job in remaining:
        prefix = out / job["key"]
        assert not list(out.glob(job["key"] + ".*")), "Unreviewed existing attempt; stop"
        require_idle(module.gpu_state, prefix.with_suffix(".settling.json"))
        launch = command(plan, job, prefix)
        with prefix.with_suffix(".log").open("w") as log, prefix.with_suffix(".telemetry.jsonl").open("w") as telemetry:
            log.write("COMMAND " + json.dumps(launch) + "\n")
            log.flush()
            proc = subprocess.Popen(launch, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
            known, began, failure = {}, time.monotonic(), None
            identity = module.process_identity(proc.pid)
            if identity:
                known[proc.pid] = identity["start_ticks"]
            try:
                while proc.poll() is None:
                    state = module.gpu_state(proc.pid, known)
                    telemetry.write(json.dumps(state) + "\n")
                    telemetry.flush()
                    assert not state["foreign"], "Foreign GPU process appeared"
                    assert time.monotonic() - began <= plan["timeout_seconds"], "Bounded watchdog timeout"
                    time.sleep(.25)
            except BaseException:
                if proc.poll() is None:
                    try:
                        os.killpg(proc.pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    try:
                        proc.wait(timeout=10)
                    except subprocess.TimeoutExpired:
                        os.killpg(proc.pid, signal.SIGKILL)
                        proc.wait()
                raise
            assert proc.returncode == 0, f"Profiler exit {proc.returncode}; preserve evidence, no retry"
        # This is only reached in --run. Preparing/auditing never imports an
        # NCU report through the tool; the preserved first CSV is read directly.
        raw = subprocess.check_output([plan["ncu"], "--import", str(prefix.with_suffix(".ncu-rep")),
                                       "--page", "raw", "--csv", "--print-units", "base"], text=True, timeout=120)
        prefix.with_suffix(".csv").write_text(raw, encoding="utf-8")
        record = verify_result(plan, job, prefix, source, core)
        results.append(record)
        write_json(out / "runs.json", results)
        print("RECORDED", job["key"], "passes", record["passes"], flush=True)
        assert record["passes"] <= MAX_PASSES, "New pass budget exceeded; no later item skipped or run"
    write_json(out / "combined_runs.json", [first] + results)
    write_json(out / "complete.json", dict(status="ORDINARY_COUNTERS_CONTINUATION_COMPLETE", reused_processes=1,
               new_processes=len(results), combined_processes=8, amendment_sha256=sha(amendment_path.read_bytes()),
               SourceCounters=False, software_SASS_metrics=False, profiled_time_is_benchmark=False))
    print("COMPLETE reused=1 newly_run=7", flush=True)


if __name__ == "__main__":
    main()
