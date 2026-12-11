"""Static-only native exp controls. No GPU code is executed by this script.

Polynomial matched pair: both arms replace the 12 final reconstruction LEAs
with MOV 1.0f. The treatment additionally NOPs 48 polynomial-body arithmetic
instructions. All other bytes match between the pair. Runtime pair digest
equality and finite output are required before interpreting performance.

Hardware pilot: predicate off only the 48 in-place point-exp MUFUs. Four
out-of-place point-exp MUFUs and both rescale mechanisms remain unchanged.
Predicated-off scoreboard handling is not assumed verified until a bounded
smoke completes; this is deliberately not called a full exp removal.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess

from prepare_component_pilot import CTRL_MASK, controls, encode, parse, sections, sha


FINAL_POLY_PCS = [0xa540, 0xa640, 0xa670, 0xa680, 0xa830, 0xa8b0,
                  0xa980, 0xa9a0, 0xa9c0, 0xa9e0, 0xaa00, 0xaa20]


def select(xs):
    poly = [x for x in xs if 0x9dc0 <= x['pc'] < 0xab00 and
            x['asm'].startswith(('FMNMX.FTZ ', 'FADD2.FTZ', 'FFMA2.FTZ '))]
    ends = [x for x in xs if x['pc'] in FINAL_POLY_PCS]
    assert Counter(x['asm'].split()[0] for x in poly) == Counter({
        'FMNMX.FTZ': 12, 'FADD2.FTZ.RM': 6, 'FADD2.FTZ': 12, 'FFMA2.FTZ': 18})
    assert [x['pc'] for x in ends] == FINAL_POLY_PCS
    assert all(x['asm'].startswith('LEA R') and x['asm'].endswith(', 0x17') for x in ends)
    assert all(controls(x)['wrbar'] == controls(x)['rdbar'] == 7 for x in poly + ends)
    point_exp = [x for x in xs if 0x9b00 <= x['pc'] < 0xae80 and x['asm'].startswith('MUFU.EX2 ')]
    assert len(point_exp) == 52
    inplace, other = [], []
    for x in point_exp:
        m = re.fullmatch(r'MUFU.EX2 (R\d+), (R\d+)', x['asm'])
        assert m
        (inplace if m[1] == m[2] else other).append(x)
    assert len(inplace) == 48 and [x['pc'] for x in other] == [0xa390, 0xa3a0, 0xa560, 0xa5e0]
    assert all((x['lo'] >> 12) & 15 == 7 for x in poly + ends + inplace)
    return poly, ends, inplace, other


def polynomial_local_defuse(xs, poly, ends):
    """Bounded straight-line register-divergence audit, not full SASS semantics.

Marks every deleted arithmetic destination different, propagates through
register operations, clears at common constant outputs. Must reach no P,
row-sum, max, branch, vote, synchronization or memory sink in this region.
"""
    def regs(arg):
        found = set()
        for m in re.finditer(r'(?<![A-Z])R(\d+)([^,\]\s]*)', arg):
            v = int(m[1]); found.add(v)
            if '.F32x2' in m[2]: found.add(v + 1)
        return found
    changed = {x['pc'] for x in poly}; repairs = {x['pc'] for x in ends}
    taint, sinks = set(), []
    for x in xs:
        if not 0x9dc0 <= x['pc'] < 0xae20: continue
        asm = re.sub(r'^@!?\w+\s+', '', x['asm'])
        op = asm.split()[0]; args = asm[len(op):].strip().split(',')
        src = regs(','.join(args[1:])); dst = regs(args[0]) if args else set()
        if op.startswith(('FADD2', 'FFMA2', 'FMUL2')) and dst: dst |= {min(dst) + 1}
        if op.startswith(('STTM', 'STS')):
            src = regs(asm); dst = set()
            m = re.search(r'STTM.x(\d+).*?, R(\d+)', asm)
            if m: src |= set(range(int(m[2]), int(m[2]) + int(m[1])))
        if x['pc'] in repairs: src = set()
        if src & taint and op.startswith(('F2FP', 'STTM', 'STS', 'BRA', 'FSETP', 'VOTE', 'MUFU', 'SYNCS')):
            sinks.append(dict(pc=hex(x['pc']), asm=asm, divergent_inputs=sorted(src & taint)))
        if x['pc'] in changed:
            taint |= dst
        elif dst:
            incoming = bool(src & taint); taint -= dst
            if incoming: taint |= dst
    assert not sinks, sinks
    assert not (taint & {68, 69, 74}), 'Persistent row_sum / max chain must be equal'
    return dict(scope='straight-line dataflow 0x9dc0..0xae20, F32x2 expanded',
                external_divergence_sinks=sinks, persistent_sum_and_max_registers_not_tainted=True,
                scratch_at_exit=sorted(taint),
                limitation='Auxiliary local def-use check, not a complete instruction interpreter; runtime pair digests remain mandatory')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--baseline', type=Path, default=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8/b300_fa_ldred32'))
    ap.add_argument('--old-dir', type=Path, default=Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/ldred_model_20261127'))
    ap.add_argument('--out-dir', type=Path, default=Path(__file__).resolve().parent)
    ap.add_argument('--cuobjdump', default='/usr/local/cuda-13.0/bin/cuobjdump')
    ap.add_argument('--local-plan-only', action='store_true')
    args = ap.parse_args()
    old = json.loads((args.old_dir / 'binary_audit.json').read_text(encoding='utf-8'))['ldred32']
    snapshot = parse((args.old_dir / 'ldred32.sass').read_text(encoding='utf-8'))
    assert len(snapshot) == 4936 and all(x['pc'] == i * 16 for i, x in enumerate(snapshot))
    poly, ends, inplace, other = select(snapshot)
    defuse = polynomial_local_defuse(snapshot, poly, ends)
    plan = dict(polynomial_internal_counts=dict(Counter(x['asm'].split()[0] for x in poly)),
                common_reconstruction_pcs=[hex(x['pc']) for x in ends],
                hw_inplace_predoff_count=len(inplace),
                hw_preserved_out_of_place=[dict(pc=hex(x['pc']), asm=x['asm']) for x in other],
                defuse=defuse)
    if args.local_plan_only:
        print(json.dumps(dict(status='LOCAL_PLAN_ONLY', **plan), indent=2)); return
    out = args.out_dir.resolve(); out.mkdir(parents=True, exist_ok=True)
    manifest = out / 'exp_pilot_static_audit.json'
    assert not manifest.exists(), 'Inspect existing records before a rerun'
    raw = args.baseline.read_bytes(); assert sha(raw) == old['sha256']
    dump = lambda flag, path: subprocess.check_output([args.cuobjdump, flag, str(path)])
    base_sass = dump('--dump-sass', args.baseline).decode()
    base_sections = sections(base_sass); name = old['function']; xs = base_sections[name]
    assert xs == snapshot
    native_text = encode(xs); assert len(native_text) == 78976 and raw.count(native_text) == 1
    offset = raw.index(native_text)
    resources = dump('--dump-resource-usage', args.baseline); ptx = dump('--dump-ptx', args.baseline)
    nop = next(x for x in xs if x['asm'] == 'NOP' and controls(x)['wrbar'] == controls(x)['rdbar'] == 7)
    mov = xs[0xa270 // 16]
    assert mov['asm'] == 'MOV R85, 0x3d9df09d'
    assert (mov['lo'] >> 16) & 255 == 85 and mov['lo'] >> 32 == 0x3d9df09d
    assert controls(mov)['wrbar'] == controls(mov)['rdbar'] == 7
    arms = [('original', False, False, False),
            ('poly_const_output_compute_kept', True, False, False),
            ('poly_const_output_arithmetic_nop', True, True, False),
            ('hw_exp48_predoff', False, False, True)]
    records, outputs = [], {}
    for arm, const_output, poly_off, hw_off in arms:
        dst = out / ('exp_pilot_' + arm); assert not dst.exists()
        ys = [dict(x) for x in xs]; reasons = {}
        if const_output:
            for x in ends:
                y = ys[x['pc'] // 16]
                register = int(re.match(r'LEA R(\d+),', x['asm'])[1])
                y.update(lo=(mov['lo'] & ~((0xffffffff << 32) | (255 << 16))) |
                            (0x3f800000 << 32) | (register << 16),
                         hi=(mov['hi'] & ~CTRL_MASK) | (x['hi'] & CTRL_MASK),
                         asm=f'MOV R{register}, 0x3f800000')
                assert controls(y) == controls(x)
                reasons[x['pc']] = 'common final software-exp output forced to finite FP32 1.0'
        if poly_off:
            for x in poly:
                y = ys[x['pc'] // 16]
                y.update(lo=nop['lo'], hi=(nop['hi'] & ~CTRL_MASK) | (x['hi'] & CTRL_MASK), asm='NOP')
                assert controls(y) == controls(x)
                reasons[x['pc']] = 'suppress software-exp internal arithmetic only'
        if hw_off:
            for x in inplace:
                y = ys[x['pc'] // 16]
                y.update(lo=x['lo'] | (8 << 12), asm='@!PT ' + x['asm'])
                assert y['lo'] ^ x['lo'] == 1 << 15 and y['hi'] == x['hi']
                reasons[x['pc']] = 'always-false predicate on in-place point-exp; retain finite exponent argument'
        changes = [dict(pc=hex(x['pc']), before=x['asm'], after=y['asm'],
                        reason=reasons[x['pc']], controls=controls(x),
                        before_lo=hex(x['lo']), before_hi=hex(x['hi']),
                        after_lo=hex(y['lo']), after_hi=hex(y['hi']))
                   for x, y in zip(xs, ys) if x != y]
        text = encode(ys); patched = raw[:offset] + text + raw[offset + len(native_text):]
        allowed = {offset + pc + j for pc in reasons for j in range(16)}
        changed_bytes = [i for i, (a, b) in enumerate(zip(raw, patched)) if a != b]
        assert len(patched) == len(raw) and all(i in allowed for i in changed_bytes)
        assert len(changes) == len(reasons)
        if hw_off: assert len(changed_bytes) == 48
        dst.write_bytes(patched); dst.chmod(0o755)
        sass = dump('--dump-sass', dst).decode()
        expected = dict(base_sections); expected[name] = ys
        assert sections(sass) == expected
        assert dump('--dump-resource-usage', dst) == resources
        assert dump('--dump-ptx', dst) == ptx
        dst.with_suffix('.sass').write_text(sass, encoding='utf-8')
        text_file = dst.with_suffix('.function_text.bin'); text_file.write_bytes(text)
        outputs[arm] = (patched, ys)
        records.append(dict(arm=arm, filename=dst.name, sha256=sha(patched),
                            text_filename=text_file.name, function_text_sha256=sha(text),
                            function_text_bytes=len(text), changes=changes,
                            changed_instructions=len(changes), changed_bytes=len(changed_bytes),
                            all_non_target_bytes_identical=True, all_other_functions_identical=True,
                            resources_and_ptx_identical=True, all_scheduling_fields_preserved=True))
    a, ax = outputs['poly_const_output_compute_kept']; b, bx = outputs['poly_const_output_arithmetic_nop']
    diffs = [(x, y) for x, y in zip(ax, bx) if x != y]
    assert [x['pc'] for x, y in diffs] == [x['pc'] for x in poly]
    assert all(y['asm'] == 'NOP' and controls(x) == controls(y) for x, y in diffs)
    pair_allowed = {offset + x['pc'] + j for x in poly for j in range(16)}
    assert all(i in pair_allowed for i, (u, v) in enumerate(zip(a, b)) if u != v)
    result = dict(status='STATIC_PASS_RUNTIME_PENDING', baseline_sha256=sha(raw),
                  function=name, function_file_offset=offset, full_function_bytes=len(native_text),
                  plan=plan, variants=records,
                  polynomial_matched_pair=dict(arms=['poly_const_output_compute_kept', 'poly_const_output_arithmetic_nop'],
                                               only_pair_differences='48 arithmetic instructions to schedule-preserving NOP',
                                               expected_runtime_O_LSE_digests_identical=True,
                                               common_output='12 software-exp values/row/steady tile forced to FP32 1.0'),
                  runtime_requirements=['Unset both CUDA_DISABLE_PTX_JIT and CUDA_FORCE_PTX_JIT in all arms',
                                        'Native baseline golden required; all ablated outputs are intentionally non-attention',
                                        'For polynomial pair require identical O/LSE digests and finite outputs, per seed/shape/repeat',
                                        'Before hardware-predicate timings, run one bounded smoke with at least one steady tile (S=129 or257), then S=8193; verify normal termination and finite output',
                                        'Always-false MUFU scoreboard semantics are a pending runtime smoke question, not proven by the CVT predicate precedent',
                                        'NCU report for each arm must contain exact expected full function text; static cuobjdump predicate support alone does not prove execution'],
                  limitations=['Hardware pilot suppresses 48 of52 point MUFUs; four out-of-place MUFUs, software exp and both rescale mechanisms remain',
                               'The remaining4 MUFUs must not be predicate-disabled without defining their destinations; R94/R95 are not defined earlier in the steady iteration',
                               'Polynomial comparison uses a common forced-output diagnostic baseline; it is not a correct FA optimization',
                               'NOP and false-predicate instructions retain PCs, issue slots, original stalls, waits and register allocation',
                               'Only steady unmasked ResidualMask loop modified; masked tail remains native',
                               'Hardware-predicate arm changes P/row_sum/O values; max chain and correction trigger inputs remain unchanged by source dataflow',
                               'Polynomial def-use audit is bounded and cannot replace runtime output equality',
                               'No GPU execution is performed by this preparation script'])
    manifest.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(dict(status=result['status'], variants=[{k: r[k] for k in ['arm', 'changed_instructions', 'changed_bytes', 'sha256']} for r in records]), indent=2))


if __name__ == '__main__':
    main()
