"""Prepare only the audited KEEP64-v2 LD.RED-to-normal-NOP candidate.

CPU-only: no kernel launch, NCU, device query, or remote access. Every second
load loses wrbar=1 inside its replaced slot; its original wait/stall/yield
remain. A NOP carrying wrbar=1 is never generated. Runtime is still unproven.
"""

import argparse
import json
from pathlib import Path
import re
import subprocess
import sys

sys.dont_write_bytecode = True
from prepare_component_pilot import CTRL_MASK, controls, encode, parse, sections, sha


ARMS = ("softmax_oneadd", "softmax_bypass")
STATUS = "STATIC_ONLY_SCOREBOARD_RUNTIME_UNPROVEN"
FLOW_STATUS = "STATIC_DATAFLOW_ONLY_SCOREBOARD_RUNTIME_UNPROVEN"
WRBAR_MASK = 7 << 46


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def parse_complete(sass):
    result = sections(sass)
    assert result, "Empty SASS"
    for name, xs in result.items():
        assert xs and all(x["pc"] == i * 16 for i, x in enumerate(xs)), "Incomplete/duplicate PC: " + name
    assert sum(map(len, result.values())) == len(parse(sass))
    return result


def validated_flow(flow, build_arms):
    assert flow["status"] == FLOW_STATUS and flow["all_dataflow_checks_pass"] is True
    assert flow["GPU_launches"] == 0 and len(flow["functions"]) == 4
    selected = {name: {} for name in ARMS}
    for row in flow["functions"]:
        arm, name = row["arm"], row["function"]
        assert arm in ARMS and name not in selected[arm]
        assert "Sm100FmhaFwdMainloopTmaWarpspecializedMxfp8" in name and "VariableLength" not in name
        assert ("NoMask" in name) != ("ResidualMask" in name)
        assert row["status"] == "PASS" and row["all_clamp_mask_registers_are_untainted"] is True
        assert row["unsafe_address_control_float_or_external_uses"] == []
        assert build_arms[arm]["functions"][name]["text_sha256"] == row["text_sha256"]
        selected[arm][name] = row
    for arm, rows in selected.items():
        assert len(rows) == 2 and sum("ResidualMask" in name for name in rows) == 1
    return selected


def validate_functions(actual, arm):
    assert set(actual) == set(arm["functions"]), "Manifest must cover every actual device function"
    for name, xs in actual.items():
        expected = arm["functions"][name]
        assert len(xs) == expected["instructions"] and sha(encode(xs)) == expected["text_sha256"], name


def normal_nop(target, donor, second):
    """Only this reviewed pair form is accepted; old generic make_nop is untouched."""
    before = controls(target)
    assert before["rdbar"] == 7
    assert before["wrbar"] == (1 if second else 7)
    assert before["wait_mask"] == (2 if second else 0)
    assert donor["asm"] == "NOP" and controls(donor)["wrbar"] == controls(donor)["rdbar"] == 7
    assert controls(donor)["wait_mask"] == 0 and (donor["lo"] >> 12) & 15 == 7
    # Keep target scheduling/dependency wait fields, but never invent a
    # write-barrier-producing NOP. The required removal is inside this slot.
    high = (donor["hi"] & ~CTRL_MASK) | (target["hi"] & CTRL_MASK)
    high = (high & ~WRBAR_MASK) | WRBAR_MASK
    result = dict(target, lo=donor["lo"], hi=high, asm="NOP")
    assert controls(result) == dict(before, wrbar=7)
    assert ((result["hi"] ^ target["hi"]) & CTRL_MASK & ~WRBAR_MASK) == 0
    assert controls(result)["wrbar"] == controls(result)["rdbar"] == 7
    return result


def patch_function(xs, flow):
    assert sha(encode(xs)) == flow["text_sha256"], "Flow audit belongs to a different whole function"
    name = flow["function"]
    targets = flow["targets"]
    assert len(targets) == (4 if "ResidualMask" in name else 2)
    pcs = [int(row["pc"], 16) if isinstance(row["pc"], str) else row["pc"] for row in targets]
    assert pcs == sorted(set(pcs))
    assert pcs == [x["pc"] for x in xs if x["asm"].startswith("LDTM.STAT")], "Every score LD.RED must be included exactly once"
    donors = [x for x in xs if x["asm"] == "NOP" and controls(x)["wrbar"] == controls(x)["rdbar"] == 7
              and controls(x)["wait_mask"] == 0]
    assert donors, "Need a legal NOP donor from this exact function"
    donor = min(donors, key=lambda x: abs(x["pc"] - (pcs[1] + 16)))
    ys = [dict(x) for x in xs]
    changes = []
    for j, (pc, declared) in enumerate(zip(pcs, targets)):
        assert pc % 16 == 0 and pc < len(xs) * 16
        original = xs[pc // 16]
        assert original["asm"] == declared["asm"] and controls(original) == declared["controls"]
        assert re.fullmatch(r"LDTM\.STAT\.x32\.MAX\.F32 RZ, R\d+, tmem\[UR\d+(?:\+0x20)?\]", original["asm"])
        second = bool(j % 2)
        if second:
            assert pc == pcs[j - 1] + 32 and "+0x20]" in original["asm"]
            assert xs[pc // 16 - 1]["asm"].startswith("R2UR ")
            following_nop, barrier = xs[pc // 16 + 1:pc // 16 + 3]
            assert following_nop["asm"] == "NOP" and controls(following_nop)["wrbar"] == 7
            assert barrier["asm"] == "BAR.SYNC.DEFER_BLOCKING 0xa, 0x100"
            assert controls(barrier)["wait_mask"] == 2 and controls(barrier)["wrbar"] == controls(barrier)["rdbar"] == 7
        else:
            assert "+0x20]" not in original["asm"]
        replacement = normal_nop(original, donor, second)
        ys[pc // 16] = replacement
        changes.append(dict(function=name, pc=pc, pc_hex=hex(pc), pair=j // 2, position_in_pair=j % 2,
                            before=original, after=replacement, controls_before=controls(original),
                            controls_after=controls(replacement), write_barrier_removed=second,
                            write_barrier_change="1 -> 7 inside replaced slot" if second else "7 unchanged",
                            stall_yield_wait_rdbar_preserved=True, donor_pc=donor["pc"]))
    assert [x["pc"] for x, y in zip(xs, ys) if x != y] == pcs
    assert all(controls(ys[pc // 16])["wrbar"] == 7 for pc in pcs)
    return ys, changes


def build_expected(functions, selected):
    expected = dict(functions)
    changes = []
    for name, flow in selected.items():
        expected[name], changed = patch_function(functions[name], flow)
        changes.extend(changed)
    assert len(changes) == 6 and sum(x["write_barrier_removed"] for x in changes) == 3
    return expected, changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-manifest", required=True, type=Path)
    parser.add_argument("--oracle-manifest", type=Path)
    parser.add_argument("--flow-audit", required=True, type=Path)
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("--cuobjdump", default="/usr/local/cuda/bin/cuobjdump")
    parser.add_argument("--local-plan-only", action="store_true")
    parser.add_argument("--sass-dir", type=Path, help="Only for local-plan-only; defaults to flow audit directory")
    args = parser.parse_args()
    build = json.loads(args.build_manifest.read_text(encoding="utf-8-sig"))
    assert build["status"].startswith("COMPILED_ONLY_STATIC_ROLE_COUNTS_PASS")
    assert build["score_loads_retained_in_both_probes"] is True
    assert build["score_consumer_version"] == "all64_integer_P_word_runtime_mask_v2"
    assert build["score_consumer"]["host_mask"] == 0
    arms = {row["arm"]: row for row in build["arms"]}
    assert set(ARMS) <= arms.keys()
    for arm in ARMS:
        assert "-DMXFP8_COMPONENT_KEEP_S_LOAD" in arms[arm]["added_defines"]
    flow = json.loads(args.flow_audit.read_text(encoding="utf-8-sig"))
    selected = validated_flow(flow, arms)
    build_hash = build.get("full_manifest_sha256", sha(args.build_manifest.read_bytes()))
    oracle = None
    if args.oracle_manifest:
        oracle = json.loads(args.oracle_manifest.read_text(encoding="utf-8-sig"))
        assert oracle["status"] == "HOST_EXPORT_COMPILED_ALL_DEVICE_WORDS_IDENTICAL_RUNTIME_PENDING"
        assert oracle["source_manifest_sha256"] == build_hash
        assert oracle["device_source_edits"] == [] and oracle["production_edits"] == []
        exports = {row["arm"]: row for row in oracle["arms"]}
        assert set(exports) == set(ARMS)
        for arm in ARMS:
            assert exports[arm]["original_executable_sha256"] == arms[arm]["executable_sha256"]
            assert exports[arm]["every_device_function_machine_words_identical"] is True
    if args.local_plan_only:
        records = []
        for arm in ARMS:
            path = (args.sass_dir or args.flow_audit.parent) / (arm + ".sass")
            functions = parse_complete(path.read_text(encoding="utf-8"))
            # The archived compact SASS contains only the two selected regular
            # functions; every selected whole text still has a pinned flow SHA.
            assert set(selected[arm]) <= functions.keys()
            expected, changed = build_expected(functions, selected[arm])
            records.append(dict(arm=arm, functions=len(selected[arm]), targets=len(changed),
                                removed_write_barriers=sum(x["write_barrier_removed"] for x in changed),
                                target_pcs={n: [hex(x["pc"]) for x in changed if x["function"] == n] for n in selected[arm]},
                                replacement_text_sha256={n: sha(encode(expected[n])) for n in selected[arm]}))
        print(json.dumps(dict(status="LOCAL_PLAN_ONLY_NO_BINARIES_WRITTEN_RUNTIME_UNPROVEN", GPU_launches=0,
                              arms=records, oracle_manifest_supplied=bool(oracle)), indent=2))
        return
    assert "full_manifest_remote_path" not in build, "Actual preparation requires the full build manifest, not its compact audit copy"
    assert args.out_dir and not args.out_dir.exists(), "A fresh --out-dir is required"
    out = args.out_dir.resolve()
    out.mkdir(parents=True)
    manifest_path = out / "keep_score_load_nop_static_audit.json"
    manifest = dict(status="PREPARING_CPU_ONLY_NO_GPU", GPU_launches=0,
                    build_manifest=str(args.build_manifest.resolve()), build_manifest_sha256=build_hash,
                    oracle_manifest=str(args.oracle_manifest.resolve()) if args.oracle_manifest else None,
                    oracle_manifest_sha256=sha(args.oracle_manifest.read_bytes()) if args.oracle_manifest else None,
                    flow_audit=str(args.flow_audit.resolve()), flow_audit_sha256=sha(args.flow_audit.read_bytes()),
                    script_sha256=sha(Path(__file__).read_bytes()), helper_sha256=sha((Path(__file__).parent / "prepare_component_pilot.py").read_bytes()),
                    selected_scope="regular NoMask and ResidualMask only", variants=[])
    write_json(manifest_path, manifest)
    (out / "flow_audit.input.json").write_bytes(args.flow_audit.read_bytes())
    dump = lambda option, path: subprocess.check_output([args.cuobjdump, option, str(path)])
    prepared = []
    for arm in ARMS:
        parent = arms[arm]
        binary = Path(parent["executable"])
        original = binary.read_bytes()
        assert sha(original) == parent["executable_sha256"]
        sass = dump("--dump-sass", binary).decode()
        functions = parse_complete(sass)
        validate_functions(functions, parent)
        expected, changes = build_expected(functions, selected[arm])
        prepared.append((arm, "benchmark", binary, original, functions, expected, changes))
        if oracle:
            export = exports[arm]
            export_binary = Path(export["executable"])
            export_raw = export_binary.read_bytes()
            assert sha(export_raw) == export["executable_sha256"]
            export_sass = dump("--dump-sass", export_binary).decode()
            export_functions = parse_complete(export_sass)
            assert export_functions == functions, "Host export changed at least one whole device function"
            assert export["device_function_text_sha256"] == {n: sha(encode(xs)) for n, xs in functions.items()}
            prepared.append((arm, "host_export", export_binary, export_raw, export_functions, expected, changes))
    # All source binaries, including host exports, are checked before the first
    # patched binary is emitted. No unvalidated export is silently skipped.
    for arm, kind, binary, original, functions, nop_expected, nop_changes in prepared:
        offsets = {}
        for name in selected[arm]:
            raw_text = encode(functions[name])
            assert original.count(raw_text) == 1, "Selected complete text not unique in original executable"
            offsets[name] = original.index(raw_text)
        ranges = sorted((offset, offset + len(encode(functions[name]))) for name, offset in offsets.items())
        assert all(a[1] <= b[0] for a, b in zip(ranges, ranges[1:])), "Overlapping function ranges"
        resources, ptx = dump("--dump-resource-usage", binary), dump("--dump-ptx", binary)
        for policy in ("keep", "nop"):
            expected = functions if policy == "keep" else nop_expected
            changes = [] if policy == "keep" else nop_changes
            patched = bytearray(original)
            for name, offset in offsets.items():
                text = encode(expected[name])
                patched[offset:offset + len(text)] = text
            patched = bytes(patched)
            changed_bytes = [i for i, (a, b) in enumerate(zip(original, patched)) if a != b]
            allowed = {offsets[x["function"]] + x["pc"] + i for x in changes for i in range(16)}
            assert len(patched) == len(original) and set(changed_bytes) <= allowed
            assert bool(changed_bytes) == (policy == "nop")
            for name, xs in functions.items():
                changed_pcs = [x["pc"] for x, y in zip(xs, expected[name]) if x != y]
                assert changed_pcs == sorted(x["pc"] for x in changes if x["function"] == name)
            key = arm + ("_host_export" if kind == "host_export" else "") + "_load_" + policy
            destination = out / key
            assert not destination.exists()
            destination.write_bytes(patched)
            destination.chmod(0o755)
            new_sass = dump("--dump-sass", destination).decode()
            actual = parse_complete(new_sass)
            assert actual == expected, "cuobjdump does not exactly match expected instructions/words"
            assert dump("--dump-resource-usage", destination) == resources
            assert dump("--dump-ptx", destination) == ptx
            (out / (key + ".sass")).write_text(new_sass, encoding="utf-8")
            (out / (key + ".resources")).write_bytes(resources)
            function_records = {}
            for index, name in enumerate(sorted(selected[arm])):
                words = encode(actual[name])
                filename = f"{key}.f{index}.function_text.bin"
                (out / filename).write_bytes(words)
                function_records[name] = dict(text_filename=filename, text_sha256=sha(words), bytes=len(words),
                                              file_offset=offsets[name], original_text_sha256=sha(encode(functions[name])),
                                              target_pcs=[x["pc"] for x in nop_changes if x["function"] == name])
            manifest["variants"].append(dict(arm=key, parent_arm=arm, binary_kind=kind, export=(kind == "host_export"), policy=policy,
                    filename=key, executable=str(destination), sha256=sha(patched), original_executable=str(binary),
                    original_sha256=sha(original), functions=function_records, changes=changes,
                    changed_bytes=len(changed_bytes), changed_byte_offsets=changed_bytes,
                    patched_instruction_slots=len(changes), removed_write_barriers=sum(x["write_barrier_removed"] for x in changes),
                    all_bytes_outside_target_slots_identical=True, all_untargeted_instructions_identical=True,
                    unselected_functions_identical=True, embedded_ptx_identical=True, resources_identical=True,
                    target_stall_yield_wait_rdbar_preserved=True, no_write_barrier_producing_NOP_generated=True,
                    instruction_addresses_and_count_identical=True,
                    all_device_function_text_sha256={n: sha(encode(xs)) for n, xs in actual.items()},
                    runtime_status="UNPROVEN_NO_GPU_LAUNCH"))
            write_json(manifest_path, manifest)
        assert sha(binary.read_bytes()) == sha(original), "Original executable changed during preparation"
    assert len(manifest["variants"]) == (8 if oracle else 4)
    for arm in ARMS:
        if oracle:
            for policy in ("keep", "nop"):
                rows = [x for x in manifest["variants"] if x["parent_arm"] == arm and x["policy"] == policy]
                assert len(rows) == 2 and rows[0]["all_device_function_text_sha256"] == rows[1]["all_device_function_text_sha256"]
    manifest.update(status=STATUS, host_export_variants_included=bool(oracle),
        host_export_all_functions_match_corresponding_benchmark=bool(oracle),
        initial_smoke_q=[128, 256, 257, 8193], initial_smoke_parents=list(ARMS),
        performance_pairing="Within the same parent only: benchmark KEEP versus NOP; do not attribute a cross-parent difference to score loads",
        interpretation="Same binary layout; only audited LD.RED slots become normal NOP. Each second slot removes wrbar=1 while retaining its original wait/stall/yield; all other bytes stay identical.",
        required_runtime_gates=[
            "Bounded exclusive-GPU smoke before profiling; stop and retain evidence on timeout/CUDA error/digest failure; kill only own process group",
            "In order: q128 aligned one-step NoMask, q256 aligned backedge NoMask, q257 masked-tail ResidualMask, then q8193; both oneadd and bypass",
            "For each parent compare keep/nop O and LSE digests; host-export output must satisfy the same independent uniform-P oracle; not normal FA golden",
            "Ordinary-metric single-launch NCU identity at q256 NoMask and q257 ResidualMask must each contain exactly the corresponding full native machine text for the selected keep/nop variant and exclude its opposite-policy text; both specializations are required; do not disable PTX JIT globally",
            "Only after smoke/oracle/exact identity gates, compare kernel-only NSYS timing under the same correction policy"],
        limitations=["Static opcode/control/dataflow checks do not establish runtime scoreboard safety",
                     "Only regular NoMask and ResidualMask are patched; varlen/causal remain untouched",
                     "Difference includes removal of load issue, TMEM reads and their completion dependency; not universal LD.RED latency",
                     "The 48 common integer PTX consumers per step remain exactly the same machine instructions"])
    write_json(manifest_path, manifest)
    print(json.dumps(dict(status=STATUS, variants=len(manifest["variants"]), output=str(out), GPU_launches=0), indent=2))


if __name__ == "__main__":
    main()
