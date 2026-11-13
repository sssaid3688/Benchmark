"""Build isolated TE libraries from an already configured TE Ninja build."""
import argparse, hashlib, json, os, pathlib, shlex, subprocess

HERE = pathlib.Path(__file__).resolve().parent
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--te-root', type=pathlib.Path,
                    default=pathlib.Path(os.environ.get('TE_ROOT', '/workspace/hadamard_opti/TransformerEngine')))
parser.add_argument('--variants', nargs='+', choices=['baseline', 'pair16', 'pair32'], default=['pair32'])
args = parser.parse_args()
te = args.te_root.resolve()
cmake = te / 'build/cmake'
rel = 'CMakeFiles/transformer_engine.dir/hadamard_transform/row_cast_col_hadamard_transform_cast_fusion.cu.o'
assert (cmake / 'build.ninja').is_file(), 'Configure/build TransformerEngine first'
compile_args = shlex.split(subprocess.check_output(['ninja', '-t', 'commands', rel], cwd=cmake, text=True).strip().splitlines()[-1])
# Reproduce the tested sm_100a build rather than compiling unsupported SM103 paths.
compile_args = [x for x in compile_args if 'compute_103a' not in x]
link_template = subprocess.check_output(['ninja', '-t', 'commands', 'libtransformer_engine.so'], cwd=cmake, text=True).strip().splitlines()[-1]
sources = {'baseline': HERE / 'kernels/baseline.cu', 'pair16': HERE / 'kernels/pair16.cu',
           'pair32': HERE.parents[1] / 'src/doublewarp_fusion.cu'}
expected = json.loads((HERE / 'provenance.json').read_text())
for variant in args.variants:
    src = sources[variant]
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    assert digest == expected[variant]['source_sha256'], f'Source differs from tested snapshot: {src}'
    out = HERE / 'build' / variant
    out.mkdir(parents=True, exist_ok=True)
    cmd = list(compile_args)
    for flag, value in [('-c', src), ('-o', out / 'variant.o'), ('-MF', out / 'variant.o.d')]:
        cmd[cmd.index(flag) + 1] = str(value)
    cmd += ['-I' + str(te / 'transformer_engine/common/hadamard_transform'), '-Xptxas=-v']
    library = out / 'libtransformer_engine.so'
    link = link_template.replace(rel, shlex.quote(str(out / 'variant.o')))
    link = link.replace('-o libtransformer_engine.so ', '-o ' + shlex.quote(str(library)) + ' ')
    link = link.replace('-Wl,--dependency-file=CMakeFiles/transformer_engine.dir/link.d', '')
    # Direct cuTensorMapEncodeTiled calls require the CUDA driver library.
    assert ' && :' in link, 'Unrecognized Ninja link command; inspect it before adapting'
    cuda = pathlib.Path(os.environ.get('CUDA_HOME', '/usr/local/cuda'))
    link = link.replace(' && :', ' -L' + shlex.quote(str(cuda / 'lib64/stubs')) + ' -lcuda && :')
    (out / 'commands.json').write_text(json.dumps({'compile': cmd, 'link': link}, indent=2))
    with (out / 'build.log').open('w') as log:
        subprocess.run(cmd, cwd=cmake, stdout=log, stderr=subprocess.STDOUT, check=True)
        subprocess.run(link, cwd=cmake, shell=True, executable='/bin/bash', stdout=log, stderr=subprocess.STDOUT, check=True)
    with (out / 'all.sass').open('w') as stream:
        subprocess.run(['cuobjdump', '--dump-sass', str(out / 'variant.o')], stdout=stream, check=True)
    (out / 'rebuilt_provenance.json').write_text(json.dumps({'source_sha256': digest,
        'library_sha256': hashlib.sha256(library.read_bytes()).hexdigest()}, indent=2))
    print('Built', variant, library, flush=True)
