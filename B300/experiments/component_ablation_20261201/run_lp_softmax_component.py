"""Independent LP partial-exp/P-pack x O policy experiment. Plan-only by default.

The diagnostic arms deliberately alter probabilities. Their finite/repeat
checks are diagnostic gates, never reused as a correct-FA accuracy claim.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import statistics
import subprocess
import sys

import run_lp_guard_policy as guard
from prepare_lp_correction_patch import canonical, parse_ncu, parse_sections, encode
from prepare_recompiled_corr_policy import sha, write_json

P = Path(__file__).resolve().parent
COMPONENTS = ("keep", "exp68", "packzero32")
POLICIES = ("native", "skip", "execute")
SMOKE_PASS = "PASS_SOFTMAX_COMPONENT_ARM_SMOKE"
IDENTITY_PASS = "PASS_EXACT_SOFTMAX_COMPONENT_LOADED_IDENTITY"


def artifacts(directory):
    path = directory / "manifest.json"
    manifest = json.loads(path.read_text())
    assert manifest["status"] == "CPU_EXACT_SOFTMAX_COMPONENT_MATRIX_PASS_RUNTIME_PENDING"
    old, parents, parent_provenance = guard.artifacts(Path(manifest["source_artifacts"]))
    assert manifest["source_guard_provenance"] == parent_provenance
    assert manifest["source_patch_manifest_sha256"] == parent_provenance["patch_manifest_sha256"]
    original = Path(parents["native"]["cubin"]).read_bytes()
    assert sha(original) == manifest["full_original_cubin_sha256"]
    assert manifest["loaded_function"] == old["loaded_function"]
    assert len(manifest["variants"]) == 9
    variants = {(v["component"], v["policy"]): v for v in manifest["variants"]}
    assert set(variants) == {(s, p) for s in COMPONENTS for p in POLICIES}
    assert len({v["arm"] for v in variants.values()}) == 9
    for (component, policy), value in variants.items():
        parent = Path(parents[policy]["cubin"]).read_bytes()
        raw = Path(value["cubin"]).read_bytes()
        assert sha(raw) == value["sha256"]
        assert sha(parent) == value["source_policy_cubin_sha256"]
        assert len(raw) == len(parent) == len(original)
        changes = [i for i, (a, b) in enumerate(zip(parent, raw)) if a != b]
        assert changes == value["changed_from_policy_parent_bytes"]
        assert bool(changes) == (component != "keep")
        assert len(value["changes"]) == {"keep": 0, "exp68": 68, "packzero32": 64}[component]
        assert value["resources_identical"] and value["unchanged_non_target_instructions"]
        assert value["unchanged_control_fields"] and value["guard_bytes_identical_to_policy_parent"]
        expected_delta = ({"MUFU.EX2": -68, "NOP": 68} if component == "exp68" else {"F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C": -64, "MOV": 32, "NOP": 32} if component == "packzero32" else {})
        assert value["opcode_delta"] == expected_delta
        assert manifest["loaded_function"] in value["full_function_sha256"]
    provenance = dict(
        driver_sha256=sha(Path(__file__).read_bytes()),
        guard_driver_sha256=sha(Path(guard.__file__).read_bytes()),
        patch_manifest_sha256=sha(path.read_bytes()),
        parent_guard_provenance=parent_provenance,
        original_cubin_sha256=sha(original),
        variants={v["arm"]: v["sha256"] for v in variants.values()},
        shape_family=dict(b=1, h=40, d=128),
        shared_helper_sha256={name: sha((P / name).read_bytes()) for name in (
            "prepare_lp_correction_patch.py", "prepare_recompiled_corr_policy.py",
            "run_own_h40_opportunistic.py")},
    )
    return manifest, variants, provenance, parents


def arm_gate(path, status, value, provenance, parent_smoke):
    record = json.loads(path.read_text())
    assert record["status"] == status and record["provenance"] == provenance
    assert record["arm"] == value["arm"] and record["component"] == value["component"]
    assert record["policy"] == value["policy"] and record["sequence"] == 8193
    assert record["finite"] and record["repeat_bitwise_equal"]
    assert record["keep_matches_parent_smoke"] and record["parent_smoke_gate"] == parent_smoke
    assert record["selected_cubin_sha256"] == value["sha256"]
    if value["component"] == "keep":
        assert record["bitwise_equal_to_keep"]
    else:
        assert record["numerically_correct_FA_claim"] is False
    if status == IDENTITY_PASS:
        assert sha(Path(record["ncu_report"]).read_bytes()) == record["report_sha256"]
        assert record["selected_source_matches_expected"]
        assert record["exact_full_function_occurrences"] == 1 and record["profiler_output_matches_smoke"]
    return dict(path=str(path), sha256=sha(path.read_bytes()))


def replace_payload(host, native, selected, policy_parent, value):
    assert host.count(native) == 1, "Current-shape AOT must embed complete exact native cubin once"
    assert len(native) == len(selected) == len(policy_parent)
    assert [i for i, (a, b) in enumerate(zip(policy_parent, selected)) if a != b] == value["changed_from_policy_parent_bytes"]
    at = host.index(native)
    patched = host[:at] + selected + host[at + len(native):]
    relative = [i for i, (a, b) in enumerate(zip(native, selected)) if a != b]
    changed = [i for i, (a, b) in enumerate(zip(host, patched)) if a != b]
    assert len(host) == len(patched) and changed == [at + i for i in relative]
    return patched, changed


def worker(args):
    out = args.out_dir.resolve()
    assert not out.exists()
    out.mkdir(parents=True)
    manifest, variants, provenance, parents = artifacts(args.artifacts)
    value = variants[args.component, args.policy]
    parent_smoke = guard.gate(args.parent_smoke_gate, "PASS_PATCHED_POLICY_SMOKE", args.policy,
                              provenance["parent_guard_provenance"])
    assert not any(k.startswith(("CUTE_", "CUTLASS_", "LP_FA4", "FLASH_ATTENTION", "FA_")) for k in os.environ)
    bench = guard.load_bench(args.repo)
    options = argparse.Namespace(repo=args.repo, heads=40, seed=0, distribution="normal",
                                 arm="mxfp8_broadcast_b1", accuracy_gate=args.baseline_accuracy_gate)
    baseline_metadata = bench.metadata(options)
    import torch
    import cutlass.cute as cute
    import lp_fa4.cute.interface as interface
    baseline_metadata["installed_sources"] = bench.installed_sources()
    baseline_metadata["source_sha256"] = {k: v["sha256"] for k, v in baseline_metadata["installed_sources"].items()}
    original_gate = bench.validate_gate(options, baseline_metadata)
    record = dict(status="STARTING", phase=args.phase, arm=value["arm"], component=args.component,
                  policy=args.policy, sequence=args.sequence, provenance=provenance,
                  baseline_metadata=baseline_metadata, baseline_accuracy_gate=original_gate,
                  parent_smoke_gate=parent_smoke,
                  interpretation="exp68 removes 68/128 steady score EX2 operations and changes P/row_sum; packzero32 replaces 64 steady F2FP with 32 MOV-zero and 32 NOP, preserving row_sum but changing P. First KV and acc_scale exp remain original. Skip changes O correction. Original FA accuracy gate covers original baseline only.")
    cache = key = compiled = None
    owners = []
    try:
        torch.set_grad_enabled(False)
        torch.backends.cuda.matmul.allow_tf32 = False
        torch.backends.cudnn.allow_tf32 = False
        torch.cuda.set_device(0)
        original, meta, operands = bench.prepare(torch, options, args.sequence)
        fn = bench.callable_for("mxfp8_broadcast_b1", original, meta, operands)
        cache = interface._flash_attn_fwd.compile_cache
        assert not cache.cache
        native_output = fn().clone()
        torch.cuda.synchronize()
        assert bool(torch.isfinite(native_output).all()) and len(cache.cache) == 1
        key, compiled = next(iter(cache.cache.items()))
        original_object = out / "original_current_shape.o"
        compiled.export_to_c(object_file_path=str(original_object), function_name="lp_forward")
        host = original_object.read_bytes()
        native = Path(parents["native"]["cubin"]).read_bytes()
        policy_parent = Path(parents[args.policy]["cubin"]).read_bytes()

        def install(which, filename):
            raw = Path(which["cubin"]).read_bytes()
            patched, changed = replace_payload(host, native, raw, policy_parent, which)
            destination = out / filename
            with destination.open("xb") as stream:
                stream.write(patched)
            module = cute.runtime.load_module(str(destination), enable_tvm_ffi=True)
            owners.append(module)
            cache.cache[key] = getattr(module, "lp_forward")
            return dict(object_path=str(destination), object_sha256=sha(patched), host_changed_bytes=changed)

        keep_object = install(variants["keep", args.policy], "keep_current_shape.o")
        keep_output = fn().clone()
        torch.cuda.synchronize()
        assert set(cache.cache) == {key} and bool(torch.isfinite(keep_output).all())
        if args.policy != "skip":
            assert bool(torch.equal(keep_output, native_output)), "keep parent differs from original FA"
        keep_digest = None
        keep_matches_parent = None
        if args.sequence == 8193:
            keep_digest = guard.digest(torch, keep_output)
            expected_parent = json.loads(args.parent_smoke_gate.read_text())
            assert keep_digest == expected_parent["output_digest"], "keep AOT output differs from old policy smoke"
            keep_matches_parent = True
        selected_object = install(value, "selected_current_shape.o")
        output = fn().clone()
        torch.cuda.synchronize()
        assert set(cache.cache) == {key} and bool(torch.isfinite(output).all())
        equal_keep = bool(torch.equal(output, keep_output))
        if args.component == "keep":
            assert equal_keep
        record.update(
            finite=True, bitwise_equal_to_keep=equal_keep,
            quality_against_same_policy_keep=(bench.quality(torch, output, keep_output)
                                               if args.phase in ("smoke", "identity") else None),
            selected_cubin_sha256=value["sha256"], selected_object=selected_object,
            keep_object=keep_object, current_shape_original_object_sha256=sha(host),
            exact_original_cubin_occurrences_in_current_shape_object=1,
            cache_key_repr=repr(key), keep_output_digest=keep_digest,
            keep_matches_parent_smoke=keep_matches_parent,
            output_shape=list(output.shape), output_dtype=str(output.dtype),
            numerically_correct_FA_claim=args.component == "keep" and args.policy != "skip",
        )
        if args.phase in ("smoke", "identity"):
            repeated = fn().clone()
            torch.cuda.synchronize()
            assert set(cache.cache) == {key} and bool(torch.equal(output, repeated))
            record.update(repeat_bitwise_equal=True, output_digest=guard.digest(torch, output))
        if args.phase == "smoke":
            record["status"] = SMOKE_PASS
        else:
            for _ in range(10 if args.phase == "perf" else 0):
                output = fn()
            torch.cuda.synchronize()
            assert set(cache.cache) == {key}
            assert bool(torch.isfinite(output).all())
            count = 2 if args.phase == "perf" else 1
            record.update(status="CAPTURE_PENDING", warmup=10 if args.phase == "perf" else 0,
                          captured_forward_calls=count, setup_forwards_outside_warmup=3 + (args.phase == "identity"),
                          effective_flops=4 * 40 * args.sequence ** 2 * 128,
                          metric="NSYS per-main-kernel GPU duration only; component throughput is diagnostic")
            write_json(out / "run.json", record)
            cudart = torch.cuda.cudart()
            cudart.cudaProfilerStart()
            try:
                for _ in range(count):
                    output = fn()
                torch.cuda.synchronize()
            finally:
                cudart.cudaProfilerStop()
            assert set(cache.cache) == {key} and bool(torch.isfinite(output).all())
            if args.component == "keep":
                assert bool(torch.equal(output, keep_output))
            if args.phase == "identity":
                assert guard.digest(torch, output) == record["output_digest"]
            record.update(status="CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT", post_capture_finite=True,
                          post_capture_bitwise_equal_to_keep=bool(torch.equal(output, keep_output)))
        write_json(out / "run.json", record)
        print(json.dumps({k: record[k] for k in ("status", "arm", "sequence", "finite")}), flush=True)
    except BaseException as error:
        record.update(status="STOPPED_RETAINED_ARTIFACTS", error=repr(error))
        raise
    finally:
        if cache is not None and key is not None and compiled is not None:
            cache.cache[key] = compiled
        write_json(out / "run.json", record)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", action="store_true")
    mode.add_argument("--check-only", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--phase", choices=("smoke", "identity", "perf"), required=True)
    parser.add_argument("--component", choices=COMPONENTS, required=True)
    parser.add_argument("--policy", choices=POLICIES, required=True)
    parser.add_argument("--sequence", type=int, choices=(8193, 170100, 510300), default=8193)
    parser.add_argument("--repo", type=Path, default=guard.REPO)
    parser.add_argument("--artifacts", type=Path, default=P / "lp_softmax_components_cpu_v1")
    parser.add_argument("--baseline-accuracy-gate", type=Path, default=P / "lp_accuracy_opportunistic_v1/accuracy.json")
    parser.add_argument("--parent-smoke-gate", type=Path)
    parser.add_argument("--smoke-gate", type=Path)
    parser.add_argument("--identity-gate", type=Path)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--timeout", type=float, default=1200)
    parser.add_argument("--gap-timeout", type=float, default=60)
    parser.add_argument("--nsys", default="/usr/local/bin/nsys")
    parser.add_argument("--ncu", default=guard.NCU)
    parser.add_argument("--cuobjdump", default="/usr/local/cuda/bin/cuobjdump")
    args = parser.parse_args()
    assert (args.phase == "perf") == (args.sequence in (170100, 510300))
    assert 0 < args.timeout <= 1800 and 0 < args.gap_timeout <= 120
    if not args.run and not args.check_only:
        print(json.dumps(dict(status="PLAN_ONLY_NO_GPU", phase=args.phase, component=args.component,
            policy=args.policy, shape=[1, 40, args.sequence, 128], warmup=10 if args.phase == "perf" else 0,
            samples=2 if args.phase == "perf" else 1, diagnostic_components_change_FA_math=True,
            clock_changes=False, globaltimer=False, current_shape_full_cubin_match_required=True), indent=2))
        return
    manifest, variants, provenance, _ = artifacts(args.artifacts)
    value = variants[args.component, args.policy]
    if args.check_only:
        print(json.dumps(dict(status="PASS_CPU_SOFTMAX_COMPONENT_ARTIFACTS", GPU_launches=0,
                              arm=value["arm"], provenance=provenance), indent=2))
        return
    assert sys.platform.startswith("linux")
    args.parent_smoke_gate = (args.parent_smoke_gate or P / f"lp_guard_smoke_{args.policy}_v1/smoke.json").resolve()
    parent_smoke = guard.gate(args.parent_smoke_gate, "PASS_PATCHED_POLICY_SMOKE", args.policy,
                              provenance["parent_guard_provenance"])
    smoke_path = (args.smoke_gate or P / f"lp_softmax_component_smoke_{args.component}_{args.policy}_v1/smoke.json").resolve()
    identity_path = (args.identity_gate or P / f"lp_softmax_component_identity_{args.component}_{args.policy}_v1/identity.json").resolve()
    smoke = arm_gate(smoke_path, SMOKE_PASS, value, provenance, parent_smoke) if args.phase != "smoke" else None
    identity = arm_gate(identity_path, IDENTITY_PASS, value, provenance, parent_smoke) if args.phase == "perf" else None
    if args.worker:
        worker(args)
        return
    out = args.out_dir.resolve()
    assert not out.exists()
    out.mkdir(parents=True)
    sys.path.insert(0, str(P.parent / "ldred_model_20261127"))
    from run_own_h40_opportunistic import monitored
    env = dict(os.environ)
    for key in ("PYTHONPATH", "CUDA_FORCE_PTX_JIT", "CUDA_DISABLE_PTX_JIT"):
        env.pop(key, None)
    command = [str(args.repo / ".venv-cu13/bin/python"), "-u", str(Path(__file__).resolve()),
        "--run", "--worker", "--phase", args.phase, "--component", args.component, "--policy", args.policy,
        "--sequence", str(args.sequence), "--repo", str(args.repo), "--artifacts", str(args.artifacts.resolve()),
        "--baseline-accuracy-gate", str(args.baseline_accuracy_gate.resolve()),
        "--parent-smoke-gate", str(args.parent_smoke_gate), "--out-dir", str(out / "worker")]
    if smoke:
        command += ["--smoke-gate", str(smoke_path)]
    if identity:
        command += ["--identity-gate", str(identity_path)]
    prefix = out / "profile/capture"
    if args.phase == "perf":
        command = [args.nsys, "profile", "--trace=cuda", "--sample=none", "--cpuctxsw=none",
                   "--capture-range=cudaProfilerApi", "--capture-range-end=stop",
                   "--force-overwrite=false", "-o", str(prefix)] + command
    elif args.phase == "identity":
        command = [args.ncu, "--config-file", "off", "--clock-control", "none", "--cache-control", "none",
            "--profile-from-start", "off", "--replay-mode", "kernel", "--kernel-name-base", "demangled",
            "--kernel-name", "regex:.*FlashAttentionForwardSm100.*", "--launch-count", "1", "--metrics",
            "gpu__time_duration.sum,sm__cycles_elapsed.avg", "--export", str(prefix)] + command
    status = dict(status="STARTING", arm=value["arm"], phase=args.phase, provenance=provenance,
                  parent_smoke_gate=parent_smoke, smoke_gate=smoke, identity_gate=identity,
                  clock_control="none", pipeline_boost_state="omitted")
    write_json(out / "status.json", status)
    try:
        log, observation = monitored(command, out / "profile", env, args.gap_timeout, args.timeout)
        result = json.loads((out / "worker/run.json").read_text())
        assert result["provenance"] == provenance and result["finite"] and result["arm"] == value["arm"]
        result.update(observation=observation, run_json=str(out / "worker/run.json"),
                      run_json_sha256=sha((out / "worker/run.json").read_bytes()), log_sha256=sha(log.read_bytes()),
                      smoke_gate=smoke, identity_gate=identity, clean_best=False)
        if args.phase == "smoke":
            assert result["status"] == SMOKE_PASS and result["keep_matches_parent_smoke"]
            write_json(out / "smoke.json", result)
        elif args.phase == "identity":
            assert result["status"] == "CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT"
            report = prefix.with_suffix(".ncu-rep")
            raw = report.read_bytes()
            functions = parse_sections(subprocess.check_output([args.cuobjdump, "--dump-sass", value["cubin"]], text=True))
            assert {name: sha(encode(body)) for name, body in functions.items()} == value["full_function_sha256"]
            body = functions[manifest["loaded_function"]]
            words = encode(body)
            assert raw.count(words) == 1
            source = subprocess.check_output([args.ncu, "--config-file", "off", "--import", str(report),
                                              "--page", "source", "--print-source", "sass"], text=True)
            (out / "selected_kernel_sass.txt").write_text(source)
            actual, _ = parse_ncu(source)
            assert [canonical(x["asm"]) for x in actual] == [canonical(x["asm"]) for x in body]
            smoke_record = json.loads(smoke_path.read_text())
            assert result["output_digest"] == smoke_record["output_digest"]
            result.update(status=IDENTITY_PASS, ncu_report=str(report), report_sha256=sha(raw),
                          exact_full_function_occurrences=1, function_sha256=sha(words),
                          selected_source_matches_expected=True, profiler_output_matches_smoke=True,
                          diagnostic_timing_only=True)
            write_json(out / "identity.json", result)
        else:
            assert result["status"] == "CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT" and result["captured_forward_calls"] == 2
            database = prefix.with_suffix(".sqlite")
            with (out / "nsys_export.log").open("w") as stream:
                subprocess.run([args.nsys, "export", "--type=sqlite", "--output", str(database),
                                str(prefix.with_suffix(".nsys-rep"))], stdout=stream, stderr=subprocess.STDOUT, check=True)
            with sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True) as con:
                names = dict(con.execute("select id,value from StringIds"))
                rows = list(con.execute("select start,end,demangledName,gridX,gridY,gridZ,blockX,blockY,blockZ,staticSharedMemory,dynamicSharedMemory from CUPTI_ACTIVITY_KIND_KERNEL order by start"))
            assert len(rows) == 2 and len({row[2] for row in rows}) == 1
            assert all("FlashAttentionForwardSm100" in names[row[2]] and row[1] > row[0] for row in rows)
            assert all(tuple(row[3:]) == (148, 1, 1, 512, 1, 1, 0, 190464) for row in rows)
            times = [(row[1] - row[0]) / 1e6 for row in rows]
            assert all(math.isfinite(t) and t > 0 for t in times)
            acceptable = {"NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS", "CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES"}
            eligible = set(observation["labels"]) == acceptable and not observation.get("boundary_query_foreign", [])
            result.update(status="RECORDED_SHORT_SOFTMAX_COMPONENT_PERFORMANCE", samples_ms=times, best_ms=min(times),
                          median_ms=statistics.median(times), effective_tflops=4 * 40 * args.sequence ** 2 * 128 / (min(times) * 1e9),
                          eligible_for_observed_gap_comparison=eligible, kernel=names[rows[0][2]],
                          sqlite_sha256=sha(database.read_bytes()),
                          raw_kernel_records=[dict(start_ns=r[0], end_ns=r[1], name=names[r[2]],
                              grid=list(r[3:6]), block=list(r[6:9]), static_smem=r[9], dynamic_smem=r[10]) for r in rows])
            write_json(out / "result.json", result)
        status["status"] = result["status"]
        print(json.dumps({k: result[k] for k in ("status", "arm", "sequence")}, indent=2), flush=True)
    except BaseException as error:
        status.update(status="STOPPED_RETAINED_ARTIFACTS", error=repr(error))
        raise
    finally:
        write_json(out / "status.json", status)


if __name__ == "__main__":
    main()
