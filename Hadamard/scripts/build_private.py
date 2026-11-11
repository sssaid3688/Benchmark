#!/usr/bin/env python3
"""Compile one Hadamard object and relink a private, complete TE library."""
import argparse
import hashlib
import json
from pathlib import Path
import shlex
import subprocess


def sha256(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(16 * 1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--te-root", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    root = args.te_root.resolve()
    source = args.source.resolve()
    out = args.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    build = root / "build/cmake"
    installed = root / "transformer_engine/libtransformer_engine.so"
    before = sha256(installed)
    commands = subprocess.check_output(
        ["ninja", "-t", "commands", "transformer_engine"], cwd=build, text=True
    ).splitlines()
    old_object = "CMakeFiles/transformer_engine.dir/hadamard_transform/row_cast_col_hadamard_transform_cast_fusion.cu.o"
    compile_line = next(line for line in commands if " -x cu -c " in line and old_object in line)
    obj = out / "hadamard.o"
    library = out / "libtransformer_engine_hadamard.so"
    compile_args = shlex.split(compile_line)
    for option, value in [
        ("-c", source), ("-o", obj), ("-MF", out / "hadamard.d"), ("-MT", obj)
    ]:
        compile_args[compile_args.index(option) + 1] = str(value)
    compile_args.insert(1, "-I" + str(root / "transformer_engine/common/hadamard_transform"))
    link = commands[-1]
    if link.count(" -o libtransformer_engine.so ") != 1 or link.count(old_object) != 1:
        raise RuntimeError("Unexpected TE ninja link command; original files were not changed.")
    link = link.replace(" -o libtransformer_engine.so ", " -o " + shlex.quote(str(library)) + " ")
    link = link.replace(old_object, shlex.quote(str(obj)))
    link = link.replace(
        "CMakeFiles/transformer_engine.dir/link.d", shlex.quote(str(out / "link.d"))
    )
    print("Building private Hadamard library:", library, flush=True)
    try:
        with (out / "build.log").open("w") as log:
            subprocess.run(compile_args, cwd=build, stdout=log, stderr=subprocess.STDOUT, check=True)
            subprocess.run(link, cwd=build, shell=True, executable="/bin/bash",
                           stdout=log, stderr=subprocess.STDOUT, check=True)
    except subprocess.CalledProcessError:
        print((out / "build.log").read_text()[-10000:])
        raise
    after = sha256(installed)
    if before != after:
        raise RuntimeError("Installed TE library changed during the build.")
    receipt = {
        "source": str(source), "source_sha256": sha256(source),
        "object": str(obj), "object_sha256": sha256(obj),
        "library": str(library), "library_sha256": sha256(library),
        "installed_library_sha256": before,
        "compile_command": compile_args, "link_command": link,
    }
    (out / "build_receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    print("BUILD_OK", library, flush=True)
    print("Installed TE library unchanged:", before, flush=True)


if __name__ == "__main__":
    main()
