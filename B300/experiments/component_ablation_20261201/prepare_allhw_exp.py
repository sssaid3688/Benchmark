"""Build an isolated, compile-only native-LD.RED all-hardware-exp control.

Local audit (no compiler/GPU/remote access):
  py -3 -X utf8 prepare_allhw_exp.py --local-plan-only

On B300, when the owner schedules compilation:
  python3 prepare_allhw_exp.py --compile

The script does not run either produced executable, set CUDA JIT environment
variables, invoke torch/nvidia-smi, or modify the repository source/build tree.
It rebuilds the same-flags baseline first and requires every device function's
machine words to match the existing native executable before building allhw.
"""

import argparse
from collections import Counter
import difflib
import hashlib
import json
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys


MACRO = "MXFP8_FA4_MUFU_SPLIT"
SPLIT_DEFINE = "-D" + MACRO
NATIVE_FLAGS_HASH = "b1edcd1d43f680cad7d50d854a7a4f5d604968251996055acc20f81cdb86d182"
MAINLOOP_HASH = "70b1d595640ff1e0d50d72cf6006b73d8cd7ce599f1032e384104bfc38678811"
CODE_SUFFIXES = {".cu", ".cuh", ".hpp", ".h", ".cpp", ".inl", ".hh", ".inc", ".cc"}
FORBIDDEN = {
    "MXFP8_NOEXP_ADD", "MXFP8_SOFTMAX_ONEADD", "MXFP8_EXP2FMA_PROBE",
    "MXFP8_EXP2FMA", "MXFP8_EXP2NOP_PERF", "MXFP8_EXP2MIX", "MXFP8_E2POLY",
    "MXFP8_E2OFFLOAD", "MXFP8_E2OFFLOAD_V2", "MXFP8_E2NULL_PERF", "MXFP8_E2RSF",
    "MXFP8_DISABLE_LDRED", "MXFP8_PLAIN64_TMEM_LOAD", "MXFP8_2SM_DECOUPLE_PERF",
}
SASS_RE = re.compile(
    r"/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/"
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def get_flags(text, name):
    matches = re.findall(r"^" + name + r" = (.*)$", text, re.M)
    assert len(matches) == 1, (name, matches)
    return shlex.split(matches[0])


def macro_names(defines):
    assert all(x.startswith("-D") for x in defines), defines
    return {x[2:].split("=", 1)[0] for x in defines}


def audit_flags(flags):
    defines = get_flags(flags, "CUDA_DEFINES")
    names = macro_names(defines)
    assert defines.count(SPLIT_DEFINE) == 1, "Expected exactly one unvalued SPLIT define"
    assert not names.intersection(FORBIDDEN), sorted(names.intersection(FORBIDDEN))
    assert not any(n.startswith("MXFP8_ABLATE_") for n in names), "Ablation flags are not the native baseline"
    required = {"FMHA_2CTA", "MXFP8_FULL", "MXFP8_N128", "MXFP8_G_COMBO",
                "MXFP8_M2_COMBO", "MXFP8_PSTATIC", "MXFP8_WS_REGSM"}
    assert required <= names, sorted(required - names)
    for value in ["MXFP8_REGSM_SOFTMAX=184", "MXFP8_KV_STAGES=12",
                  "MXFP8_FA4_MUFU_BEGIN_PAIR=4", "MXFP8_FA4_MUFU_END_PAIR=28",
                  "MXFP8_FA4_MUFU_PERIOD=4", "MXFP8_FA4_MUFU_SLOT=0"]:
        assert "-D" + value in defines, value
    allhw = [x for x in defines if x != SPLIT_DEFINE]
    assert Counter(defines) - Counter(allhw) == Counter({SPLIT_DEFINE: 1})
    assert not (Counter(allhw) - Counter(defines))
    return defines, allhw


def audit_mainloop(text):
    # Freeze the reviewed file rather than assume an unknown fallback is HW.
    assert sha(text.encode("utf-8")) == MAINLOOP_HASH, "Mainloop changed: review fallback before compiling"
    assert text.count("defined(MXFP8_FA4_MUFU_SPLIT)") == 2
    assert text.count("fa4_mufu_split::dispatch_ex2_pair(i / 2, out)") == 1
    for token in [
        "#define EXP2_SOFTMAX_PSEL(idx, x) EXP2_SOFTMAX_MIX(idx, x)",
        "#define EXP2_SOFTMAX_MIX(idx, x) EXP2_SOFTMAX(x)",
        "#define EXP2_SOFTMAX(x) fast_exp2f(x)",
        'asm("ex2.approx.ftz.f32 %0, %1;" : "=f"(result) : "f"(x));',
    ]:
        assert token in text, token


def sass_sections(text):
    result = {}
    for part in text.split("Function :")[1:]:
        name = part.splitlines()[0].strip()
        assert name not in result, "Duplicate architecture/module function; select an ELF explicitly: " + name
        xs = [dict(pc=int(m[1], 16), asm=m[2].strip(), lo=int(m[3], 16), hi=int(m[4], 16))
              for m in SASS_RE.finditer(part)]
        assert xs and all(x["pc"] == i * 16 for i, x in enumerate(xs)), name
        result[name] = xs
    assert result, "No machine instructions parsed"
    return result


def device_words(xs):
    return [(x["lo"], x["hi"]) for x in xs]


def function_summary(xs):
    ops = Counter(re.sub(r"^@!?\w+\s+", "", x["asm"]).split()[0] for x in xs)
    raw = b"".join(x["lo"].to_bytes(8, "little") + x["hi"].to_bytes(8, "little") for x in xs)
    return dict(instructions=len(xs), text_sha256=sha(raw), opcode_counts=dict(sorted(ops.items())),
                register_control=[x for x in xs if "USETMAXREG" in x["asm"]],
                local_memory_instructions=[x for x in xs if re.match(r"(?:@!?\w+\s+)?(?:LDL|STL)\b", x["asm"])])


def run_logged(command, cwd, logfile):
    print("COMPILE_ONLY_TOOL", shlex.join(map(str, command)), flush=True)
    result = subprocess.run(command, cwd=cwd, text=True, capture_output=True)
    logfile.write_text(result.stdout + result.stderr, encoding="utf-8")
    assert result.returncode == 0, f"Command failed; inspect {logfile}: {result.stderr[-4000:]}"
    return result.stdout


def dependency_hashes(depfile, build):
    # nvcc -MD emits Make continuations and escaped path characters. The
    # reviewed Linux tree has a single target rule; no Windows drive colons.
    rule = depfile.read_text().replace("\\\n", " ")
    assert ":" in rule
    dependencies = shlex.split(rule.split(":", 1)[1])
    result = {}
    for token in dependencies:
        path = Path(token)
        if not path.is_absolute():
            path = build / path
        path = path.resolve()
        assert path.is_file(), f"Cannot snapshot compiler dependency {path}"
        result[str(path)] = sha(path.read_bytes())
    assert result
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--local-plan-only", action="store_true")
    mode.add_argument("--compile", action="store_true")
    ap.add_argument("--repo", type=Path, default=Path("/workspace/oyhj/Bench/Benchmark_b300_ldred_model"))
    ap.add_argument("--build-dir", type=Path, default=Path("/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8"))
    ap.add_argument("--target", default="b300_fa_ldred32")
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/b300_fa_allhw_exp_20261201"))
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "allhw_exp_build")
    ap.add_argument("--cuobjdump", default="/usr/local/cuda/bin/cuobjdump")
    ap.add_argument("--nvcc", default="/usr/local/cuda/bin/nvcc")
    args = ap.parse_args()

    if args.local_plan_only:
        fa_dir = Path(__file__).resolve().parent.parent
        provenance = json.loads((fa_dir / "ldred_model_20261127/whole_kernel_build_provenance.json").read_text(encoding="utf-8"))
        defines, allhw = audit_flags(provenance["flags"])
        header = fa_dir / "smem_cycles_20261128/sm100_fmha_fwd_mainloop_mxfp8_n128_pvmx.hpp"
        audit_mainloop(header.read_text(encoding="utf-8"))
        print(json.dumps(dict(status="LOCAL_SOURCE_AND_FLAGS_AUDIT_PASS", source_sha256=sha(header.read_bytes()),
                              requested_define_removal=[SPLIT_DEFINE], added_defines=[],
                              baseline_define_count=len(defines), allhw_define_count=len(allhw),
                              baseline_exp_values_per_64=dict(hardware=52, polynomial=12),
                              allhw_exp_values_per_64=dict(hardware=64, polynomial=0),
                              GPU_launches=0, compilation="NOT_RUN", golden="PENDING"), indent=2))
        return

    assert sys.platform.startswith("linux"), "Compile mode is intended for the existing B300 Linux CUDA environment"
    repo = args.repo.resolve()
    source = repo / "B300/b200_blackwell_fmha_mxfp8"
    build = args.build_dir.resolve()
    targetdir = build / "CMakeFiles" / (args.target + ".dir")
    flags_path = targetdir / "flags.make"
    flags_bytes = flags_path.read_bytes()
    assert sha(flags_bytes) == NATIVE_FLAGS_HASH, "Native build flags changed; re-audit before changing expected hash"
    flags = flags_bytes.decode()
    defines, allhw_defines = audit_flags(flags)
    cuda_flags = get_flags(flags, "CUDA_FLAGS")
    includes = get_flags(flags, "CUDA_INCLUDES")
    custom_matches = re.findall(r"^# Custom flags: .*b200_blackwell_fmha\.cu\.o_FLAGS = (.*)$", flags, re.M)
    assert len(custom_matches) == 1, custom_matches
    custom_flags = shlex.split(custom_matches[0])
    assert custom_flags == ["--use_fast_math", "-lineinfo", "-ftemplate-backtrace-limit=0"]
    assert "compute_103a" in " ".join(cuda_flags)
    baseline_exe = build / args.target
    assert baseline_exe.is_file()
    work = args.work_dir.resolve()
    out = args.out_dir.resolve()
    assert not work.exists(), f"Inspect previous work first; refusing to replace {work}"
    assert not out.exists(), f"Inspect previous result first; refusing to replace {out}"
    assert not work.is_relative_to(source) and not out.is_relative_to(source)
    work.mkdir(parents=True)
    out.mkdir(parents=True)
    manifest_path = out / "build_manifest.json"
    manifest = dict(status="PREPARING_COMPILE_ONLY", GPU_launches=0, golden="PENDING_NOT_RUN",
                    performance="PENDING_NOT_RUN", only_requested_macro_change=dict(removed=[SPLIT_DEFINE], added=[]),
                    source_edits=[], repo=str(repo), source=str(source), work_dir=str(work), output_dir=str(out),
                    baseline_executable=str(baseline_exe), baseline_executable_sha256=sha(baseline_exe.read_bytes()),
                    flags_make_sha256=sha(flags_bytes), arms=[])
    write_json(manifest_path, manifest)
    (out / "baseline.flags.make").write_bytes(flags_bytes)
    manifest["parent_commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
    manifest["compiler_version"] = run_logged([args.nvcc, "--version"], build, out / "nvcc.version.txt")
    manifest["cuobjdump_version"] = run_logged([args.cuobjdump, "--version"], build, out / "cuobjdump.version.txt")

    copied = {}
    for src in sorted(source.rglob("*")):
        if not src.is_file() or src.suffix not in CODE_SUFFIXES:
            continue
        rel = src.relative_to(source)
        dst = work / "src" / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        copied[str(rel)] = sha(src.read_bytes())
        assert sha(dst.read_bytes()) == copied[str(rel)]
    assert copied, "No sources copied"
    # Historical source snapshots can contain the same basename. Only the
    # active include path belongs to this compilation; do not select by rglob.
    active_mainloop_rel = "collective/sm100_fmha_fwd_mainloop_mxfp8_n128_pvmx.hpp"
    active_mainloop = work / "src" / active_mainloop_rel
    assert active_mainloop.is_file(), f"Missing active mainloop: {active_mainloop}"
    audit_mainloop(active_mainloop.read_text(encoding="utf-8"))
    manifest["copied_sources_sha256"] = copied
    manifest["mainloop"] = str(active_mainloop)
    manifest["active_mainloop_relative_path"] = active_mainloop_rel
    # The reviewed mainloop has the only SPLIT implementation in this family.
    # Record every use (including other template families) for human review.
    manifest["split_macro_occurrences"] = [
        dict(file=n, line=i, text=line.strip())
        for n in copied
        for i, line in enumerate((work / "src" / n).read_text(encoding="utf-8", errors="replace").splitlines(), 1)
        if MACRO in line
    ]

    def replace_source_prefix(token):
        return token.replace(str(source), str(work / "src"))

    # Keep all external include search roots in their original order. Redirect
    # only this source tree to its byte-identical isolated copy.
    manifest["include_response_files"] = []
    isolated_includes = []
    i = 0
    while i < len(includes):
        if includes[i] == "--options-file":
            assert i + 1 < len(includes)
            original_rsp = (build / includes[i + 1]).resolve()
            original_bytes = original_rsp.read_bytes()
            tokens = shlex.split(original_bytes.decode())
            assert not any(t.startswith("@") or t == "--options-file" for t in tokens), "Nested include response file needs review"
            new_rsp = work / (f"includes_{len(manifest['include_response_files'])}.rsp")
            new_rsp.write_text(shlex.join([replace_source_prefix(t) for t in tokens]) + "\n", encoding="utf-8")
            manifest["include_response_files"].append(dict(original=str(original_rsp), original_sha256=sha(original_bytes),
                                                          isolated=str(new_rsp), isolated_sha256=sha(new_rsp.read_bytes()),
                                                          only_rewrite="original source root to byte-identical isolated copy"))
            isolated_includes.extend(["--options-file", str(new_rsp)])
            i += 2
        else:
            isolated_includes.append(replace_source_prefix(includes[i]))
            i += 1

    link_path = targetdir / "link.txt"
    link = shlex.split(link_path.read_text())
    object_rsp = targetdir / "objects1.rsp"
    expected_object = str(Path("CMakeFiles") / (args.target + ".dir") / "b200_blackwell_fmha.cu.o")
    assert shlex.split(object_rsp.read_text()) == [expected_object], "Only the reviewed single-TU host link is supported"
    response_arg = "@" + str(object_rsp.relative_to(build))
    assert link.count(response_arg) == 1, link
    assert link.count("-o") == 1 and link[link.index("-o") + 1] == args.target, link
    manifest["host_link_source"] = dict(file=str(link_path), sha256=sha(link_path.read_bytes()), original_command=link,
                                        replacement="one object response argument and output filename only")
    write_json(manifest_path, manifest)

    def dump_binary(exe, prefix):
        data = {}
        for key, flag, extension in [("sass", "--dump-sass", "sass"),
                                      ("resources", "--dump-resource-usage", "resources.txt"),
                                      ("ptx", "--dump-ptx", "ptx")]:
            value = subprocess.check_output([args.cuobjdump, flag, str(exe)], text=True)
            (out / (prefix + "." + extension)).write_text(value, encoding="utf-8")
            data[key] = value
        data["functions"] = sass_sections(data["sass"])
        return data

    native = dump_binary(baseline_exe, "original_native")
    rebuilt = None
    for arm, arm_defines in [("native_rebuild", defines), ("allhw_exp", allhw_defines)]:
        obj = work / (arm + ".o")
        exe = work / arm
        depfile = work / (arm + ".d")
        command = [args.nvcc, *arm_defines, *isolated_includes, *cuda_flags, *custom_flags,
                   "-MD", "-MF", str(depfile), "-x", "cu", "-c",
                   str(work / "src/b200_blackwell_fmha.cu"), "-o", str(obj)]
        rec = dict(arm=arm, executable=str(exe), compile_command=command, defines=arm_defines,
                   GPU_launches=0, golden="PENDING_NOT_RUN")
        manifest["arms"].append(rec)
        write_json(manifest_path, manifest)
        run_logged(command, build, out / (arm + ".build.log"))
        linkcmd = [str(obj) if x == response_arg else x for x in link]
        linkcmd[linkcmd.index("-o") + 1] = str(exe)
        rec["link_command"] = linkcmd
        run_logged(linkcmd, build, out / (arm + ".link.log"))
        rec["executable_sha256"] = sha(exe.read_bytes())
        shutil.copy2(depfile, out / (arm + ".dependencies.d"))
        rec["compiled_dependencies_sha256"] = dependency_hashes(depfile, build)
        actual = dump_binary(exe, arm)
        rec["functions"] = {name: function_summary(xs) for name, xs in actual["functions"].items()}
        assert set(actual["functions"]) == set(native["functions"]), "Unexpected function-set change; inspect sources/flags"
        if arm == "native_rebuild":
            mismatches = [name for name in native["functions"]
                          if device_words(actual["functions"][name]) != device_words(native["functions"][name])]
            rec["baseline_device_words_identical_for_every_function"] = not mismatches
            rec["mismatching_functions"] = mismatches
            write_json(manifest_path, manifest)
            assert not mismatches, "Same-flags rebuild does not reproduce baseline; STOP before allhw or GPU tests"
            rebuilt = actual
        else:
            assert rebuilt is not None
            previous_deps = manifest["arms"][0]["compiled_dependencies_sha256"]
            current_deps = rec["compiled_dependencies_sha256"]
            for dependency in previous_deps.keys() & current_deps.keys():
                assert previous_deps[dependency] == current_deps[dependency], "Dependency changed between builds: " + dependency
            rec["dependency_set_difference"] = dict(
                removed=sorted(previous_deps.keys() - current_deps.keys()),
                added=sorted(current_deps.keys() - previous_deps.keys()))
            assert not rec["dependency_set_difference"]["added"], "Unexpected extra allhw dependency; inspect fallback"
            assert all(Path(p).name == "fa4_mufu_split_sm100.hpp" for p in rec["dependency_set_difference"]["removed"]), "Unexpected dependency removal"
            changes = []
            for name in actual["functions"]:
                before = rebuilt["functions"][name]
                after = actual["functions"][name]
                b = function_summary(before)
                a = function_summary(after)
                keys = set(b["opcode_counts"]) | set(a["opcode_counts"])
                changes.append(dict(function=name, machine_words_identical=device_words(before) == device_words(after),
                                    baseline_instructions=len(before), allhw_instructions=len(after),
                                    opcode_delta={k: a["opcode_counts"].get(k, 0) - b["opcode_counts"].get(k, 0)
                                                  for k in sorted(keys) if a["opcode_counts"].get(k, 0) != b["opcode_counts"].get(k, 0)},
                                    baseline_register_control=b["register_control"], allhw_register_control=a["register_control"],
                                    baseline_local_memory_count=len(b["local_memory_instructions"]),
                                    allhw_local_memory_count=len(a["local_memory_instructions"])))
            rec["function_differences"] = changes
            assert any(not x["machine_words_identical"] for x in changes), "Disabling SPLIT changed no machine words; inspect target selection"
            (out / "native_vs_allhw.sass.diff").write_text("".join(difflib.unified_diff(
                rebuilt["sass"].splitlines(True), actual["sass"].splitlines(True),
                fromfile="native_rebuild.sass", tofile="allhw_exp.sass")), encoding="utf-8")
            (out / "native_vs_allhw.resources.diff").write_text("".join(difflib.unified_diff(
                rebuilt["resources"].splitlines(True), actual["resources"].splitlines(True),
                fromfile="native_rebuild.resources", tofile="allhw_exp.resources")), encoding="utf-8")
        write_json(manifest_path, manifest)

    for relative, digest in copied.items():
        assert sha((source / relative).read_bytes()) == digest, "Original source changed during compilation"
        assert sha((work / "src" / relative).read_bytes()) == digest, "Isolated source unexpectedly edited"
    for rec in manifest["arms"]:
        for dependency, digest in rec["compiled_dependencies_sha256"].items():
            assert sha(Path(dependency).read_bytes()) == digest, "Compiled dependency changed during experiment"
    assert sha(flags_path.read_bytes()) == NATIVE_FLAGS_HASH
    assert sha(baseline_exe.read_bytes()) == manifest["baseline_executable_sha256"]
    manifest["status"] = "COMPILED_ONLY_SAMEFLAGS_NATIVE_WORDS_MATCH_ALLHW_REVIEW_AND_GOLDEN_PENDING"
    manifest["original_sources_and_baseline_unchanged"] = True
    manifest["required_next_checks"] = [
        "Inspect full SASS/resource diff, including unmasked and masked softmax copies and all other regions",
        "Confirm full-64 softmax blocks use hardware exp and no polynomial range reduction remains",
        "Check register/shared/stack/spills and unchanged warp-role USETMAXREG quotas",
        "Run actual FA golden including nonaligned shapes before claiming numerical validity",
        "Verify loaded module machine words, then interleaved main-kernel timing with warmup 10",
    ]
    write_json(manifest_path, manifest)
    print("COMPILED_ONLY; no GPU executable was launched; inspect", manifest_path, flush=True)


if __name__ == "__main__":
    main()
