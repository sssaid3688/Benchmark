"""Prepare/compile isolated constant-P softmax controls; never run GPU code.

CPU audit: python3 prepare_softmax_bypass.py --local-plan-only
On B300:  python3 prepare_softmax_bypass.py --compile [--keep-score-loads]
Optional: --include-publication-control also builds native arithmetic with
the same additional SFP proxy fence and stats completion waits as the probes.
Requires the adjacent prepare_allhw_exp.py, whose audited build helpers are reused.
"""

import argparse
from collections import Counter
import difflib
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys

import prepare_allhw_exp as core


HEADER = "collective/sm100_fmha_fwd_mainloop_mxfp8_n128_pvmx.hpp"
MODE = "MXFP8_COMPONENT_SOFTMAX_MODE"
SAFE = "MXFP8_COMPONENT_SAFE_PUBLICATION"
KEEP = "MXFP8_COMPONENT_KEEP_S_LOAD"
STEP_START = "  template<bool need_apply_mask, class Stage, class BlkCoord, class CoordTensor, class ProblemShape>\n"
OUTER_START = "  template<class Stage, class BlkCoord, class ProblemShape>\n  CUTLASS_DEVICE auto\n  softmax(\n"
LAYOUT_END = "    Tensor tTMEM_STOREcS = thr_tmem_store.partition_S(tScS_P);\n"
STATS_STORE = "        copy(tiled_tmem_storev, tTMEM_STOREVrS, tTMEM_STOREVtS);"

GUARDS = r'''
// Isolated component experiment. No macro => original implementation.
#if defined(MXFP8_COMPONENT_SOFTMAX_MODE)
#if MXFP8_COMPONENT_SOFTMAX_MODE != 1 && MXFP8_COMPONENT_SOFTMAX_MODE != 2
#error "component mode must be 1 (oneadd) or 2 (constant-P bypass)"
#endif
#if !defined(MXFP8_COMPONENT_SAFE_PUBLICATION)
#error "component probes require the common explicit publication waits"
#endif
#if !defined(MXFP8_2SM_N128SINGLE) || !defined(MXFP8_PSTATIC) || MXFP8_PSTATIC_EXP != 0
#error "component overlay is audited only for N128SINGLE and P SF exponent zero"
#endif
#if defined(MXFP8_2SM_DECOUPLE_PERF) || defined(MXFP8_E2OFFLOAD) || defined(MXFP8_SM12)
#error "component overlay excludes alternate pipeline protocols"
#endif
#endif
'''

PROBE_BODY = r'''
#if defined(MXFP8_COMPONENT_SOFTMAX_MODE)
    // P is E4M3 1.0 with SF=1. This is a uniform-P probe, not FA.
    static_assert(std::is_same<Element, cutlass::float_e4m3_t>::value,
                  "constant P encoding requires E4M3");
    volatile float* component_exch =
        reinterpret_cast<volatile float*>(storage.smem_softmax_exch.data());

    pipeline_s.consumer_wait(pipeline_s_consumer_state);
#if defined(MXFP8_COMPONENT_KEEP_S_LOAD)
    // Keep every data result live through a real integer consumer below.
    // A copy whose entire result is unused survived in PTX but was removed
    // completely by ptxas in the preserved keep-score v1 failure.
    Tensor component_scores = make_tensor<ElementQK>(shape(tTMEM_LOADcS));
    copy(tiled_tmem_load, tTMEM_LOADtS, component_scores);
    static_assert(decltype(size(component_scores))::value == 64,
                  "keep-score control must consume all 64 FP32 results");
#endif
    cutlass::arch::fence_view_async_tmem_load();
    cutlass::arch::NamedBarrier::arrive_and_wait(256, 2u);

    // Preserve every order_s handoff and the original shared publish/read.
    // Volatile avoids DCE after replacing all numerical max dependencies.
    if (is_g0) {
      order_s.wait();
      component_exch[thread_idx] = 0.0f;
      order_s.arrive();
      chain_w = 0.0f;
    } else if (chain_first) {
      order_s.wait();
      chain_w = component_exch[thread_idx];
      order_s.arrive();
    }
    row_max = 0.0f;

    if (is_g0) {
      Tensor component_stats = make_tensor<ElementQK>(shape(tTMEM_STOREVcS));
      component_stats(kIdxOldRowMax) = 0.0f;
      component_stats(kIdxNewRowMax) = 0.0f;
      copy(tiled_tmem_storev, component_stats, tTMEM_STOREVtS);
      // Common conservative publication rule: complete TMEM writes before
      // making stats visible to the independent correction warpgroup.
      cutlass::arch::fence_view_async_tmem_store();
      pipeline_c.producer_commit(pipeline_c_producer_state);
      ++pipeline_c_producer_state;
    }

    Tensor component_p = make_tensor<uint32_t>(shape(tTMEM_STOREcS));
    static_assert(decltype(size(component_p))::value == 16,
                  "one group writes 64 E4M3 values = 16 packed words");
    CUTLASS_PRAGMA_UNROLL
    for (int i = 0; i < size(component_p); ++i) {
#if defined(MXFP8_COMPONENT_KEEP_S_LOAD)
      // All four FP32 bit patterns reach the actual packed P destination.
      // The host passes runtime mask=0, so P stays bit-exact E4M3 1.0 even
      // for Inf/NaN score bits. Kernel Params is not constexpr to ptxas.
      // This is a real 3-instruction PTX consumer, never an empty asm sink.
      uint32_t component_fold;
      asm volatile("{ // COMPONENT_KEEP64_PWORD\n\t"
                   ".reg .b32 component_tmp;\n\t"
                   "lop3.b32 component_tmp, %1, %2, %3, 0x96;\n\t"
                   "xor.b32 component_tmp, component_tmp, %4;\n\t"
                   "lop3.b32 %0, component_tmp, %5, 0x38383838, 0xea;\n\t}"
                   : "=r"(component_fold)
                   : "r"(__float_as_uint(component_scores(4*i))),
                     "r"(__float_as_uint(component_scores(4*i+1))),
                     "r"(__float_as_uint(component_scores(4*i+2))),
                     "r"(__float_as_uint(component_scores(4*i+3))),
                     "r"(params.component_score_keep_mask));
      component_p(i) = component_fold;
#else
      component_p(i) = 0x38383838u;
#endif
    }
    copy(tiled_tmem_store, component_p, tTMEM_STOREtS_x4);
    cutlass::arch::fence_view_async_tmem_store();
    pipeline_s.consumer_release(pipeline_s_consumer_state);
    ++pipeline_s_consumer_state;

#if MXFP8_COMPONENT_SOFTMAX_MODE == 1
    // One loop-carried add per KV, after P release like native row_sum.
    // Every iteration feeds the next; final row_sum reaches O/LSE in HBM.
    // volatile protects PTX emission; SASS loop placement remains a gate.
    asm volatile("// COMPONENT_ONEADD_KV\n\t"
                 "add.rn.f32 %0, %0, 0f42800000;"
                 : "+f"(row_sum));
#endif

    if (!is_g0 && !chain_first) {
      order_s.wait();
      chain_w = component_exch[thread_idx];
      order_s.arrive();
    }
    if (is_g0) {
      pipeline_c.producer_acquire(pipeline_c_producer_state);
    }

    if (final_call) {
      // Do not recompute sbuf after state++: these views still refer to the
      // final QK/P slot, ((N-1)&1)*128, as required by correction tail.
      cutlass::arch::NamedBarrier::arrive_and_wait(256, 2u);
      smem_sm_exch[stage][thread_idx] = row_sum;
      cutlass::arch::NamedBarrier::arrive_and_wait(256, 1u);
      row_sum += smem_sm_exch[stage ^ 1][thread_idx];
      pipeline_s.consumer_wait(pipeline_s_consumer_state);
      if (is_g0) {
        Tensor component_final_stats = make_tensor<ElementQK>(shape(tTMEM_STOREVcS));
        component_final_stats(kIdxFinalRowMax) = row_max;
        component_final_stats(kIdxFinalRowSum) = row_sum;
        copy(tiled_tmem_storev, component_final_stats, tTMEM_STOREVtS);
        cutlass::arch::fence_view_async_tmem_store();
      }
    }
#else
'''

OLD_INIT = """    ElementQK row_max = -INFINITY;
    ElementQK row_sum = 0;
    ElementQK chain_w = -INFINITY;   // [M3-3] g0's true chain register (w_k)
"""
NEW_INIT = r'''#if defined(MXFP8_COMPONENT_SOFTMAX_MODE)
    ElementQK row_max = 0.0f;
    ElementQK chain_w = 0.0f;
#if MXFP8_COMPONENT_SOFTMAX_MODE == 1
    ElementQK row_sum = 0.0f;
#else
    // Same final denominator as N loop-carried adds. Use the exact two
    // loop trip counts, including the padded residual tile.
    int component_trip_count = mask_tile_count +
        Mask{}.get_masked_trip_count(blk_coord, TileShape{}, problem_shape);
    ElementQK row_sum = float(component_trip_count) * 64.0f;
#endif
#else
''' + OLD_INIT + "#endif\n"


def replace_once(text, old, new):
    assert text.count(old) == 1, ("anchor count", text.count(old), old[:100])
    return text.replace(old, new, 1)


def overlay(original):
    core.audit_mainloop(original)
    start = original.index(STEP_START)
    end = original.index(OUTER_START, start)
    step = original[start:end]
    assert step.endswith("  }\n\n")
    # Native+publication-control is optional, and the same waits are explicit
    # in the simplified body. Macro-off source remains device-word identical.
    native_stats_copies = re.findall(r"(?m)^([ ]+)copy\(tiled_tmem_storev, tTMEM_STOREVrS, tTMEM_STOREVtS\);$", step)
    assert len(native_stats_copies) == 2
    step = re.sub(
        r"(?m)^([ ]+)copy\(tiled_tmem_storev, tTMEM_STOREVrS, tTMEM_STOREVtS\);$",
        lambda m: m[0] + "\n#if defined(" + SAFE + ")\n" + m[1]
        + "cutlass::arch::fence_view_async_tmem_store();\n#endif", step)
    step = replace_once(step, LAYOUT_END, LAYOUT_END + PROBE_BODY)
    step = step[:-5] + "#endif  // MXFP8_COMPONENT_SOFTMAX_MODE\n  }\n\n"
    changed = original[:start] + step + original[end:]
    changed = replace_once(changed, "#pragma once\n", "#pragma once\n" + GUARDS)
    # The common keep-score consumer uses an actual runtime kernel Params
    # word, initialized by the host. This adds no SMEM/global allocation and
    # is absent from all original no-keep controls and production builds.
    changed = replace_once(changed, "    float scale_output;\n  };", """    float scale_output;
#if defined(MXFP8_COMPONENT_KEEP_S_LOAD)
    uint32_t component_score_keep_mask;
#endif
  };""")
    changed = replace_once(changed, "        args.scale_v * args.inv_scale_o\n    };", """        args.scale_v * args.inv_scale_o
#if defined(MXFP8_COMPONENT_KEEP_S_LOAD)
        , uint32_t(0)  // Runtime Params word; the device compiler cannot fold it.
#endif
    };""")
    changed = replace_once(changed, OLD_INIT, NEW_INIT)
    # Match this fragment only inside softmax(), after its once-per-Q-tile
    # SFP fill and before the initial PipelineC acquire.
    outer_start = changed.index(OUTER_START)
    outer_end = changed.index("\n#ifdef MXFP8_SM12\n", outer_start)
    outer = changed[outer_start:outer_end]
    anchor = """#endif

#ifndef MXFP8_2SM_DECOUPLE_PERF
    if (is_g0) {
      pipeline_c.producer_acquire(pipeline_c_producer_state);
    }
#endif

    // chain_first:"""
    replacement = """#endif
#if defined(MXFP8_COMPONENT_SAFE_PUBLICATION)
    // All SFP writers publish generic shared stores to the async proxy.
    // The existing 256-thread score barrier joins both writer groups.
    cutlass::arch::fence_view_async_shared();
#endif

#ifndef MXFP8_2SM_DECOUPLE_PERF
    if (is_g0) {
      pipeline_c.producer_acquire(pipeline_c_producer_state);
    }
#endif

    // chain_first:"""
    outer = replace_once(outer, anchor, replacement)
    changed = changed[:outer_start] + outer + changed[outer_end:]
    # All code after softmax() (including correction/epilogue) and before the
    # softmax_step template remains identical except the global macro guard.
    old_after = original[original.index("\n#ifdef MXFP8_SM12\n", end):]
    new_after = changed[changed.index("\n#ifdef MXFP8_SM12\n", changed.index(OUTER_START)):]
    assert old_after == new_after
    return changed


def protocol_model(n):
    assert n > 0
    # Model the control-flow structure, including final_call and outer tail.
    c = Counter(S_wait=0, S_release=0, C_commit=0, C_acquire=1,
                order_g0=0, order_g1=0, barrier2=0, barrier1=0)
    for k in range(n):
        c.update(S_wait=1, S_release=1, C_commit=1, C_acquire=1,
                 order_g0=1, order_g1=1, barrier2=1)
        if k == n - 1:
            c.update(S_wait=1, barrier2=1, barrier1=1)
    c.update(C_commit=1, C_acquire=1, S_release=2, S_wait=1)
    assert c["S_wait"] == c["S_release"] == n + 2
    assert c["C_commit"] == n + 1 and c["C_acquire"] == n + 2
    assert c["order_g0"] == c["order_g1"] == n
    return dict(c)


def role_counts(xs):
    ops = Counter(re.sub(r"^@!?\w+\s+", "", x["asm"]).split()[0] for x in xs)
    return dict(
        QK_MMA=sum("UTCQMMA" in x["asm"] and " gdesc[" in x["asm"].split(",", 1)[0] for x in xs),
        PV_MMA=sum("UTCQMMA" in x["asm"] and " tmem[" in x["asm"].split(",", 1)[0] for x in xs),
        scale_UTCCP=sum(v for k, v in ops.items() if k.startswith("UTCCP")),
        TMA_load=sum(v for k, v in ops.items() if k.startswith("UTMALDG")),
        TMA_output_store=sum(v for k, v in ops.items() if k.startswith("UTMASTG")),
        all_MMA=sum(v for k, v in ops.items() if "MMA" in k),
        LDRED=sum(v for k, v in ops.items() if k.startswith("LDTM.STAT") and ".MAX" in k),
        P_or_O_STTM_x16=sum(v for k, v in ops.items() if k.startswith("STTM") and ".x16" in k),
    )


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    modes = ap.add_mutually_exclusive_group(required=True)
    modes.add_argument("--local-plan-only", action="store_true")
    modes.add_argument("--compile", action="store_true")
    ap.add_argument("--repo", type=Path, default=Path("/workspace/oyhj/Bench/Benchmark_b300_ldred_model"))
    ap.add_argument("--build-dir", type=Path, default=Path("/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8"))
    ap.add_argument("--target", default="b300_fa_ldred32")
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/b300_fa_softmax_bypass_20261201"))
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "softmax_bypass_build")
    ap.add_argument("--nvcc", default="/usr/local/cuda/bin/nvcc")
    ap.add_argument("--cuobjdump", default="/usr/local/cuda/bin/cuobjdump")
    ap.add_argument("--keep-score-loads", action="store_true", help="Keep the same full 64-score LD.RED reads in BOTH probes")
    ap.add_argument("--include-publication-control", action="store_true", help="Also compile full native arithmetic with the common extra publication fences")
    args = ap.parse_args()
    model = {str(n): protocol_model(n) for n in (1, 2, 3, 65, 1329, 3987)}
    if args.local_plan_only:
        fa = Path(__file__).resolve().parent.parent
        source = fa / "smem_cycles_20261128/sm100_fmha_fwd_mainloop_mxfp8_n128_pvmx.hpp"
        original = source.read_text(encoding="utf-8")
        patched = overlay(original)
        flags = json.loads((fa / "ldred_model_20261127/whole_kernel_build_provenance.json").read_text(encoding="utf-8"))["flags"]
        core.audit_flags(flags)
        print(json.dumps(dict(status="CPU_OVERLAY_AND_PROTOCOL_AUDIT_PASS", source_sha256=core.sha(original.encode()),
                              overlay_sha256=core.sha(patched.encode()), overlay_line_count=len(patched.splitlines()),
                              protocol=model, constant_P=dict(e4m3_byte="0x38", value=1, packed="0x38383838", SF=1),
                              oneadd="row_sum += 64 per KV; loop carried, final HBM output dependency",
                              bypass="row_sum = 64*(unmasked+masked trip count), once before loops",
                              score_loads="retained in both" if args.keep_score_loads else "removed in both",
                              compilation="NOT_RUN", GPU_launches=0, deadlock_and_runtime_validation="PENDING"), indent=2))
        return

    assert sys.platform.startswith("linux")
    repo, build, work, out = [p.resolve() for p in (args.repo, args.build_dir, args.work_dir, args.out_dir)]
    source = repo / "B300/b200_blackwell_fmha_mxfp8"
    targetdir = build / "CMakeFiles" / (args.target + ".dir")
    flags_path = targetdir / "flags.make"
    flags_raw = flags_path.read_bytes()
    assert core.sha(flags_raw) == core.NATIVE_FLAGS_HASH
    flags = flags_raw.decode()
    defines, _ = core.audit_flags(flags)
    cuda_flags = core.get_flags(flags, "CUDA_FLAGS")
    includes = core.get_flags(flags, "CUDA_INCLUDES")
    custom = re.findall(r"^# Custom flags: .*b200_blackwell_fmha\.cu\.o_FLAGS = (.*)$", flags, re.M)
    assert len(custom) == 1
    custom = shlex.split(custom[0])
    assert custom == ["--use_fast_math", "-lineinfo", "-ftemplate-backtrace-limit=0"]
    assert not work.exists() and not out.exists(), "Preserve existing records; use new work/out directories"
    assert not work.is_relative_to(source) and not out.is_relative_to(source)
    work.mkdir(parents=True)
    out.mkdir(parents=True)
    copied = {}
    for src in sorted(source.rglob("*")):
        if src.is_file() and src.suffix in core.CODE_SUFFIXES:
            relative = src.relative_to(source)
            dst = work / "src" / relative
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
            copied[str(relative)] = core.sha(src.read_bytes())
    target_header = work / "src" / HEADER
    old = target_header.read_text(encoding="utf-8")
    new = overlay(old)
    target_header.write_text(new, encoding="utf-8")
    (out / "softmax_source_overlay.diff").write_text("".join(difflib.unified_diff(
        old.splitlines(True), new.splitlines(True), fromfile=HEADER, tofile="isolated/" + HEADER)), encoding="utf-8")
    (out / "baseline.flags.make").write_bytes(flags_raw)
    # Reuse the exact include ordering, redirecting only the private source root.
    isolated_includes = []
    rsp_records = []
    i = 0
    while i < len(includes):
        if includes[i] == "--options-file":
            original_rsp = (build / includes[i + 1]).resolve()
            tokens = shlex.split(original_rsp.read_text())
            assert not any(t.startswith("@") or t == "--options-file" for t in tokens)
            dst = work / f"includes_{len(rsp_records)}.rsp"
            dst.write_text(shlex.join([x.replace(str(source), str(work / "src")) for x in tokens]) + "\n")
            rsp_records.append(dict(original=str(original_rsp), original_sha256=core.sha(original_rsp.read_bytes()),
                                    isolated=str(dst), isolated_sha256=core.sha(dst.read_bytes())))
            isolated_includes += ["--options-file", str(dst)]
            i += 2
        else:
            isolated_includes.append(includes[i].replace(str(source), str(work / "src")))
            i += 1
    linkpath = targetdir / "link.txt"
    link = shlex.split(linkpath.read_text())
    object_rsp = targetdir / "objects1.rsp"
    assert shlex.split(object_rsp.read_text()) == [f"CMakeFiles/{args.target}.dir/b200_blackwell_fmha.cu.o"]
    response_arg = "@" + str(object_rsp.relative_to(build))
    assert link.count(response_arg) == link.count("-o") == 1
    assert link[link.index("-o") + 1] == args.target
    baseline = build / args.target
    manifest = dict(status="COMPILE_ONLY_IN_PROGRESS", GPU_launches=0, golden="NOT_APPLICABLE_FA_ALGORITHM_REPLACED",
                    runtime_oracle="PENDING; compare oneadd/bypass bitwise and uniform-P reference", protocol_model=model,
                    repo=str(repo), parent_commit=subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip(),
                    original_baseline_sha256=core.sha(baseline.read_bytes()), copied_sources_sha256=copied,
                    active_mainloop=HEADER, overlay_sha256=core.sha(target_header.read_bytes()),
                    original_source_edits=[], include_response_files=rsp_records,
                    score_loads_retained_in_both_probes=args.keep_score_loads,
                    score_consumer_version="all64_integer_P_word_runtime_mask_v2" if args.keep_score_loads else None,
                    score_consumer=dict(host_mask=0, raw_scores_consumed=64, P_words=16,
                                        PTX_logic_instructions_per_KV=48, new_smem_bytes=0,
                                        new_global_allocations=0,
                                        attribution="Includes shared real consumer overhead; comparison to the old no-load binary is not pure TMEM load cost")
                                   if args.keep_score_loads else None,
                    publication_differences=["one shared proxy fence after SFP fill", "stats TMEM wait before each C commit, including final"],
                    safety_claim="Static protocol counts checked; no GPU deadlock/race claim before runtime validation", arms=[])
    manifest_path = out / "build_manifest.json"
    save = lambda: core.write_json(manifest_path, manifest)
    save()
    core.run_logged([args.nvcc, "--version"], build, out / "nvcc.version.txt")

    def dump(exe, arm):
        result = {}
        for key, flag in [("sass", "--dump-sass"), ("resources", "--dump-resource-usage"), ("ptx", "--dump-ptx")]:
            text = subprocess.check_output([args.cuobjdump, flag, str(exe)], text=True)
            (out / (arm + "." + key)).write_text(text, encoding="utf-8")
            result[key] = text
        result["functions"] = core.sass_sections(result["sass"])
        return result

    native = dump(baseline, "original_native")
    arm_defs = [("native_overlay_off", [])]
    if args.include_publication_control:
        arm_defs.append(("native_publication_control", ["-D" + SAFE]))
    for arm, mode in [("softmax_oneadd", 1), ("softmax_bypass", 2)]:
        extra = [f"-D{MODE}={mode}", "-D" + SAFE]
        if args.keep_score_loads:
            extra.append("-D" + KEEP)
        arm_defs.append((arm, extra))
    original_dependencies = None
    oneadd_dump = None
    for arm, extra in arm_defs:
        obj, exe, dep = work / (arm + ".o"), work / arm, work / (arm + ".d")
        command = [args.nvcc, *defines, *extra, *isolated_includes, *cuda_flags, *custom,
                   "-MD", "-MF", str(dep), "-x", "cu", "-c", str(work / "src/b200_blackwell_fmha.cu"), "-o", str(obj)]
        rec = dict(arm=arm, added_defines=extra, compile_command=command, executable=str(exe), GPU_launches=0)
        manifest["arms"].append(rec)
        save()
        core.run_logged(command, build, out / (arm + ".build.log"))
        linkcmd = [str(obj) if x == response_arg else x for x in link]
        linkcmd[linkcmd.index("-o") + 1] = str(exe)
        rec["link_command"] = linkcmd
        core.run_logged(linkcmd, build, out / (arm + ".link.log"))
        rec["executable_sha256"] = core.sha(exe.read_bytes())
        rec["compiled_dependencies_sha256"] = core.dependency_hashes(dep, build)
        if original_dependencies is None:
            original_dependencies = rec["compiled_dependencies_sha256"]
        else:
            for p in original_dependencies.keys() & rec["compiled_dependencies_sha256"].keys():
                assert original_dependencies[p] == rec["compiled_dependencies_sha256"][p], p
        shutil.copy2(dep, out / (arm + ".dependencies.d"))
        actual = dump(exe, arm)
        assert set(actual["functions"]) == set(native["functions"])
        rec["functions"] = {}
        for name, xs in actual["functions"].items():
            before = native["functions"][name]
            same = core.device_words(xs) == core.device_words(before)
            old_counts, counts = role_counts(before), role_counts(xs)
            summary = core.function_summary(xs)
            summary.update(machine_words_identical_to_native=same, baseline_role_counts=old_counts, role_counts=counts,
                           scalar_FADD=[x for x in xs if re.match(r"(?:@!?\w+\s+)?FADD(?:\.|\s)", x["asm"])])
            rec["functions"][name] = summary
            if arm == "native_overlay_off" or "Sm100FmhaFwdMainloopTmaWarpspecializedMxfp8" not in name:
                assert same, f"Unrequested device-code change in {arm}: {name}"
            else:
                for key in ("QK_MMA", "PV_MMA", "scale_UTCCP", "TMA_load", "TMA_output_store", "all_MMA"):
                    assert old_counts[key] == counts[key], f"Static {key} count changed; inspect before proceeding: {arm} {name}"
                assert [x["asm"] for x in summary["register_control"]] == [x["asm"] for x in core.function_summary(before)["register_control"]], "Warp register quotas changed"
                if arm.startswith("softmax_"):
                    assert counts["P_or_O_STTM_x16"] > 0, "P/O stores missing"
                    if args.keep_score_loads:
                        assert counts["LDRED"] == old_counts["LDRED"] > 0, "Score LD.RED control DCE or changed"
                        score_loads = [x for x in xs if x["asm"].startswith("LDTM.STAT")]
                        assert all(re.fullmatch(r"LDTM\.STAT\.x32\.MAX\.F32 (?:R\d+|RZ), R\d+, tmem\[[^]]+\]", x["asm"])
                                   for x in score_loads), "Keep-score control must return each full x32 data vector into real registers"
                        summary["score_load_instructions"] = score_loads
                        summary["score_data_vectors_use_real_registers"] = True
                        clamps = [x for x in xs if x["asm"].startswith("LOP3.LUT ") and "0x38383838" in x["asm"]]
                        assert len(clamps) == counts["LDRED"] * 8, "Expected sixteen real mask-zero P consumers per two x32 score loads"
                        summary["score_to_P_runtime_mask_consumers"] = clamps
                        summary["score_consumer_dataflow_and_loop_audit"] = "MANUAL_GATE_PENDING: prove all 64 score registers feed the sixteen consumers; Params mask origin; each KV load/wait/store path"
                    else:
                        assert counts["LDRED"] == 0, "Unexpected residual score LD.RED"
        if arm == "softmax_oneadd":
            oneadd_dump = actual
            rec["oneadd_ptx_comment_retained"] = "COMPONENT_ONEADD_KV" in actual["ptx"]
            assert re.search(r"add\.rn\.f32\s+[^;]*0[fF]42800000", actual["ptx"]), "Missing PTX add-by-64; inspect compilation"
            rec["oneadd_sass_loop_placement"] = "MANUAL_GATE_PENDING: find loop-carried scalar add-by-64 in every steady/masked copy"
        if arm == "softmax_bypass":
            assert oneadd_dump is not None
            rec["oneadd_vs_bypass_function_differences"] = {
                name: dict(oneadd_instructions=len(oneadd_dump["functions"][name]), bypass_instructions=len(xs),
                           oneadd_scalar_FADD=sum(bool(re.match(r"(?:@!?\w+\s+)?FADD(?:\.|\s)", x["asm"])) for x in oneadd_dump["functions"][name]),
                           bypass_scalar_FADD=sum(bool(re.match(r"(?:@!?\w+\s+)?FADD(?:\.|\s)", x["asm"])) for x in xs))
                for name, xs in actual["functions"].items()}
            (out / "oneadd_vs_bypass.sass.diff").write_text("".join(difflib.unified_diff(
                oneadd_dump["sass"].splitlines(True), actual["sass"].splitlines(True),
                fromfile="softmax_oneadd.sass", tofile="softmax_bypass.sass")), encoding="utf-8")
        (out / (arm + ".native_resources.diff")).write_text("".join(difflib.unified_diff(
            native["resources"].splitlines(True), actual["resources"].splitlines(True),
            fromfile="original_native.resources", tofile=arm + ".resources")), encoding="utf-8")
        save()

    for relative, digest in copied.items():
        assert core.sha((source / relative).read_bytes()) == digest, "Production source changed"
        if relative != HEADER:
            assert core.sha((work / "src" / relative).read_bytes()) == digest, "Unrequested overlay file edit"
    for rec in manifest["arms"]:
        for p, digest in rec["compiled_dependencies_sha256"].items():
            assert core.sha(Path(p).read_bytes()) == digest, "Compiled dependency changed"
    assert core.sha(baseline.read_bytes()) == manifest["original_baseline_sha256"]
    assert core.sha(flags_path.read_bytes()) == core.NATIVE_FLAGS_HASH
    manifest["status"] = "COMPILED_ONLY_STATIC_ROLE_COUNTS_PASS_MANUAL_SASS_AND_RUNTIME_PENDING"
    manifest["required_runtime_gates"] = [
        "Audit one add-by-64 in each steady/masked loop, final output dependency, constant-P STTM per KV",
        "Verify loaded module identity; do not disable PTX JIT globally",
        "Small N=1/2/3 and aligned/nonaligned repeated smoke with timeout; compare oneadd/bypass output exactly",
        "Uniform-P reference using padded denominator 128*N, not FA golden",
        "Forced correction execute/skip controls must be matched and re-audited for each new binary; do not reuse old PCs",
        "Only after synchronization/numerics gates, measure interleaved main-kernel timing with warmup 10",
    ]
    save()
    print("COMPILED_ONLY; no GPU program was launched; inspect", manifest_path)


if __name__ == "__main__":
    main()
