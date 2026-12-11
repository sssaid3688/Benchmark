"""Add host-only raw V/SFV/O/LSE export in a fresh copy; no GPU execution.

Uses completed prepare_softmax_bypass.py build_manifest.json. Recompiles only
oneadd/bypass and requires EVERY device function to be machine-word identical
to the corresponding original executable. Production/previous work untouched.
"""
import argparse
import difflib
import json
from pathlib import Path
import shlex
import shutil
import subprocess
import sys

import prepare_allhw_exp as core


HOST_ANCHOR = '#if defined(MXFP8_AB_OUTPUT_DIGEST)\n    if (std::getenv("FA_OUTPUT_DIGEST")) {'
HOST_DUMP = r'''
    // Host-only diagnostic after the measured kernel events completed.
    // The environment gate is never enabled during performance measurement.
    if (char const* dump_prefix = std::getenv("FA_UNIFORM_DUMP_PREFIX")) {
      if constexpr (kIsVarlen) {
        std::cerr << "Uniform dump requires regular equal-head MHA" << std::endl;
        std::exit(2);
      } else {
        auto [dump_q, dump_k, dump_d, dump_hb] = problem_shape;
        int dump_hkv = size<0,1>(dump_hb);
        int dump_h = size<0,0>(dump_hb) * dump_hkv;
        int dump_b = size<1>(dump_hb);
        if (dump_h != dump_hkv || dump_b != 1 || dump_d != 128 || buffers.size() != 1) {
          std::cerr << "Uniform dump supports b=1, equal heads, d=128, one tensor buffer" << std::endl;
          std::exit(2);
        }
        static_assert(sizeof(ElementData) == 1 && sizeof(ElementScale) == 1 &&
                      sizeof(ElementOut) == 2 && sizeof(ElementAccumulatorPV) == 4,
                      "uniform dump raw dtype assumptions");
        auto dump_buffer = [&](auto const& buffer, char const* label) {
          size_t bytes = buffer.size() * sizeof(*buffer.get());
          std::vector<unsigned char> raw(bytes);
          cudaError_t err = cudaMemcpy(raw.data(), buffer.get(), bytes, cudaMemcpyDeviceToHost);
          if (err != cudaSuccess) { std::cerr << "Uniform dump copy failed" << std::endl; std::exit(2); }
          std::string filename = std::string(dump_prefix) + "." + label + ".bin";
          std::ofstream file(filename, std::ios::out | std::ios::binary);
          file.write(reinterpret_cast<char const*>(raw.data()), std::streamsize(bytes));
          file.close();
          if (!file) { std::cerr << "Uniform dump write failed: " << filename << std::endl; std::exit(2); }
          return bytes;
        };
        size_t vb = dump_buffer(buffers[0]->block_V, "V");
        size_t sb = dump_buffer(buffers[0]->block_SFV, "SFV");
        size_t ob = dump_buffer(buffers[0]->block_O, "O");
        size_t lb = dump_buffer(buffers[0]->block_LSE, "LSE");
        std::ofstream meta(std::string(dump_prefix) + ".meta.json");
        meta << "{\"q\":" << dump_q << ",\"k\":" << dump_k
             << ",\"d\":" << dump_d << ",\"h\":" << dump_h << ",\"b\":" << dump_b
             << ",\"v_bytes\":" << vb << ",\"sfv_bytes\":" << sb
             << ",\"o_bytes\":" << ob << ",\"lse_bytes\":" << lb
             << ",\"scale_output\":" << std::setprecision(17)
             << double(arguments.mainloop.scale_v * arguments.mainloop.inv_scale_o)
             << ",\"layout\":\"BHSD; SFV atom row%32*16+row/32*4+kg%4+(kg/4)*512\"}\n";
        meta.close();
        if (!meta) { std::cerr << "Uniform metadata write failed" << std::endl; std::exit(2); }
        std::cout << "[UNIFORM_DUMP] prefix=" << dump_prefix << std::endl;
      }
    }

'''


def patch_host(old):
    assert old.count(HOST_ANCHOR) == 1, "Expected exact post-event digest hook"
    assert old.count("#include <iostream>\n") == 1
    assert "FA_UNIFORM_DUMP_PREFIX" not in old
    assert "#if defined(MXFP8_OP6_STATIC_2SM)" in old
    new = old.replace("#include <iostream>\n", "#include <iostream>\n#include <fstream>\n", 1)
    return new.replace(HOST_ANCHOR, HOST_DUMP + HOST_ANCHOR, 1)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--local-plan-only", action="store_true")
    group.add_argument("--compile", action="store_true")
    ap.add_argument("--build-manifest", type=Path)
    ap.add_argument("--work-dir", type=Path, default=Path("/tmp/b300_fa_uniform_oracle_20261201"))
    ap.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "uniform_oracle_build")
    ap.add_argument("--build-dir", type=Path, default=Path("/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8"))
    ap.add_argument("--cuobjdump", default="/usr/local/cuda/bin/cuobjdump")
    args = ap.parse_args()
    if args.local_plan_only:
        p = Path(__file__).resolve().parent.parent / "ldred_model_20261127/remote_snapshot/followup_ca94fe245/B300/b200_blackwell_fmha_mxfp8/b200_blackwell_fmha.cu"
        old = p.read_text(encoding="utf-8")
        new = patch_host(old)
        print(json.dumps(dict(status="CPU_HOST_OVERLAY_PASS", source_sha256=core.sha(old.encode()),
                              overlay_sha256=core.sha(new.encode()), device_source_edits=0, GPU_launches=0), indent=2))
        return
    assert sys.platform.startswith("linux") and args.build_manifest
    prior_path = args.build_manifest.resolve()
    prior = json.loads(prior_path.read_text())
    assert prior["status"].startswith("COMPILED_ONLY_STATIC_ROLE_COUNTS_PASS"), prior["status"]
    chosen = [x for x in prior["arms"] if x["arm"] in ("softmax_oneadd", "softmax_bypass")]
    assert len(chosen) == 2
    old_work = Path(chosen[0]["executable"]).parent.resolve()
    assert all(Path(x["executable"]).parent.resolve() == old_work for x in chosen)
    work, out = args.work_dir.resolve(), args.out_dir.resolve()
    assert not work.exists() and not out.exists(), "Use new directories; retain previous records"
    work.mkdir(parents=True)
    out.mkdir(parents=True)
    shutil.copytree(old_work / "src", work / "src")
    host = work / "src/b200_blackwell_fmha.cu"
    old = host.read_text(encoding="utf-8")
    original_bytes_sha = core.sha(host.read_bytes())
    new = patch_host(old)
    host.write_text(new, encoding="utf-8")
    (out / "host_export.diff").write_text("".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
        fromfile="original/b200_blackwell_fmha.cu", tofile="isolated/b200_blackwell_fmha.cu")), encoding="utf-8")
    for rsp in prior["include_response_files"]:
        src = Path(rsp["isolated"])
        assert core.sha(src.read_bytes()) == rsp["isolated_sha256"]
        dst = work / src.relative_to(old_work)
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(src.read_text().replace(str(old_work), str(work)))
    manifest = dict(status="COMPILING_HOST_EXPORT_ONLY", GPU_launches=0,
                    source_manifest=str(prior_path), source_manifest_sha256=core.sha(prior_path.read_bytes()),
                    original_host_sha256=original_bytes_sha, modified_host_sha256=core.sha(host.read_bytes()),
                    production_edits=[], device_source_edits=[], arms=[])
    target = out / "oracle_build_manifest.json"
    save = lambda: core.write_json(target, manifest)
    save()
    for source_arm in chosen:
        name = source_arm["arm"]
        original_exe = Path(source_arm["executable"])
        assert core.sha(original_exe.read_bytes()) == source_arm["executable_sha256"]
        compile_cmd = [x.replace(str(old_work), str(work)) for x in source_arm["compile_command"]]
        link_cmd = [x.replace(str(old_work), str(work)) for x in source_arm["link_command"]]
        exe = work / original_exe.name
        rec = dict(arm=name, original_executable=str(original_exe), original_executable_sha256=source_arm["executable_sha256"],
                   executable=str(exe), compile_command=compile_cmd, link_command=link_cmd)
        manifest["arms"].append(rec)
        save()
        core.run_logged(compile_cmd, args.build_dir, out / (name + ".build.log"))
        core.run_logged(link_cmd, args.build_dir, out / (name + ".link.log"))
        rec["executable_sha256"] = core.sha(exe.read_bytes())
        get = lambda file: subprocess.check_output([args.cuobjdump, "--dump-sass", str(file)], text=True)
        original_sass, modified_sass = get(original_exe), get(exe)
        (out / (name + ".sass")).write_text(modified_sass)
        originals, modifieds = core.sass_sections(original_sass), core.sass_sections(modified_sass)
        assert set(originals) == set(modifieds)
        assert all(core.device_words(originals[k]) == core.device_words(modifieds[k]) for k in originals), "Host export changed device code"
        rec["every_device_function_machine_words_identical"] = True
        rec["device_function_text_sha256"] = {k: core.function_summary(v)["text_sha256"] for k, v in modifieds.items()}
        save()
    assert core.sha((old_work / "src/b200_blackwell_fmha.cu").read_bytes()) == original_bytes_sha
    for p in (old_work / "src").rglob("*"):
        if p.is_file() and p.relative_to(old_work / "src").as_posix() != "b200_blackwell_fmha.cu":
            assert core.sha(p.read_bytes()) == core.sha((work / "src" / p.relative_to(old_work / "src")).read_bytes())
    manifest["status"] = "HOST_EXPORT_COMPILED_ALL_DEVICE_WORDS_IDENTICAL_RUNTIME_PENDING"
    save()
    print("COMPILED_ONLY", target, flush=True)


if __name__ == "__main__":
    main()
