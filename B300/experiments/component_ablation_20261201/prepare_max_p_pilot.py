"""CPU-only native matched-output probes for max and partial FP8 packing.

Max: common zero publication and cached max outputs; independently remove the
local two-half merge, running-max update, then replace LD.RED by exact ordinary
x32 instructions from the already-built load32_max executable.
P: common final 16 pack outputs fixed to four E4M3 0.25 values; retain or NOP
the first 16 half-pack conversions. This is explicitly 16/32 conversions.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess

from prepare_component_pilot import CTRL_MASK, controls, encode, parse, sections, sha


PACK_PREFIX = 'F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C '
MAX_LOAD_PCS = [0x9bc0, 0x9be0]
MERGE_PC = 0x9c10
UPDATE_PC = 0x9c50
MAX_COMMON_PCS = [0x9c80, 0x9ca0, 0x9cb0]


def regset(text):
    result = set()
    for m in re.finditer(r'(?<![A-Z])R(\d+)([^,\]\s]*)', text):
        result.add(int(m[1]))
        if '.F32x2' in m[2]: result.add(int(m[1]) + 1)
    return result


def io_regs(x):
    asm = re.sub(r'^@!?\w+\s+', '', x['asm'])
    op, _, operands = asm.partition(' ')
    args = [s.strip() for s in operands.split(',')]
    dst = regset(args[0]) if args else set()
    src = regset(','.join(args[1:]))
    sink = op.startswith(('ST', 'BRA', 'FSETP', 'ISETP', 'VOTE', 'SYNCS', 'BAR', 'R2UR'))
    if op.startswith(('FADD2', 'FFMA2', 'FMUL2')) and dst:
        dst.add(min(dst) + 1)
    if op.startswith('LDTM.'):
        m = re.search(r'\.x(\d+)', op)
        assert m, asm
        width = int(m[1])
        if op.startswith('LDTM.STAT.'):
            first = min(regset(args[1])); dst |= set(range(first, first + width))
            src = regset(','.join(args[2:]))
        else:
            first = min(dst); dst = set(range(first, first + width))
    if op.startswith('ST'):
        dst, src = set(), regset(operands)
        m = re.search(r'STTM.x(\d+).*?, R(\d+)', asm)
        if m: src |= set(range(int(m[2]), int(m[2]) + int(m[1])))
    if sink and not op.startswith('ST'):
        src |= regset(operands)
    return dst, src, sink


def divergence_walk(xs, forced, initial=()):
    taint, sinks = set(initial), []
    for x in xs:
        dst, src, sink = io_regs(x)
        incoming = src & taint
        if incoming and sink:
            sinks.append(dict(pc=hex(x['pc']), asm=x['asm'], divergent_inputs=sorted(incoming)))
        taint -= dst
        if incoming: taint |= dst
        taint |= forced.get(x['pc'], set())
    return taint, sinks


def make_mov(x, donor, register, bits):
    assert controls(x)['wrbar'] == controls(x)['rdbar'] == 7
    y = dict(x)
    y['lo'] = (donor['lo'] & ~((0xffffffff << 32) | (255 << 16))) | (bits << 32) | (register << 16)
    y['hi'] = (donor['hi'] & ~CTRL_MASK) | (x['hi'] & CTRL_MASK)
    y['asm'] = f'MOV R{register}, {hex(bits)}'
    assert controls(x) == controls(y)
    return y


def make_nop(x, donor):
    assert controls(x)['wrbar'] == controls(x)['rdbar'] == 7
    y = dict(x, lo=donor['lo'], hi=(donor['hi'] & ~CTRL_MASK) | (x['hi'] & CTRL_MASK), asm='NOP')
    assert controls(x) == controls(y)
    return y


def select(xs, ordinary, zero_store_example):
    by_pc = {x['pc']: x for x in xs}
    od = {x['pc']: x for x in ordinary}
    assert by_pc[MERGE_PC]['asm'] == 'FMNMX3.FTZ R77, R86, -INF , R77, !PT'
    assert by_pc[UPDATE_PC]['asm'] == 'FMNMX3.FTZ R77, R69, R77, R74, !PT'
    assert by_pc[0x9c80]['asm'] == 'STS [R75+0x2b800], R77'
    assert by_pc[0x9ca0]['asm'] == 'FSEL R69, R74, R77, P2'
    assert by_pc[0x9cb0]['asm'] == 'IMAD.MOV.U32 R74, RZ, RZ, R77'
    assert by_pc[0x9d90]['asm'] == 'FSEL R77, R69, RZ, P0'
    expected_red = ['LDTM.STAT.x32.MAX.F32 R86, R36, tmem[UR5]',
                    'LDTM.STAT.x32.MAX.F32 R77, R4, tmem[UR4+0x20]']
    expected_plain = ['LDTM.x32 R36, tmem[UR5]', 'LDTM.x32 R4, tmem[UR4+0x20]']
    for pc, red, plain in zip(MAX_LOAD_PCS, expected_red, expected_plain):
        assert by_pc[pc]['asm'] == red and od[pc]['asm'] == plain
        assert controls(by_pc[pc]) == controls(od[pc]), 'Real donor must have identical scheduling fields'
    z = zero_store_example
    assert z['asm'].startswith('STS ') and z['asm'].endswith(', RZ')
    assert (z['lo'] >> 32) & 255 == 255
    assert z['lo'] & 0xfff == by_pc[0x9c80]['lo'] & 0xfff == 0x388
    assert (by_pc[0x9c80]['lo'] >> 32) & 255 == 77
    packs = [x for x in xs if 0x9b00 <= x['pc'] < 0xae80 and x['asm'].startswith(PACK_PREFIX)]
    first = [x for x in packs if x['asm'].endswith(', RZ')]
    final = [x for x in packs if not x['asm'].endswith(', RZ')]
    assert len(packs) == 32 and len(first) == len(final) == 16
    assert {min(regset(x['asm'].split(',')[0])) for x in final} == set(range(4, 20))
    assert first[0]['pc'] == 0xa460 and first[-1]['pc'] == 0xaa60
    assert final[0]['pc'] == 0xa730 and final[-1]['pc'] == 0xabb0
    assert by_pc[0xabe0]['asm'] == 'STTM.x16 tmem[UR5], R4'
    assert by_pc[0xd2b0]['asm'] == 'USETMAXREG.DEALLOC.CTAPOOL 0x18'
    assert all(controls(x)['wrbar'] == controls(x)['rdbar'] == 7 for x in packs + [by_pc[MERGE_PC], by_pc[UPDATE_PC]])
    mov = by_pc[0xa270]
    assert mov['asm'] == 'MOV R85, 0x3d9df09d'
    assert (mov['lo'] >> 16) & 255 == 85 and mov['lo'] >> 32 == 0x3d9df09d
    nop = next(x for x in xs if x['asm'] == 'NOP' and controls(x)['wrbar'] == controls(x)['rdbar'] == 7)
    return first, final, mov, nop, od


def make_variants(xs, first, final, mov, nop, od):
    variants = []
    def append(arm, group, updates):
        ys = [dict(x) for x in xs]
        for y in updates: ys[y['pc'] // 16] = y
        variants.append(dict(arm=arm, group=group, instructions=ys))
    append('original', 'original', [])
    common_max = []
    x = xs[0x9c80 // 16]
    common_max.append(dict(x, lo=(x['lo'] & ~(255 << 32)) | (255 << 32), asm='STS [R75+0x2b800], RZ'))
    common_max += [make_mov(xs[0x9ca0 // 16], mov, 69, 0), make_mov(xs[0x9cb0 // 16], mov, 74, 0)]
    merge_nop = make_nop(xs[MERGE_PC // 16], nop)
    update_nop = make_nop(xs[UPDATE_PC // 16], nop)
    append('max0_ldred_keep', 'max0', common_max)
    append('max0_ldred_merge_nop', 'max0', common_max + [merge_nop])
    append('max0_ldred_merge_update_nop', 'max0', common_max + [merge_nop, update_nop])
    append('max0_load32_merge_update_nop', 'max0', common_max + [merge_nop, update_nop] + [od[p] for p in MAX_LOAD_PCS])
    common_p = [make_mov(x, mov, min(regset(x['asm'].split(',')[0])), 0x28282828) for x in final]
    append('pconst_pack16_keep', 'pconst', common_p)
    append('pconst_pack16_nop', 'pconst', common_p + [make_nop(x, nop) for x in first])
    return variants


def dataflow_audit(variants, first):
    by_arm = {v['arm']: v['instructions'] for v in variants}
    xs = by_arm['max0_ldred_keep']
    def span(a, b): return [x for x in xs if a <= x['pc'] <= b]
    paths = {
        'g0': span(0x9b00, 0x9c30) + span(0x9c40, 0x9cd0) + span(0x9d70, 0x9f50),
        'g1_cached': span(0x9b00, 0x9c30) + span(0x9ce0, 0x9cf0) + span(0x9d70, 0x9f50),
        'g1_first_read': span(0x9b00, 0x9c30) + span(0x9ce0, 0x9d60) + span(0x9d70, 0x9f50),
    }
    # Worst case: both reduction outputs and both software max destinations differ.
    forced = {0x9bc0: {86}, 0x9be0: {77}, MERGE_PC: {77}, UPDATE_PC: {77}}
    max_results = {}
    for label, path in paths.items():
        taint, sinks = divergence_walk(path, forced)
        assert not sinks and not taint, (label, sinks, taint)
        max_results[label] = dict(external_divergence_sinks=sinks, differing_registers_at_0x9f50=sorted(taint))
    px = by_arm['pconst_pack16_keep']
    forced = {x['pc']: regset(x['asm'].split(',')[0]) for x in first}
    region = [x for x in px if 0xa460 <= x['pc'] < 0xae80]
    taint, sinks = divergence_walk(region, forced)
    assert not sinks and not (taint & {68, 69, 74}), (sinks, taint)
    # Surviving differences are scratch half-packs. Check they are never read
    # before overwrite on another steady tile or on the untouched masked tail.
    kill_audit = {}
    for label, seq in {
        'next_steady': [x for x in px if 0x9b00 <= x['pc'] < 0xa460],
        'masked_tail': [x for x in px if 0xae80 <= x['pc'] < 0xd2b0],
    }.items():
        carry = set(taint)
        for x in seq:
            dst, src, _ = io_regs(x)
            assert not (src & carry), (label, hex(x['pc']), x['asm'], src & carry)
            carry -= dst
        # Upper scratch registers are deallocated after the softmax role exits;
        # any unreferenced survivors on the tail path cannot escape this role.
        if label == 'next_steady':
            # R102 is only read by the final pack that both arms replaced by
            # MOV. It can remain dead across the backedge without a reset.
            all_role_reads = set().union(*(io_regs(x)[1] for x in px if 0x9b00 <= x['pc'] < 0xd2b0))
            assert not (carry & all_role_reads), (label, carry & all_role_reads)
        else:
            assert all(r >= 24 for r in carry), (label, carry)
        kill_audit[label] = dict(no_read_of_divergent_scratch_before_overwrite=True,
                                 scratch_unused_at_scope_end=sorted(carry))
    return dict(max_paths=max_results, p_external_divergence_sinks=sinks,
                p_scratch_after_steady=sorted(taint), p_scratch_lifetime=kill_audit,
                scope='Bounded GPR divergence analysis; F32x2 and LDTM/STTM vector registers expanded. Max enumerates G0 and G1 cached/first-read paths; wait slow paths untouched.',
                limitations=['Not a full SASS interpreter or a proof of arbitrary concurrent execution',
                             'Common fixed outputs deliberately change attention; each matched group still requires repeated O/LSE digest equality and finite outputs',
                             'Synchronization, uniform/predicate control and masked-tail encodings are unchanged; output timing/overlap is allowed to differ'])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--baseline', type=Path, default=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8/b300_fa_ldred32'))
    ap.add_argument('--ordinary-baseline', type=Path, default=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8/b300_fa_load32_max'))
    ap.add_argument('--old-dir', type=Path, default=Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/ldred_model_20261127'))
    ap.add_argument('--out-dir', type=Path, default=Path(__file__).resolve().parent)
    ap.add_argument('--cuobjdump', default='/usr/local/cuda-13.0/bin/cuobjdump')
    ap.add_argument('--local-plan-only', action='store_true')
    args = ap.parse_args()
    old = json.loads((args.old_dir / 'binary_audit.json').read_text())
    xs = parse((args.old_dir / 'ldred32.sass').read_text())
    ordinary = parse((args.old_dir / 'load32_max.sass').read_text())
    proof_path = args.old_dir / 'barrier_handoff_boundary.sass'
    zero_store = next(x for x in parse(proof_path.read_text()) if x['asm'].startswith('STS ') and x['asm'].endswith(', RZ'))
    assert len(xs) == 4936 and all(x['pc'] == 16*i for i, x in enumerate(xs))
    first, final, mov, nop, od = select(xs, ordinary, zero_store)
    variants = make_variants(xs, first, final, mov, nop, od)
    flow = dataflow_audit(variants, first)
    pairs = [
        dict(a='max0_ldred_keep', b='max0_ldred_merge_nop', component='one two-half max merge FMNMX3', changed_pcs=[hex(MERGE_PC)]),
        dict(a='max0_ldred_merge_nop', b='max0_ldred_merge_update_nop', component='one G0 running-chain update FMNMX3', changed_pcs=[hex(UPDATE_PC)]),
        dict(a='max0_ldred_merge_update_nop', b='max0_load32_merge_update_nop', component='two LD.RED internal reductions versus real ordinary same-width loads', changed_pcs=[hex(p) for p in MAX_LOAD_PCS]),
        dict(a='pconst_pack16_keep', b='pconst_pack16_nop', component='16 first-stage FP8 half-pack conversions; final 16 conversions common-clamped', changed_pcs=[hex(x['pc']) for x in first]),
    ]
    for pair in pairs:
        a = next(v['instructions'] for v in variants if v['arm'] == pair['a'])
        b = next(v['instructions'] for v in variants if v['arm'] == pair['b'])
        assert [hex(x['pc']) for x, y in zip(a, b) if x != y] == pair['changed_pcs']
        pair['expected_runtime_digest_equal'] = True
    summary = dict(status='LOCAL_PLAN_ONLY' if args.local_plan_only else 'STATIC_PASS_RUNTIME_PENDING',
                   baseline_sha256=old['ldred32']['sha256'], ordinary_baseline_sha256=old['load32_max']['sha256'],
                   matched_pairs=pairs, dataflow_audit=flow,
                   ordinary_load_encoding_provenance=[dict(od[p]) for p in MAX_LOAD_PCS],
                   zero_sts_encoding_provenance=dict(file=str(proof_path), sha256=sha(proof_path.read_bytes()), instruction=zero_store),
                   common_max_pcs=[hex(p) for p in MAX_COMMON_PCS],
                   common_p_final_pack_pcs=[hex(x['pc']) for x in final],
                   runtime_requirements=['Run original golden and bounded smoke before timing modified arms',
                                         'Require finite O/LSE and identical digests within all four max0 arms and within the two pconst arms, multiple seeds/repeats',
                                         'All modified arms are deliberately invalid attention; retain golden errors without requiring accuracy pass',
                                         'Unset CUDA_DISABLE_PTX_JIT and CUDA_FORCE_PTX_JIT; verify actual native module by exact per-arm full function bytes',
                                         'No SourceCounters/globaltimer or automatic retries are introduced by this preparer'],
                   limitations=['Only the steady ResidualMask path changes; masked tail, all original waits/releases and memory transaction counts are preserved',
                                'max0 changes the common row-max chain and therefore correction behavior relative to original. Only matched max0 comparisons isolate the designated component',
                                'LD.RED versus load32 removes statistic writeback as well as internal reduction; it is not a standalone arithmetic max latency measurement',
                                'P pair removes only first-stage 16 of 32 conversions. Common MOV outputs remove final-stage conversion in both arms',
                                'NOP keeps issue slots, original stalls/wait masks and allocation; no compiler DCE, but no ideal code rescheduling either',
                                'The common STS operand change keeps its original read-barrier assignment; runtime pipeline/smoke verification remains mandatory'],
                   variants=[])
    if args.local_plan_only:
        summary['variants'] = [dict(arm=v['arm'], group=v['group'], changed_instructions=sum(x != y for x, y in zip(xs, v['instructions'])),
                                    function_text_sha256=sha(encode(v['instructions']))) for v in variants]
        print(json.dumps(summary, indent=2))
        return
    out = args.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / 'max_p_static_audit.json'
    assert not manifest.exists(), 'Inspect previous static preparation before rerun'
    assert all(not (out / ('max_p_' + v['arm'])).exists() for v in variants)
    raw = args.baseline.read_bytes()
    assert sha(raw) == old['ldred32']['sha256']
    donor_raw = args.ordinary_baseline.read_bytes()
    assert sha(donor_raw) == old['load32_max']['sha256']
    dump = lambda flag, path: subprocess.check_output([args.cuobjdump, flag, str(path)])
    base_sections = sections(dump('--dump-sass', args.baseline).decode())
    function = old['ldred32']['function']
    assert base_sections[function] == xs
    donor_sections = sections(dump('--dump-sass', args.ordinary_baseline).decode())
    assert donor_sections[old['load32_max']['function']] == ordinary
    assert donor_raw.count(encode(ordinary)) == 1
    for pc in MAX_LOAD_PCS:
        assert controls(xs[pc // 16]) == controls(od[pc])
    native_text = encode(xs)
    assert len(native_text) == 78976 and raw.count(native_text) == 1
    offset = raw.index(native_text)
    resources, ptx = dump('--dump-resource-usage', args.baseline), dump('--dump-ptx', args.baseline)
    for variant in variants:
        ys, arm = variant['instructions'], variant['arm']
        target = encode(ys)
        patched = raw[:offset] + target + raw[offset + len(native_text):]
        changes = []
        for x, y in zip(xs, ys):
            if x == y: continue
            assert controls(x) == controls(y)
            changes.append(dict(pc=hex(x['pc']), before=x['asm'], after=y['asm'],
                                before_lo=hex(x['lo']), before_hi=hex(x['hi']),
                                after_lo=hex(y['lo']), after_hi=hex(y['hi']), controls=controls(x)))
        allowed = {offset + int(c['pc'], 16) + j for c in changes for j in range(16)}
        diff = {i for i, (a, b) in enumerate(zip(raw, patched)) if a != b}
        assert len(patched) == len(raw) and diff <= allowed
        assert all(0x9bc0 <= int(c['pc'], 16) < 0xabe0 for c in changes)
        dst = out / ('max_p_' + arm)
        dst.write_bytes(patched); dst.chmod(0o755)
        got = dump('--dump-sass', dst).decode()
        expected = dict(base_sections); expected[function] = ys
        assert sections(got) == expected
        assert dump('--dump-resource-usage', dst) == resources and dump('--dump-ptx', dst) == ptx
        sass_path, text_path = dst.with_suffix('.sass'), dst.with_suffix('.function_text.bin')
        sass_path.write_text(got, encoding='utf-8'); text_path.write_bytes(target)
        summary['variants'].append(dict(arm=arm, group=variant['group'], filename=dst.name, sha256=sha(patched),
                                        text_filename=text_path.name, function_text_filename=text_path.name,
                                        function_text_sha256=sha(target), function_text_bytes=len(target),
                                        sass_filename=sass_path.name, changes=changes, changed_bytes=len(diff),
                                        all_other_file_bytes_identical=True, all_other_functions_identical=True,
                                        resources_identical=True, embedded_ptx_identical=True,
                                        scheduling_fields_identical=True))
    summary.update(function=function, function_file_offset=offset, original_function_text_sha256=sha(native_text))
    manifest.write_text(json.dumps(summary, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(dict(status=summary['status'], manifest=str(manifest),
                          variants=[dict(arm=v['arm'], changed_bytes=v['changed_bytes'], sha256=v['sha256']) for v in summary['variants']]), indent=2))


if __name__ == '__main__':
    main()
