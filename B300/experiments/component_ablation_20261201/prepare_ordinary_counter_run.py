"""Prepare/query/run finite ordinary hardware-counter diagnostics.

No action is implicit: --local-plan-only is CPU-only; --query only queries NCU
metadata; --prepare only reads binaries/SASS and writes a frozen plan; --run
is the ONLY mode that launches GPU work, and must be scheduled by the owner.
No SourceCounters, source page, PM/warp sampling, or software SASS counters.
"""

import argparse
from collections import Counter
import csv
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys


COMMON = ["gpu__time_duration.sum", "sm__cycles_elapsed.avg"]
PACKS = {
    "compute": COMMON + [
        "sm__ops_path_tensor_op_utcqmma_src_fp8_dst_fp32_sparsity_off.sum",
        "sm__inst_executed_pipe_tensor.sum",
        "sm__inst_executed_pipe_tmem.sum",
        "sm__mem_tensor_reads_op_ldt.sum",
        "sm__mem_tensor_writes_op_stt.sum",
        "sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed",
        "sm__mem_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed",
        "smsp__inst_issued.sum",
        "smsp__issue_active.avg.per_cycle_active",
        "smsp__warps_eligible.avg.per_cycle_active",
        "sm__inst_executed_pipe_xu.sum",
        "sm__inst_executed_pipe_fmaheavy.sum",
        "sm__inst_executed_pipe_fmalite.sum",
    ],
    "memory": COMMON + [
        "sm__inst_executed_pipe_tma_pred_on_any.sum",
        "l1tex__tmain_requests.sum",
        "l1tex__data_pipe_lsu_wavefronts_mem_shared_cmd_read.sum",
        "l1tex__data_pipe_lsu_wavefronts_mem_shared_cmd_write.sum",
        "l1tex__data_pipe_tc_wavefronts_mem_shared_op_utccp.sum",
        "l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_a.sum",
        "l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_b_scope_2cta.sum",
        "l1tex__m_xbar2l1tex_read_bytes_mem_global_op_tma_ld.sum",
        "l1tex__m_l1tex2xbar_write_bytes_mem_global_op_tma_st.sum",
        "lts__t_bytes.sum",
        "lts__t_sector_hit_rate.pct",
        "dram__bytes.sum",
    ],
}
REQUIRED = {
    "compute": set(COMMON + ["sm__ops_path_tensor_op_utcqmma_src_fp8_dst_fp32_sparsity_off.sum",
                              "smsp__warps_eligible.avg.per_cycle_active"]),
    "memory": set(COMMON + ["dram__bytes.sum", "lts__t_bytes.sum",
                             "l1tex__data_pipe_tc_wavefronts_mem_shared_op_utccp.sum"]),
}
FORBIDDEN = ("sass", "SourceCounters", "source", "pcsamp", "warpsampling", "pmsampling",
             "thread_inst", "derived__", "memory_l1_wavefronts")
SASS_RE = re.compile(r"/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/")
KERNEL_FILTER = "regex:Sm100FmhaFwdKernelTmaWarpspecialized"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def fresh_dir(path):
    path = path.resolve()
    assert not path.exists(), f"Refusing to overwrite previous evidence: {path}"
    path.mkdir(parents=True)
    return path


def catalog(text):
    rows = list(csv.reader(io.StringIO(text)))
    idx = next(i for i, row in enumerate(rows) if any(x.lower() == "metric name" for x in row))
    header = rows[idx]
    namecol = next(i for i, x in enumerate(header) if x.lower() == "metric name")
    metadata = {"metric name", "metric type", "metric unit", "metric description", "type", "unit", "description"}
    devicecols = [i for i, x in enumerate(header) if x.lower() not in metadata]
    result = {}
    for row in rows[idx + 1:]:
        if len(row) != len(header) or not row[namecol]:
            continue
        available = not devicecols or any(row[i].strip().lower() in ("1", "yes", "true", "available") for i in devicecols)
        result[row[namecol]] = dict(available=available, fields=dict(zip(header, row)))
    assert result, "No query metrics found; inspect the retained raw catalog format"
    return result


def requested_metrics():
    return sorted(set(x for values in PACKS.values() for x in values))


def validate_metrics(metrics):
    allowed = set(requested_metrics())
    assert metrics and set(metrics) <= allowed, "Only the reviewed hardware allowlist is supported"
    assert not any(any(word.lower() in m.lower() for word in FORBIDDEN) for m in metrics)


def query_tool(command, path):
    result = subprocess.run(command, text=True, capture_output=True)
    path.write_text(result.stdout, encoding="utf-8")
    path.with_suffix(path.suffix + ".stderr").write_text(result.stderr, encoding="utf-8")
    assert result.returncode == 0, f"Metadata query failed; inspect {path} and its stderr file"
    return result.stdout


def local_plan():
    old = Path(__file__).resolve().parent.parent / "ldred_model_20261127"
    path = old / "fp8_conversion_counter_metric_catalog.csv"
    known = catalog(path.read_text(encoding="utf-8-sig"))
    evidence = []
    for metric in requested_metrics():
        base = metric.split(".", 1)[0]
        row = known.get(base)
        evidence.append(dict(metric=metric, old_base_catalog_available=bool(row and row["available"]),
                             exact_suffix_current_availability="QUERY_REQUIRED",
                             description=row["fields"].get("Metric description") if row else None))
    print(json.dumps(dict(status="LOCAL_PLAN_ONLY_NO_QUERY_NO_GPU", packs=PACKS,
                          evidence_catalog=str(path), evidence_sha256=sha(path.read_bytes()),
                          old_base_evidence=evidence, default_shapes=[170100, 510300],
                          SourceCounters=False, software_SASS_counters=False), ensure_ascii=False, indent=2))


def do_query(args):
    out = fresh_dir(args.out_dir)
    executable = shutil.which(args.ncu) or args.ncu
    assert Path(executable).is_file(), f"NCU executable not found: {args.ncu}"
    ncu = str(Path(executable).resolve())
    version = query_tool([ncu, "--version"], out / "ncu.version.txt")
    help_text = query_tool([ncu, "--help"], out / "ncu.help.txt")
    for flag in ["--query-metrics", "--query-metrics-mode", "--devices", "--csv"]:
        assert flag in help_text, f"Unsupported CLI option: {flag}"
    common = [ncu, "--query-metrics", "--devices", str(args.device), "--csv"]
    if "--config-file" in help_text:
        common += ["--config-file", "off"]
    base_command = common + ["--query-metrics-mode", "base"]
    base_text = query_tool(base_command, out / "metric_bases.csv")
    bases = catalog(base_text)
    wanted = sorted({m.split(".", 1)[0] for m in requested_metrics()})
    available_bases = [m for m in wanted if m in bases and bases[m]["available"]]
    assert available_bases, "None of the requested hardware bases is supported"
    suffix_command = common + ["--query-metrics-mode", "suffix", "--metrics", ",".join(available_bases)]
    suffix_text = query_tool(suffix_command, out / "metric_suffixes.csv")
    suffixes = catalog(suffix_text)
    available = [m for m in requested_metrics() if m in suffixes and suffixes[m]["available"]]
    missing = sorted(set(requested_metrics()) - set(available))
    result = dict(status="METADATA_QUERY_ONLY_NO_KERNEL_LAUNCH", ncu=ncu, ncu_sha256=sha(Path(ncu).read_bytes()),
                  version=version, device=args.device, base_command=base_command, suffix_command=suffix_command,
                  base_catalog_sha256=sha((out / "metric_bases.csv").read_bytes()),
                  suffix_catalog_sha256=sha((out / "metric_suffixes.csv").read_bytes()),
                  supported_options={flag: flag in help_text for flag in ["--disable-extra-suffixes", "--pipeline-boost-state", "--config-file"]},
                  available_metrics=available, missing_metrics=missing, GPU_kernel_launches=0)
    write_json(out / "availability.json", result)
    print(json.dumps(dict(status=result["status"], available=len(available), missing=missing, file=str(out / "availability.json")), indent=2))


def fa_function_words(sass, specialization, reference_residual=None):
    result = []
    for part in sass.split("Function :")[1:]:
        symbol = part.splitlines()[0].strip()
        if ("Sm100FmhaFwdMainloopTmaWarpspecializedMxfp8" not in symbol
                or specialization not in symbol or "VariableLength" in symbol):
            continue
        if specialization == "ResidualMask" and reference_residual is not None and symbol != reference_residual:
            continue
        xs = list(SASS_RE.finditer(part))
        assert xs and all(int(x[1], 16) == i * 16 for i, x in enumerate(xs))
        raw = b"".join(struct.pack("<QQ", int(x[3], 16), int(x[4], 16)) for x in xs)
        result.append((symbol, raw))
    assert len(result) == 1, f"Ambiguous or missing {specialization} FA function: {[x[0] for x in result]}"
    return result[0]


def do_prepare(args):
    assert args.query_dir and args.arm, "--prepare requires --query-dir and at least one --arm name=/binary/path"
    query = json.loads((args.query_dir / "availability.json").read_text())
    assert query["status"] == "METADATA_QUERY_ONLY_NO_KERNEL_LAUNCH"
    assert sha((args.query_dir / "metric_suffixes.csv").read_bytes()) == query["suffix_catalog_sha256"]
    assert sha(Path(query["ncu"]).read_bytes()) == query["ncu_sha256"], "NCU changed since metadata query"
    assert args.max_passes > 0 and args.timeout > 0
    if args.pipeline_boost_state != "omit":
        assert query["supported_options"]["--pipeline-boost-state"], "Current NCU lacks pipeline boost control; use --pipeline-boost-state omit consistently"
    packs = args.packs.split(",")
    assert len(set(packs)) == len(packs) and set(packs) <= PACKS.keys()
    available = set(query["available_metrics"])
    selected, missing = {}, {}
    for pack in packs:
        selected[pack] = [m for m in PACKS[pack] if m in available]
        missing[pack] = [m for m in PACKS[pack] if m not in available]
        assert REQUIRED[pack] <= set(selected[pack]), f"Missing essential counters in {pack}: {REQUIRED[pack] - set(selected[pack])}"
        validate_metrics(selected[pack])
    out = fresh_dir(args.out_dir)
    shapes = [int(x) for x in args.shapes.split(",")]
    assert shapes and all(q > 0 for q in shapes) and len(set(shapes)) == len(shapes)
    assert args.h > 0
    reference = json.loads(args.reference_audit.read_text(encoding="utf-8"))["ldred32"]["function"]
    assert "ResidualMask" in reference and "VariableLength" not in reference
    arms = []
    for assignment in args.arm:
        name, path = assignment.split("=", 1)
        assert re.fullmatch(r"[a-zA-Z0-9_]+", name), name
        assert name not in {x["name"] for x in arms}, name
        binary = Path(path).resolve()
        raw = binary.read_bytes()
        sass = subprocess.check_output([args.cuobjdump, "--dump-sass", str(binary)], text=True)
        (out / (name + ".all.sass")).write_text(sass, encoding="utf-8")
        codes = {}
        for specialization in sorted({"NoMask" if q % 256 == 0 else "ResidualMask" for q in shapes}):
            symbol, words = fa_function_words(sass, specialization, reference)
            assert raw.count(words) == 1, "Expected native text does not occur uniquely in executable"
            filename = name + "." + specialization + ".text.bin"
            (out / filename).write_bytes(words)
            codes[specialization] = dict(symbol=symbol, file=filename, sha256=sha(words), bytes=len(words))
        arms.append(dict(name=name, binary=str(binary), sha256=sha(raw), functions=codes))
    monitor = args.monitor_module.resolve()
    assert monitor.is_file(), monitor
    plan = dict(status="PREPARED_NO_GPU_LAUNCH", ncu=query["ncu"], ncu_sha256=query["ncu_sha256"],
                query_manifest=str((args.query_dir / "availability.json").resolve()),
                query_manifest_sha256=sha((args.query_dir / "availability.json").read_bytes()),
                exact_residual_reference_symbol=reference,
                selected_metrics=selected, unavailable_metrics=missing, arms=arms, shapes=shapes, h=args.h,
                device=query["device"], warmups=10, profile_launch_count=1, iterations=1,
                supported_options=query["supported_options"], clock_control=args.clock_control,
                pipeline_boost_state=args.pipeline_boost_state, cache_control="none",
                max_passes=args.max_passes, timeout_seconds=args.timeout,
                monitor_module=str(monitor), monitor_module_sha256=sha(monitor.read_bytes()),
                SourceCounters=False, software_SASS_metrics=False, profiled_time_is_benchmark=False,
                scheduled_processes=len(arms) * len(shapes) * len(packs), no_automatic_retry=True)
    write_json(out / "plan.json", plan)
    print(json.dumps(dict(status=plan["status"], output=str(out), processes=plan["scheduled_processes"],
                          unavailable_metrics=missing, estimated_passes="NOT_ASSUMED; inspect first native run"), indent=2))


def read_raw_csv(path):
    rows = list(csv.reader(path.open(encoding="utf-8-sig")))
    idx = next(i for i, row in enumerate(rows) if "Kernel Name" in row)
    header, units = rows[idx], rows[idx + 1]
    data = [row for row in rows[idx + 2:] if len(row) == len(header) and row[0].strip()]
    assert len(data) == 1, f"Expected exactly one profiled launch: {len(data)}"
    return dict(zip(header, data[0])), dict(zip(header, units))


def do_run(args):
    assert args.plan_dir, "--run requires --plan-dir from --prepare"
    out = args.plan_dir.resolve()
    plan = json.loads((out / "plan.json").read_text())
    assert plan["status"] == "PREPARED_NO_GPU_LAUNCH"
    assert not (out / "run_started.json").exists(), "Prior attempt exists: inspect it, never silently restart"
    assert sha(Path(plan["ncu"]).read_bytes()) == plan["ncu_sha256"]
    assert sha(Path(plan["monitor_module"]).read_bytes()) == plan["monitor_module_sha256"]
    assert sha(Path(plan["query_manifest"]).read_bytes()) == plan["query_manifest_sha256"]
    for arm in plan["arms"]:
        assert sha(Path(arm["binary"]).read_bytes()) == arm["sha256"]
        for code in arm["functions"].values():
            assert sha((out / code["file"]).read_bytes()) == code["sha256"]
    spec = importlib.util.spec_from_file_location("ordinary_counter_monitor", plan["monitor_module"])
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert hasattr(module, "monitored_run")
    env = dict(os.environ)
    env.pop("CUDA_DISABLE_PTX_JIT", None)
    env.pop("CUDA_FORCE_PTX_JIT", None)
    write_json(out / "run_started.json", dict(pid=os.getpid(), plan_sha256=sha((out / "plan.json").read_bytes())))
    results = []
    for shape_index, q in enumerate(plan["shapes"]):
        # Alternate order across shapes without repeating the profiling work.
        arms = plan["arms"] if shape_index == 0 else list(reversed(plan["arms"]))
        for pack, metrics in plan["selected_metrics"].items():
            validate_metrics(metrics)
            for arm in arms:
                key = f"ordinary_{pack}_h{plan['h']}_q{q}_{arm['name']}"
                prefix = out / key
                assert not prefix.with_suffix(".log").exists() and not prefix.with_suffix(".ncu-rep").exists()
                command = [plan["ncu"], "--devices", str(plan["device"]), "--clock-control", plan["clock_control"],
                           "--cache-control", "none", "--kernel-name-base", "demangled", "--kernel-name", KERNEL_FILTER,
                           "--launch-skip", "10", "--launch-count", "1", "--metrics", ",".join(metrics),
                           "--export", str(prefix)]
                if plan["supported_options"]["--config-file"]:
                    command += ["--config-file", "off"]
                if plan["supported_options"]["--disable-extra-suffixes"]:
                    command += ["--disable-extra-suffixes"]
                if plan["pipeline_boost_state"] != "omit":
                    assert plan["supported_options"]["--pipeline-boost-state"], "Requested boost control is unsupported"
                    command += ["--pipeline-boost-state", plan["pipeline_boost_state"]]
                command += [arm["binary"], "--b=1", f"--h={plan['h']}", f"--q={q}", f"--k={q}", "--d=128",
                            "--mask=no", "--warmup_iterations=10", "--iterations=1"]
                assert module.monitored_run(command, prefix, env, plan["timeout_seconds"]), "Foreign GPU work/timeout: retain evidence and stop"
                log = prefix.with_suffix(".log").read_text()
                profiled = [line for line in log.splitlines() if "==PROF== Profiling" in line]
                assert len(profiled) == 1, profiled
                pass_match = re.search(r"(\d+)\s+passes?\b", profiled[0])
                assert pass_match, "Cannot determine replay passes; retain first run and inspect"
                passes = int(pass_match[1])
                report = prefix.with_suffix(".ncu-rep").read_bytes()
                specialization = "NoMask" if q % 256 == 0 else "ResidualMask"
                expected = arm["functions"][specialization]
                words = (out / expected["file"]).read_bytes()
                assert report.count(words) == 1, "Exact expected native machine text missing/duplicated"
                for opposite in plan["arms"]:
                    alternative = opposite["functions"][specialization]
                    if alternative["sha256"] != expected["sha256"]:
                        assert report.count((out / alternative["file"]).read_bytes()) == 0, "Different arm's machine text found"
                raw = subprocess.check_output([plan["ncu"], "--import", str(prefix.with_suffix(".ncu-rep")),
                                               "--page", "raw", "--csv", "--print-units", "base"], text=True)
                prefix.with_suffix(".csv").write_text(raw, encoding="utf-8")
                values, units = read_raw_csv(prefix.with_suffix(".csv"))
                assert specialization in values["Kernel Name"]
                for metric in metrics:
                    assert metric in values and values[metric].strip().lower() not in ("", "no data", "n/a", "nan"), metric
                record = dict(key=key, q=q, h=plan["h"], arm=arm["name"], pack=pack, passes=passes,
                              exact_loaded_text_sha256=expected["sha256"], report_sha256=sha(report),
                              metrics={m: values[m] for m in metrics}, units={m: units[m] for m in metrics},
                              command=command, diagnostic_duration_only=True)
                results.append(record)
                write_json(out / "runs.json", results)
                print("RECORDED", key, "passes", passes, flush=True)
                assert passes <= plan["max_passes"], "Pass budget exceeded: stop after first evidence; narrow metrics before a new plan"
    write_json(out / "complete.json", dict(status="ORDINARY_COUNTERS_COMPLETE", processes=len(results),
                                           SourceCounters=False, software_SASS_metrics=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    for name in ("local-plan-only", "query", "prepare", "run"):
        mode.add_argument("--" + name, action="store_true")
    parser.add_argument("--ncu", default="ncu")
    parser.add_argument("--device", type=int, default=0)
    parser.add_argument("--out-dir", type=Path, default=Path("ordinary_counter_query"))
    parser.add_argument("--query-dir", type=Path)
    parser.add_argument("--plan-dir", type=Path)
    parser.add_argument("--arm", action="append")
    parser.add_argument("--packs", default="compute,memory")
    parser.add_argument("--shapes", default="170100,510300")
    parser.add_argument("--h", type=int, default=16)
    parser.add_argument("--clock-control", choices=["base", "none"], default="base")
    parser.add_argument("--pipeline-boost-state", choices=["stable", "omit"], default="omit")
    parser.add_argument("--max-passes", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=1200)
    parser.add_argument("--cuobjdump", default="/usr/local/cuda/bin/cuobjdump")
    parser.add_argument("--monitor-module", type=Path, default=Path(__file__).resolve().parent.parent / "ldred_model_20261127/run_ablation.py")
    parser.add_argument("--reference-audit", type=Path, default=Path(__file__).resolve().parent.parent / "ldred_model_20261127/binary_audit.json")
    args = parser.parse_args()
    if args.local_plan_only:
        local_plan()
    elif args.query:
        do_query(args)
    elif args.prepare:
        do_prepare(args)
    else:
        do_run(args)


if __name__ == "__main__":
    main()
