"""Discover and patch correction-policy guards in freshly compiled binaries.

CPU-only. No fixed PCs, CUDA launches, remote access, or source edits.
--local-plan-only reads adjacent <arm>.sass files, tolerating incomplete uploads
as an explicit WAITING state. Actual preparation disassembles each executable,
verifies all function hashes against the build manifest, and changes only the
predicate nibble of one structurally certified correction guard per function.
"""

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess


DEFAULT_ARMS = "native_publication_control,softmax_oneadd,softmax_bypass"
PRED_MASK = 15 << 12
PAT = re.compile(r"/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/")
GUARD = re.compile(r"@!(P[0-6]) BRA (0x[0-9a-f]+)$")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def parse_sections(text):
    sections = {}
    for block in text.split("Function :")[1:]:
        name = block.splitlines()[0].strip()
        assert name not in sections, "Duplicate architecture/module function requires explicit ELF selection"
        xs = [dict(pc=int(m[1], 16), asm=m[2].strip(), lo=int(m[3], 16), hi=int(m[4], 16)) for m in PAT.finditer(block)]
        assert xs and all(x["pc"] == i * 16 for i, x in enumerate(xs)), "Incomplete/noncontiguous function: " + name
        sections[name] = xs
    assert sections, "No function bodies parsed"
    return sections


def encode(xs):
    return b"".join(struct.pack("<QQ", x["lo"], x["hi"]) for x in xs)


def controls(x):
    hi = x["hi"]
    return dict(stall=(hi >> 41) & 15, yield_raw=(hi >> 45) & 1,
                wrbar=(hi >> 46) & 7, rdbar=(hi >> 49) & 7, wait_mask=(hi >> 52) & 63)


def opcode(x):
    return re.sub(r"^@!?\w+\s+", "", x["asm"]).split()[0]


def confirm_wait_path(xs, guard_index, predicate):
    by_pc = {x["pc"]: x for x in xs}
    pre = xs[max(0, guard_index - 32):guard_index]
    votes = [x for x in pre if x["asm"] == f"VOTE.ANY {predicate}, {predicate}"]
    assert len(votes) == 1, "Need one local same-predicate VOTE.ANY"
    vote = votes[0]
    compare_re = re.compile(r"FSETP\.NEU(?:\.\w+)* " + predicate + r", PT, (R\d+)(?:\.reuse)?, (R\d+)(?:\.reuse)?, PT$")
    compares = [(x, compare_re.fullmatch(x["asm"])) for x in pre if x["pc"] < vote["pc"]]
    compares = [(x, match) for x, match in compares if match]
    assert len(compares) == 1, "Need matching FSETP.NEU before VOTE"
    compare, match = compares[0]
    compared_registers = [match[1], match[2]]
    loads = []
    for x in xs[max(0, guard_index - 48):guard_index]:
        load = re.match(r"LDTM\.x2 (R\d+), tmem\[", x["asm"])
        if load and x["pc"] < compare["pc"]:
            first = int(load[1][1:])
            if set(compared_registers) == {f"R{first}", f"R{first + 1}"}:
                loads.append(x)
    assert len(loads) == 1, "Guard inputs must come from the adjacent stats LDTM.x2"
    # No predicate rewrite is permitted between comparison, vote and guard.
    for x in pre:
        if compare["pc"] < x["pc"] and x["pc"] != vote["pc"]:
            assert not re.match(r"(?:FSETP|ISETP|PSETP|PLOP3|VOTE)(?:\.\w+)* " + predicate + r"[, ]", x["asm"]), "Guard predicate rewritten"
    waits = []
    for x in pre:
        match_wait = re.match(r"SYNCS\.PHASECHK\.TRANS64\.TRYWAIT (P[0-6]),", x["asm"])
        if not match_wait or match_wait[1] == predicate:
            continue
        wait_pred = match_wait[1]
        branches = [(y, GUARD.fullmatch(y["asm"])) for y in pre if y["pc"] > x["pc"]]
        branches = [(y, b) for y, b in branches if b and b[1] == wait_pred]
        if len(branches) == 1:
            waits.append((x, wait_pred, branches[0][0], int(branches[0][1][2], 16)))
    assert len(waits) == 1, "Need unique preceding O-ready TRYWAIT and failure branch"
    wait, wait_pred, slow_branch, slow_pc = waits[0]
    assert slow_pc in by_pc and slow_pc > xs[guard_index]["pc"], "Unexpected slow-wait layout; review manually"
    slow = []
    returned = False
    for x in xs[slow_pc // 16:slow_pc // 16 + 64]:
        slow.append(x)
        op = opcode(x)
        assert not (op.startswith(("LDTM", "STTM", "UTCQMMA", "UTCCP", "UTMA", "FMUL", "CALL", "EXIT", "RET"))), "Unexpected work inside slow-wait block"
        branch = re.fullmatch(r"(?:(@!?P\d+) )?BRA (0x[0-9a-f]+)", x["asm"])
        if branch:
            dst = int(branch[2], 16)
            if branch[1] is None:
                assert dst == xs[guard_index]["pc"], "O-wait slow path returns somewhere other than guard"
                returned = True
                break
            assert slow_pc <= dst <= x["pc"], "Slow path has unexpected external branch"
    assert returned and any("SYNCS.PHASECHK" in x["asm"] for x in slow)
    assert any(x["asm"].startswith(f"@!{wait_pred} BRA ") for x in slow)
    return dict(compare=compare, vote=vote, stats_load=loads[0], compared_registers=compared_registers,
                o_ready_wait=wait, slow_branch=slow_branch, slow_path=slow)


def discover(xs):
    candidates = []
    accepted = []
    by_pc = {x["pc"]: x for x in xs}
    for i, x in enumerate(xs):
        match = GUARD.fullmatch(x["asm"])
        if not match:
            continue
        target = int(match[2], 16)
        if target not in by_pc or not x["pc"] < target <= x["pc"] + 4096:
            continue
        body = xs[i + 1:target // 16]
        counts = Counter(opcode(y) for y in body)
        # First sieve does not mistake final-normalization FMUL2 for correction.
        if counts["FMUL2"] != 64 or counts["LDTM.x16"] != 8 or counts["STTM.x16"] != 8:
            continue
        item = dict(guard=x, target=by_pc[target], body_opcode_counts=dict(counts), status="CANDIDATE")
        candidates.append(item)
        try:
            assert counts["MUFU.EX2"] == 1 and counts["FENCE.VIEW.ASYNC.T"] == 1
            assert not any(y["asm"].startswith("@") for y in body), "Predicated correction body needs manual review"
            assert not any(opcode(y).startswith(("BRA", "BRX", "BSSY", "BSYNC", "CALL", "RET", "EXIT", "UTC", "UTMA", "SYNCS", "BAR")) for y in body), "Control/MMA/sync inside body"
            assert by_pc[target]["asm"].startswith("SYNCS.ARRIVE.TRANS64.RED"), "Target must be common O release outside body"
            assert all(re.fullmatch(r"FMUL2 (R\d+), .*", y["asm"]) for y in body if opcode(y) == "FMUL2")
            expected_predicate = 8 + int(match[1][1:])
            assert (x["lo"] >> 12) & 15 == expected_predicate
            assert controls(x)["wrbar"] == controls(x)["rdbar"] == 7
            path = confirm_wait_path(xs, i, match[1])
            precedent = path["slow_path"][-1]
            assert (precedent["lo"] >> 12) & 15 == 7, "No local PT branch encoding precedent"
            assert (precedent["lo"] & 0xfff) == (x["lo"] & 0xfff)
            item.update(status="STRUCTURAL_GUARD_PASS", predicate=match[1], native_predicate_nibble=expected_predicate,
                        controls=controls(x), body_start_pc=x["pc"] + 16, body_end_exclusive=target,
                        dependency_path=path)
            accepted.append(item)
        except AssertionError as error:
            item.update(status="REJECTED_MANUAL_REVIEW", reason=str(error) or "structural assertion failed")
    if len(accepted) != 1:
        return dict(status="STOP_GUARD_NOT_UNIQUE_OR_NOT_CERTIFIED", accepted=len(accepted), candidates=candidates)
    return dict(status="STRUCTURAL_GUARD_PASS", guard_audit=accepted[0], candidates=candidates)


def selected_functions(functions, scope, reference):
    fa = [n for n in functions if "Sm100FmhaFwdMainloopTmaWarpspecializedMxfp8" in n]
    if scope == "all-fa":
        selected = fa
    else:
        selected = [n for n in fa if ("ResidualMask" in n or "NoMask" in n)
                    and (scope == "all-masks" or "VariableLength" not in n)]
    assert reference in selected, "Exact regular ResidualMask symbol absent"
    if scope == "regular-masks":
        assert len(selected) == 2 and sum("NoMask" in n for n in selected) == 1
    elif scope == "all-masks":
        assert len(selected) == 4
    assert selected
    return sorted(selected)


def validate_manifest_functions(functions, arm):
    expected = arm["functions"]
    assert set(functions) == set(expected), "Function set differs from manifest (possibly incomplete SASS transfer)"
    for name, xs in functions.items():
        assert len(xs) == expected[name]["instructions"], "Instruction count mismatch: " + name
        assert sha(encode(xs)) == expected[name]["text_sha256"], "Machine text SHA mismatch: " + name


def patched_functions(functions, audits, policy):
    result = {n: [dict(x) for x in xs] for n, xs in functions.items()}
    changes = []
    if policy == "native":
        return result, changes
    nibble = 7 if policy == "skip" else 15
    for name, audit in audits.items():
        guard = audit["guard_audit"]["guard"]
        y = result[name][guard["pc"] // 16]
        y["lo"] = (guard["lo"] & ~PRED_MASK) | (nibble << 12)
        target = audit["guard_audit"]["target"]["pc"]
        y["asm"] = ("" if policy == "skip" else "@!PT ") + f"BRA 0x{target:x}"
        assert y["hi"] == guard["hi"] and ((y["lo"] ^ guard["lo"]) & ~PRED_MASK) == 0
        assert controls(y) == controls(guard)
        changes.append(dict(function=name, pc=guard["pc"], before=guard, after=dict(y)))
    return result, changes


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--build-manifest", type=Path, required=True)
    ap.add_argument("--out-dir", type=Path)
    ap.add_argument("--cuobjdump", default="/usr/local/cuda/bin/cuobjdump")
    ap.add_argument("--arms", default=DEFAULT_ARMS)
    ap.add_argument("--scope", choices=["regular-masks", "all-masks", "all-fa"], default="regular-masks")
    ap.add_argument("--reference-audit", type=Path, default=Path(__file__).resolve().parent.parent / "ldred_model_20261127/binary_audit.json")
    ap.add_argument("--local-plan-only", action="store_true")
    args = ap.parse_args()
    manifest = json.loads(args.build_manifest.read_text(encoding="utf-8"))
    assert manifest["status"].startswith("COMPILED_ONLY_STATIC_ROLE_COUNTS_PASS"), "Incomplete/unknown build manifest"
    reference = json.loads(args.reference_audit.read_text(encoding="utf-8"))["ldred32"]["function"]
    arms = {a["arm"]: a for a in manifest["arms"]}
    requested = args.arms.split(",")
    assert set(requested) <= arms.keys() and len(set(requested)) == len(requested)
    report = dict(status="PREPARING_CPU_ONLY", build_manifest_sha256=sha(args.build_manifest.read_bytes()),
                  scope=args.scope, exact_regular_residual_reference=reference, GPU_launches=0, arms=[])
    prepared = []
    for name in requested:
        arm = arms[name]
        entry = dict(arm=name, original_executable=arm["executable"], original_sha256=arm["executable_sha256"])
        report["arms"].append(entry)
        if args.local_plan_only:
            path = args.build_manifest.parent / (name + ".sass")
            try:
                functions = parse_sections(path.read_text(encoding="utf-8"))
                validate_manifest_functions(functions, arm)
            except (OSError, AssertionError, UnicodeError) as error:
                entry.update(status="WAITING_FOR_COMPLETE_MATCHING_SASS", file=str(path), reason=str(error))
                continue
        else:
            binary = Path(arm["executable"])
            assert sha(binary.read_bytes()) == arm["executable_sha256"], f"Executable changed: {binary}"
            sass = subprocess.check_output([args.cuobjdump, "--dump-sass", str(binary)], text=True)
            functions = parse_sections(sass)
            validate_manifest_functions(functions, arm)
        selected = selected_functions(functions, args.scope, reference)
        audits = {n: discover(functions[n]) for n in selected}
        passed = all(a["status"] == "STRUCTURAL_GUARD_PASS" for a in audits.values())
        entry.update(status="ALL_SELECTED_GUARDS_PASS" if passed else "STOP_MANUAL_GUARD_REVIEW",
                     selected_functions=selected, untouched_functions=sorted(set(functions) - set(selected)),
                     function_audits=audits)
        prepared.append((arm, functions, audits))
    complete = all(x["status"] == "ALL_SELECTED_GUARDS_PASS" for x in report["arms"])
    report["status"] = "CPU_DISCOVERY_PASS_NO_BINARIES_PATCHED" if complete else "CPU_DISCOVERY_INCOMPLETE_OR_MANUAL_REVIEW"
    if args.local_plan_only:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    assert args.out_dir, "--out-dir is required for binary preparation"
    out = args.out_dir.resolve()
    assert not out.exists(), f"Refusing to overwrite previous evidence: {out}"
    out.mkdir(parents=True)
    write_json(out / "guard_discovery.json", report)
    assert complete, "Guard shape did not match; retained candidates in guard_discovery.json; no binaries patched"
    records = []
    for arm, functions, audits in prepared:
        binary = Path(arm["executable"])
        original = binary.read_bytes()
        offsets = {}
        for name in audits:
            text = encode(functions[name])
            assert original.count(text) == 1, "Function text is not unique inside executable"
            offsets[name] = original.index(text)
        ranges = sorted((offsets[n], offsets[n] + len(encode(functions[n]))) for n in offsets)
        assert all(a[1] <= b[0] for a, b in zip(ranges, ranges[1:])), "Overlapping function byte ranges"
        dump = lambda option, path: subprocess.check_output([args.cuobjdump, option, str(path)])
        resources = dump("--dump-resource-usage", binary)
        ptx = dump("--dump-ptx", binary)
        for policy in ("native", "skip", "execute"):
            expected, changes = patched_functions(functions, audits, policy)
            raw = bytearray(original)
            for name, offset in offsets.items():
                words = encode(expected[name])
                raw[offset:offset + len(words)] = words
            raw = bytes(raw)
            changed = [i for i, (a, b) in enumerate(zip(original, raw)) if a != b]
            permitted = {offsets[c["function"]] + c["pc"] + 1 for c in changes}
            assert len(raw) == len(original) and set(changed) == permitted
            for pos in changed:
                assert raw[pos] & 15 == original[pos] & 15
            key = arm["arm"] + "_corr_" + policy
            destination = out / key
            destination.write_bytes(raw)
            destination.chmod(0o755)
            sass = dump("--dump-sass", destination).decode()
            actual = parse_sections(sass)
            assert actual == expected, "Disassembly differs beyond exact predicate nibble changes"
            assert dump("--dump-resource-usage", destination) == resources
            assert dump("--dump-ptx", destination) == ptx
            (out / (key + ".sass")).write_text(sass, encoding="utf-8")
            texts = {}
            for index, name in enumerate(sorted(audits)):
                filename = f"{key}.f{index}.text.bin"
                text = encode(actual[name])
                (out / filename).write_bytes(text)
                texts[name] = dict(text_filename=filename, text_sha256=sha(text), bytes=len(text),
                                   file_offset=offsets[name], guard_pc=audits[name]["guard_audit"]["guard"]["pc"])
            records.append(dict(arm=key, parent_arm=arm["arm"], policy=policy, filename=key,
                                executable=str(destination), sha256=sha(raw), original_sha256=sha(original),
                                changed_bytes=len(changed), changes=changes, functions=texts,
                                unselected_functions_unchanged=True, all_other_file_bytes_identical=True,
                                embedded_ptx_identical=True, resources_identical=True, controls_identical=True,
                                runtime_status="PENDING_NO_GPU_LAUNCH"))
            assert sha(binary.read_bytes()) == arm["executable_sha256"]
    result = dict(status="STATIC_PREDICATE_PATCH_PASS_RUNTIME_PENDING", GPU_launches=0,
                  build_manifest=str(args.build_manifest.resolve()), build_manifest_sha256=report["build_manifest_sha256"],
                  scope=args.scope, discovery_file="guard_discovery.json", variants=records,
                  semantics=dict(native="Original executable bytes unchanged", skip="Existing guard always branches past correction body",
                                 execute="Existing guard is @!PT and falls through into unchanged correction body"),
                  required_runtime_checks=["Bounded shape smoke before long runs", "Exact expected per-function text occurs once in NCU report, different-policy text absent",
                                           "P=1 fixed-max arms require oneadd/bypass oracle and matched correction policy", "Native publication control execute needs actual golden/digest validation"],
                  limitations=["Default patches regular NoMask and ResidualMask only; VariableLength and CausalMask remain native",
                               "Fixed correction policy changes runtime TMEM/arithmetic work and overlap; those effects are the measured treatment",
                               "No runtime termination, numeric validity, or performance claim follows from this CPU static audit"])
    write_json(out / "recompiled_corr_policy_static_audit.json", result)
    print(json.dumps(dict(status=result["status"], output=str(out), variants=len(records), scope=args.scope), indent=2))


if __name__ == "__main__":
    main()
