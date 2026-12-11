"""Isolated CPU-only build and native 32-F2FP matched-output patch.

An added runtime kernel Params word is initialized to zero by the host.
Sixteen real LOP3 consumers compute (original_pack & keep_mask) | constant.
The compiler cannot assume that a kernel parameter equals zero, so all 32
FP8 conversions remain live. After strict SASS audits, a second executable
NOPs those 32 instructions while retaining the common consumers and every
other machine-code byte. No generated executable is ever launched here.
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

from prepare_allhw_exp import (CODE_SUFFIXES, NATIVE_FLAGS_HASH, audit_flags,
    audit_mainloop, dependency_hashes, device_words, function_summary,
    get_flags, run_logged, write_json)
from prepare_component_pilot import CTRL_MASK, controls, encode, parse, sections, sha
from prepare_max_p_pilot import io_regs, regset

MACRO = 'MXFP8_P32_RUNTIME_MASK_PROBE'
MAIN = 'collective/sm100_fmha_fwd_mainloop_mxfp8_n128_pvmx.hpp'
KERNEL = 'kernel/sm100_fmha_fwd_kernel_mxfp8_pvmx.hpp'
PACK = 'F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C '
CONST = 0x28282828


def once(text, old, new):
    assert text.count(old) == 1, (text.count(old), old[:120])
    return text.replace(old, new, 1)


def overlay(text):
    audit_mainloop(text)
    original_storage = text[text.index('  struct TensorStorage'):text.index('  struct Arguments')]
    out = once(text, '''    float scale_output;
  };''', '''    float scale_output;
#if defined(MXFP8_P32_RUNTIME_MASK_PROBE)
    // Runtime kernel parameter, deliberately not a constexpr device constant.
    uint32_t p32_keep_mask;
#endif
  };''')
    out = once(out, '''        args.scale_v * args.inv_scale_o
    };''', '''        args.scale_v * args.inv_scale_o
#if defined(MXFP8_P32_RUNTIME_MASK_PROBE)
        , uint32_t(0)  // Host -> kernel Params: actual runtime keep_mask is zero.
#endif
    };''')
    anchor = '''#ifdef MXFP8_P_PACK_LIVE_GUARD
    // Five-deep balanced tree for 32 packed words.'''
    replacement = '''#if defined(MXFP8_P32_RUNTIME_MASK_PROBE)
    // Only the steady unmasked copy participates. The masked tail stays
    // mathematically unchanged, and the same tail bytes remain in both arms.
    if constexpr (!need_apply_mask) {
      static_assert(decltype(size(tTMEM_STORErS_x4))::value == 16,
                    "P32 probe expects exactly sixteen packed words per thread");
      CUTLASS_PRAGMA_UNROLL
      for (int i = 0; i < size(tTMEM_STORErS_x4); ++i) {
        // A real use of each packed result, with a runtime parameter operand.
        // At mask=0 this is four E4M3 0.25 values, independent of input bits.
        asm volatile("lop3.b32 %0, %0, %1, 0x28282828, 0xea;"
                     : "+r"(tTMEM_STORErS_x4(i))
                     : "r"(params.p32_keep_mask));
      }
    }
#endif
#ifdef MXFP8_P_PACK_LIVE_GUARD
    // Five-deep balanced tree for 32 packed words.'''
    out = once(out, anchor, replacement)
    assert out[out.index('  struct TensorStorage'):out.index('  struct Arguments')] == original_storage
    # Macro-off preprocessor branches reproduce original semantics and Params ABI.
    assert out.count('p32_keep_mask') == 2
    return out


def audit_kernel_forwarding(kernel):
    needles = ['typename CollectiveMainloop::Params mainloop;',
               'CollectiveMainloop::to_underlying_arguments(args.problem_shape, args.mainloop, workspace)',
               'mainloop.softmax(', 'params.mainloop, logical_problem_shape,']
    assert all(n in kernel for n in needles)
    return dict(kernel_sha256=sha(kernel.encode()), required_forwarding=needles,
                path='Host CollectiveMainloop::to_underlying_arguments sets uint32_t(0); enclosing Kernel::Params stores mainloop by value; mainloop.softmax receives params.mainloop; softmax_step receives the same Params const&',
                tensor_storage_unchanged=True, added_smem_arrays=0, added_global_allocations=0,
                added_argument='uint32_t p32_keep_mask after scale_output, only with probe macro',
                actual_runtime_value=0, compiler_value='unknown kernel parameter; not constexpr',
                runtime_confirmation='Verify actual A/B digests with mask-zero host initializer and exact loaded native function before timing')


def opcounts(xs):
    return Counter(re.sub(r'^@!?\w+\s+', '', x['asm']).split()[0] for x in xs)


def discover_pack_chain(xs):
    """Find real LOP3 consumers and walk their two-stage conversion producers."""
    clamps = [x for x in xs if x['asm'].startswith('LOP3.LUT ') and '0x28282828' in x['asm']]
    assert len(clamps) == 16, ('Expected one steady-copy set of 16 real consumers', len(clamps))
    parsed = []
    for x in clamps:
        m = re.fullmatch(r'LOP3.LUT (R\d+), ([^,]+), ([^,]+), ([^,]+), (0x[0-9a-f]+), !PT', x['asm'])
        assert m, x
        args = [re.sub(r'\.reuse$', '', m[i]) for i in [2, 3, 4]]
        assert args.count('0x28282828') == 1
        # LOP3 truth table: (other_0 & other_1) | constant_operand.
        expected = [0xf8, 0xec, 0xea][args.index('0x28282828')]
        assert int(m[5], 16) == expected, (x, expected)
        regs = [a for a in args if a != '0x28282828']
        assert all(re.fullmatch(r'U?R\d+', a) for a in regs)
        parsed.append(dict(instruction=x, destination=m[1], inputs=regs))
    masks = set(parsed[0]['inputs'])
    for c in parsed[1:]: masks &= set(c['inputs'])
    assert len(masks) == 1, ('Need a single runtime mask register shared by all consumers', masks)
    mask = next(iter(masks))
    def last_def(register, before):
        assert register.startswith('R') and not register.startswith('UR'), register
        r = int(register[1:])
        candidates = [x for x in xs if x['pc'] < before and r in io_regs(x)[0]]
        assert candidates, (register, hex(before))
        return candidates[-1]
    targets, links = {}, []
    for c in parsed:
        packreg = next(r for r in c['inputs'] if r != mask)
        second = last_def(packreg, c['instruction']['pc'])
        assert second['asm'].startswith(PACK) and not second['asm'].endswith(', RZ'), second
        midreg = second['asm'].split(',')[-1].strip().removesuffix('.reuse')
        first = last_def(midreg, second['pc'])
        assert first['asm'].startswith(PACK) and first['asm'].endswith(', RZ'), first
        for x in [first, second]:
            assert controls(x)['wrbar'] == controls(x)['rdbar'] == 7, ('Cannot safely NOP scoreboard-producing F2FP', x)
            targets[x['pc']] = x
        links.append(dict(clamp_pc=hex(c['instruction']['pc']), mask=mask, packed_input=packreg,
                          destination=c['destination'], first_pc=hex(first['pc']), second_pc=hex(second['pc'])))
    assert len(targets) == 32
    all_pack = [x for x in xs if x['asm'].startswith(PACK)]
    assert len(all_pack) == 64, 'ResidualMask must retain both 32-conversion copies'
    # All 16 fixed outputs must reach one real P TMEM store as a contiguous group.
    stores = [x for x in xs if x['pc'] > max(c['pc'] for c in clamps) and x['asm'].startswith('STTM.x16 ')]
    assert stores
    store = stores[0]
    base_reg = int(re.search(r', R(\d+)$', store['asm'])[1])
    assert {int(c['destination'][1:]) for c in parsed} == set(range(base_reg, base_reg+16))
    # The runtime mask must come from the kernel parameter bank, directly or
    # through one MOV from a uniform parameter register. Reject other origins.
    def trace_mask(reg, before, depth=0):
        assert depth < 3
        pat = re.compile(r'^(?:LDCU?|ULDC|MOV)\S* ' + re.escape(reg) + r'(?:,|\s)')
        defs = [x for x in xs if x['pc'] < before and pat.search(x['asm'])]
        assert defs, ('No kernel-parameter origin for mask', reg)
        x = defs[-1]
        if 'c[0x0][' in x['asm']:
            return [x]
        m = re.fullmatch(r'MOV (?:R|UR)\d+, (U?R\d+)', x['asm'])
        assert m, ('Mask must be a runtime parameter load or direct copy', x)
        return trace_mask(m[1], x['pc'], depth+1) + [x]
    mask_origin = trace_mask(mask, min(x['pc'] for x in clamps))
    # Conservative local dataflow: mask-zero consumers kill all pack differences.
    taint, sinks = set(), []
    clamp_pcs = {x['pc'] for x in clamps}
    start = min(targets)
    for x in xs:
        if not start <= x['pc'] <= store['pc']: continue
        dst, src, sink = io_regs(x)
        if x['pc'] in clamp_pcs: src = set()  # exact integer identity for runtime mask=0
        incoming = src & taint
        if incoming and sink: sinks.append(dict(pc=hex(x['pc']), asm=x['asm'], inputs=sorted(incoming)))
        taint -= dst
        if incoming: taint |= dst
        if x['pc'] in targets: taint |= dst
    assert not sinks, sinks
    assert not (taint & set(range(base_reg, base_reg+16)))
    return sorted(targets.values(), key=lambda x: x['pc']), dict(
        clamp_links=links, mask_register=mask, mask_origin=mask_origin,
        p_store=store, guarded_conversions=32, untouched_tail_conversions=32,
        local_external_divergence_sinks=sinks, scratch_divergence_after_p_store=sorted(taint),
        limitation='Local GPR analysis to common P store; full row_sum/max/correction output equality and scratch liveness require final SASS review plus bounded runtime smoke')


def patch_binaries(args, manifest, out):
    old = json.loads((Path(__file__).resolve().parent.parent / 'ldred_model_20261127/binary_audit.json').read_text())['ldred32']
    records = {r['arm']: r for r in manifest['arms']}
    assert set(records) == {'native_overlay_off', 'p32_mask0_keep'}
    assert records['native_overlay_off']['all_device_words_identical']
    assert not (out / 'p32_static_audit.json').exists()
    dump = lambda flag, exe: subprocess.check_output([args.cuobjdump, flag, str(exe)])
    inputs = {}
    for arm, rec in records.items():
        exe = Path(rec['executable']); raw = exe.read_bytes()
        assert sha(raw) == rec['executable_sha256']
        sass = dump('--dump-sass', exe).decode()
        inputs[arm] = dict(raw=raw, functions=sections(sass), sass=sass, exe=exe)
    base = inputs['native_overlay_off']['functions'][old['function']]
    common = inputs['p32_mask0_keep']; xs = common['functions'][old['function']]
    b, c = opcounts(base), opcounts(xs)
    # Arithmetic and memory/synchronization operation counts must not disappear.
    variable = ('LOP3', 'ULOP3', 'LDC', 'ULDC', 'MOV', 'UMOV', 'IMAD', 'IADD', 'UIADD', 'LEA', 'ULEA', 'SHF', 'USHF', 'NOP')
    delta = {k: c[k]-b[k] for k in b.keys() | c.keys() if b[k] != c[k]}
    assert all(k.startswith(variable) for k in delta), ('Unexpected component count change', delta)
    assert b[PACK.strip()] == c[PACK.strip()] == 64
    assert [x['asm'] for x in base if 'USETMAXREG' in x['asm']] == [x['asm'] for x in xs if 'USETMAXREG' in x['asm']]
    targets, flow = discover_pack_chain(xs)
    nop = next(x for x in xs if x['asm'] == 'NOP' and controls(x)['wrbar'] == controls(x)['rdbar'] == 7)
    ys = [dict(x) for x in xs]
    changes = []
    for x in targets:
        y = ys[x['pc']//16]
        y.update(lo=nop['lo'], hi=(nop['hi'] & ~CTRL_MASK) | (x['hi'] & CTRL_MASK), asm='NOP')
        assert controls(x) == controls(y)
        changes.append(dict(pc=hex(x['pc']), before=x['asm'], after=y['asm'],
                            before_lo=hex(x['lo']), before_hi=hex(x['hi']),
                            after_lo=hex(y['lo']), after_hi=hex(y['hi']), controls=controls(x)))
    native_text = encode(xs); raw = common['raw']
    assert raw.count(native_text) == 1
    offset = raw.index(native_text)
    modified_text = encode(ys)
    modified = raw[:offset] + modified_text + raw[offset+len(native_text):]
    assert len(modified) == len(raw)
    allowed = {offset+x['pc']+j for x in targets for j in range(16)}
    changed_bytes = {i for i, (a, z) in enumerate(zip(raw, modified)) if a != z}
    assert changed_bytes <= allowed
    variants = []
    for arm in ['native_overlay_off', 'p32_mask0_keep', 'p32_mask0_nop']:
        path = out / ('p32_' + arm)
        assert not path.exists()
        data = modified if arm == 'p32_mask0_nop' else inputs[arm]['raw']
        path.write_bytes(data); path.chmod(0o755)
        actual_sass = dump('--dump-sass', path).decode(); actual = sections(actual_sass)
        if arm == 'p32_mask0_nop':
            expected = dict(common['functions']); expected[old['function']] = ys
            assert actual == expected
            assert dump('--dump-resource-usage', path) == dump('--dump-resource-usage', common['exe'])
            assert dump('--dump-ptx', path) == dump('--dump-ptx', common['exe'])
        text = encode(actual[old['function']])
        textpath, sasspath = path.with_suffix('.function_text.bin'), path.with_suffix('.sass')
        textpath.write_bytes(text); sasspath.write_text(actual_sass)
        variants.append(dict(arm=arm, group='original' if arm == 'native_overlay_off' else 'p32_mask0',
                              filename=path.name, sha256=sha(data), text_filename=textpath.name,
                              function_text_sha256=sha(text), function_text_bytes=len(text), sass_filename=sasspath.name))
    result = dict(status='STATIC_PASS_RUNTIME_PENDING', function=old['function'], variants=variants,
                  baseline_all_device_words_identical=True, host_keep_mask=0,
                  common_opcode_delta_vs_native=delta, dataflow_audit=flow,
                  nop_changes=changes, nop_changed_bytes=len(changed_bytes),
                  nop_all_non_target_bytes_identical=True, nop_resources_and_ptx_identical=True,
                  added_smem_arrays=0, added_global_allocations=0,
                  required_runtime=['original golden; common-mask pair is intentionally not valid attention',
                                    'bounded q129/257 then8193, finite O/LSE and identical pair digests',
                                    'verify actual native function text; unset both CUDA PTX JIT override variables',
                                    'compare pair only: common parameter read and sixteen LOP3 consumers add overhead',
                                    'No SourceCounters/globaltimer; no automatic retry on failure'],
                  limitations=['Recompiled common control can reschedule instructions and change register allocation relative to native',
                               'The A/B native patch differs only in 32 F2FP encodings; untouched masked tail is identical within this pair',
                               'NOP preserves issue slots, static scheduling and allocation; it is not an ideally rescheduled full removal'])
    write_json(out / 'p32_static_audit.json', result)
    return result


def main():
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--local-plan-only', action='store_true')
    mode.add_argument('--compile', action='store_true')
    mode.add_argument('--patch-only', action='store_true', help='Reuse completed CPU build after inspecting a failed strict static gate')
    ap.add_argument('--repo', type=Path, default=Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model'))
    ap.add_argument('--build-dir', type=Path, default=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8'))
    ap.add_argument('--work-dir', type=Path, default=Path('/tmp/b300_fa_p32_full_20261201'))
    ap.add_argument('--out-dir', type=Path, default=Path(__file__).resolve().parent / 'p32_full_build')
    ap.add_argument('--nvcc', default='/usr/local/cuda/bin/nvcc')
    ap.add_argument('--cuobjdump', default='/usr/local/cuda/bin/cuobjdump')
    args = ap.parse_args()
    fa = Path(__file__).resolve().parent.parent
    if args.local_plan_only:
        src = (fa / 'smem_cycles_20261128' / Path(MAIN).name).read_text(encoding='utf-8')
        patched = overlay(src)
        kernel = (fa / 'ldred_model_20261127/source' / Path(KERNEL).name).read_text(encoding='utf-8')
        provenance = json.loads((fa / 'ldred_model_20261127/whole_kernel_build_provenance.json').read_text())
        defines, _ = audit_flags(provenance['flags'])
        print(json.dumps(dict(status='LOCAL_SOURCE_PLAN_PASS', source_sha256=sha(src.encode()),
                              overlay_sha256=sha(patched.encode()), baseline_define_count=len(defines),
                              added_define=MACRO, parameter_forwarding=audit_kernel_forwarding(kernel),
                              expected_steady_f2fp=32, expected_common_consumers=16,
                              masked_tail_logic_changed=False, GPU_launches=0, compilation='NOT_RUN'), indent=2))
        return
    assert sys.platform.startswith('linux')
    out = args.out_dir.resolve()
    if args.patch_only:
        manifest = json.loads((out / 'build_manifest.json').read_text())
        assert manifest['status'] == 'COMPILED_P32_CONTROL_STATIC_REVIEW_PENDING'
        result = patch_binaries(args, manifest, out)
        print(result['status'], flush=True)
        return
    source = args.repo.resolve() / 'B300/b200_blackwell_fmha_mxfp8'
    build = args.build_dir.resolve(); target = build / 'CMakeFiles/b300_fa_ldred32.dir'
    flag_bytes = (target / 'flags.make').read_bytes()
    assert sha(flag_bytes) == NATIVE_FLAGS_HASH
    flags = flag_bytes.decode(); defines, _ = audit_flags(flags)
    includes, cuda_flags = get_flags(flags, 'CUDA_INCLUDES'), get_flags(flags, 'CUDA_FLAGS')
    custom = re.findall(r'^# Custom flags: .*b200_blackwell_fmha\.cu\.o_FLAGS = (.*)$', flags, re.M)
    assert len(custom) == 1
    custom = shlex.split(custom[0]); assert custom == ['--use_fast_math', '-lineinfo', '-ftemplate-backtrace-limit=0']
    work = args.work_dir.resolve()
    assert not work.exists() and not out.exists(), 'Inspect prior work; do not overwrite'
    assert not work.is_relative_to(source) and not out.is_relative_to(source)
    work.mkdir(parents=True); out.mkdir(parents=True)
    copied = {}
    for path in sorted(source.rglob('*')):
        if not path.is_file() or path.suffix not in CODE_SUFFIXES: continue
        rel = path.relative_to(source); dest = work / 'src' / rel
        dest.parent.mkdir(parents=True, exist_ok=True); shutil.copy2(path, dest)
        copied[str(rel)] = sha(path.read_bytes())
    main_path = work / 'src' / MAIN
    original = main_path.read_text(); changed = overlay(original)
    main_path.write_text(changed)
    (out / 'source_overlay.patch').write_text(''.join(difflib.unified_diff(original.splitlines(True), changed.splitlines(True), fromfile='a/'+MAIN, tofile='b/'+MAIN)))
    forwarding = audit_kernel_forwarding((work / 'src' / KERNEL).read_text())
    isolated_includes, response_files = [], []
    i = 0
    while i < len(includes):
        if includes[i] == '--options-file':
            rsp = (build / includes[i+1]).resolve(); tokens = shlex.split(rsp.read_text())
            assert not any(t.startswith('@') or t == '--options-file' for t in tokens)
            dest = work / f'includes_{len(response_files)}.rsp'
            dest.write_text(shlex.join([t.replace(str(source), str(work/'src')) for t in tokens])+'\n')
            response_files.append(dict(original=str(rsp), original_sha256=sha(rsp.read_bytes()), isolated=str(dest), isolated_sha256=sha(dest.read_bytes())))
            isolated_includes += ['--options-file', str(dest)]; i += 2
        else:
            isolated_includes.append(includes[i].replace(str(source), str(work/'src'))); i += 1
    link = shlex.split((target / 'link.txt').read_text())
    object_rsp = target / 'objects1.rsp'
    assert shlex.split(object_rsp.read_text()) == ['CMakeFiles/b300_fa_ldred32.dir/b200_blackwell_fmha.cu.o']
    replace_obj = '@' + str(object_rsp.relative_to(build)); assert link.count(replace_obj) == 1
    baseline = build / 'b300_fa_ldred32'
    old = json.loads((fa / 'ldred_model_20261127/binary_audit.json').read_text())['ldred32']
    assert sha(baseline.read_bytes()) == old['sha256']
    base_sass = subprocess.check_output([args.cuobjdump, '--dump-sass', str(baseline)], text=True)
    base_functions = sections(base_sass)
    manifest = dict(status='PREPARING_COMPILE_ONLY', GPU_launches=0, baseline=str(baseline), baseline_sha256=old['sha256'],
                    source=str(source), work_dir=str(work), output_dir=str(out), source_inputs=copied,
                    source_overlay_sha256=sha(main_path.read_bytes()), parameter_forwarding=forwarding,
                    flag_sha256=sha(flag_bytes), include_response_files=response_files, arms=[])
    write_json(out / 'build_manifest.json', manifest)
    (out / 'original_native.sass').write_text(base_sass)
    for arm, arm_defines in [('native_overlay_off', defines), ('p32_mask0_keep', defines + ['-D'+MACRO])]:
        obj, exe, dep = work / (arm+'.o'), work / arm, work / (arm+'.d')
        cmd = [args.nvcc, *arm_defines, *isolated_includes, *cuda_flags, *custom, '-MD', '-MF', str(dep),
               '-x', 'cu', '-c', str(work/'src/b200_blackwell_fmha.cu'), '-o', str(obj)]
        rec = dict(arm=arm, executable=str(exe), defines=arm_defines, compile_command=cmd)
        manifest['arms'].append(rec); write_json(out/'build_manifest.json', manifest)
        run_logged(cmd, build, out/(arm+'.build.log'))
        linkcmd = [str(obj) if token == replace_obj else token for token in link]
        linkcmd[linkcmd.index('-o')+1] = str(exe)
        run_logged(linkcmd, build, out/(arm+'.link.log'))
        rec.update(link_command=linkcmd, executable_sha256=sha(exe.read_bytes()), dependencies=dependency_hashes(dep, build))
        for flag, suffix in [('--dump-sass','.sass'), ('--dump-resource-usage','.resources'), ('--dump-ptx','.ptx')]:
            value = subprocess.check_output([args.cuobjdump, flag, str(exe)], text=True)
            (out/(arm+suffix)).write_text(value)
        functions = sections((out/(arm+'.sass')).read_text())
        assert set(functions) == set(base_functions)
        rec['functions'] = {n: function_summary(xs) for n, xs in functions.items()}
        if arm == 'native_overlay_off':
            rec['all_device_words_identical'] = all(device_words(functions[n]) == device_words(base_functions[n]) for n in functions)
            write_json(out/'build_manifest.json', manifest)
            assert rec['all_device_words_identical'], 'Macro-off overlay must reproduce all original device words'
        write_json(out/'build_manifest.json', manifest)
    assert sha(baseline.read_bytes()) == old['sha256']
    for rel, digest in copied.items(): assert sha((source/rel).read_bytes()) == digest
    for rec in manifest['arms']:
        for path, digest in rec['dependencies'].items(): assert sha(Path(path).read_bytes()) == digest
    manifest['status'] = 'COMPILED_P32_CONTROL_STATIC_REVIEW_PENDING'
    write_json(out/'build_manifest.json', manifest)
    result = patch_binaries(args, manifest, out)
    print(result['status'], 'CPU only; GPU launches=0', flush=True)


if __name__ == '__main__':
    main()
