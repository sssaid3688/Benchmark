"""Prepare a native-SASS row-sum x correction-policy 2x3 matrix, without CUDA.

The steady-loop 35 FADD2 row-sum instructions are either kept or replaced by
NOP with the original scheduling fields. Independently, the existing uniform
correction guard is native, always taken (skip), or never taken (execute).
Only the guard predicate nibble changes for the latter two policies. No source
recompilation or GPU operation is performed by this script.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import subprocess

from prepare_component_pilot import (
    CTRL_MASK, controls, encode, parse, sections, select_targets, sha,
)


GUARD_PC = 0x7d60
PRED_MASK = 15 << 12


def audit_guard(xs):
    by_pc = {x['pc']: x for x in xs}
    guard = by_pc[GUARD_PC]
    assert guard['asm'] == '@!P0 BRA 0x82f0'
    assert guard['lo'] == 0x0000000400608947
    assert guard['hi'] == 0x000fea0003800000
    assert (guard['lo'] >> 12) & 15 == 8
    assert controls(guard)['wrbar'] == controls(guard)['rdbar'] == 7
    expected = {
        0x7cf0: 'LDTM.x2 R4, tmem[UR4]',
        0x7d20: 'SYNCS.PHASECHK.TRANS64.TRYWAIT P1, [R0+URZ+0x2bd40], R7',
        0x7d30: 'FSETP.NEU.FTZ.AND P0, PT, R4, R5, PT',
        0x7d40: 'VOTE.ANY P0, P0',
        0x7d50: '@!P1 BRA 0x122e0',
        0x7d80: 'FADD.FTZ R75, R4, -R5',
        0x7db0: 'FMUL.FTZ R75, R75, UR9',
        0x7dd0: 'MUFU.EX2 R75, R75',
        0x82e0: 'FENCE.VIEW.ASYNC.T',
        0x82f0: 'SYNCS.ARRIVE.TRANS64.RED.A1T0 RZ, [R69+URZ], RZ',
        0x12310: '@!P1 BRA 0x122e0',
        0x12320: 'BRA 0x7d60',
    }
    for pc, asm in expected.items():
        assert by_pc[pc]['asm'] == asm, (hex(pc), by_pc[pc]['asm'])
    # The unconditional native branch is an encoding precedent for PT=7.
    assert (by_pc[0x12320]['lo'] >> 12) & 15 == 7
    assert (by_pc[0x12320]['lo'] & 0xfff) == (guard['lo'] & 0xfff)
    body = [x for x in xs if GUARD_PC < x['pc'] < 0x82f0]
    counts = Counter(x['asm'].split()[0] for x in body)
    assert counts == Counter({'R2UR': 4, 'FADD.FTZ': 1, 'FMUL.FTZ': 1,
                              'MUFU.EX2': 1, 'LDTM.x16': 8, 'FMUL2': 64,
                              'STTM.x16': 8, 'FENCE.VIEW.ASYNC.T': 1}), counts
    assert not any(x['asm'].startswith('@') for x in body)
    return guard, dict(
        guard_pc=hex(GUARD_PC), native_predicate='!P0', native_predicate_nibble=8,
        forced_skip_predicate='PT', forced_skip_predicate_nibble=7,
        forced_execute_predicate='!PT', forced_execute_predicate_nibble=15,
        native_lo=hex(guard['lo']), native_hi=hex(guard['hi']),
        controls=controls(guard), guarded_body_opcode_counts=dict(counts),
        guard_body_range='0x7d70..0x82e0 inclusive',
        o_ready_check='0x7d20 + 0x7d50; slow wait returns at 0x12320 to guard',
        factor_definition='R75 = ex2.ftz((R4 - R5) * UR9) at 0x7d80,0x7db0,0x7dd0',
        factor_inputs='R4/R5 from prior LDTM.x2; also consumed by original FSETP/VOTE',
        common_release='0x82f0 SYNCS.ARRIVE remains outside guarded body',
        safety='Both policies retain O-ready wait, stats release, O release, phases and loop control; execute retains original O store fence',
        golden_expectation='execute_sum_on should match native for valid finite data: unchanged old/new gives exp2(0)=1; runtime golden and exact digest required',
        caveats=['Equal -inf stats on padded rows produce NaN under forced execution; valid outputs must remain isolated from padding',
                 'Multiplication FTZ or signed-zero edge cases can make identity rescaling differ from skipping for extreme inputs',
                 'The !PT branch encoding is checked by cuobjdump; termination and runtime dependency behavior still require bounded smoke'])


def make_arm(xs, row_sum, nop, policy, row_sum_off):
    ys = [dict(x) for x in xs]
    changes = []
    for x in row_sum if row_sum_off else []:
        y = ys[x['pc'] // 16]
        y.update(lo=nop['lo'], hi=(nop['hi'] & ~CTRL_MASK) | (x['hi'] & CTRL_MASK), asm='NOP')
        assert controls(y) == controls(x)
        changes.append(dict(pc=hex(x['pc']), kind='row_sum_arithmetic_to_nop',
                            before=x['asm'], after=y['asm'], before_lo=hex(x['lo']),
                            after_lo=hex(y['lo']), before_hi=hex(x['hi']), after_hi=hex(y['hi']),
                            controls=controls(x)))
    if policy != 'native':
        x = xs[GUARD_PC // 16]
        y = ys[GUARD_PC // 16]
        pred = 7 if policy == 'skip' else 15
        y['lo'] = (x['lo'] & ~PRED_MASK) | (pred << 12)
        y['asm'] = 'BRA 0x82f0' if policy == 'skip' else '@!PT BRA 0x82f0'
        assert y['hi'] == x['hi']
        assert ((y['lo'] ^ x['lo']) & ~PRED_MASK) == 0
        assert controls(y) == controls(x)
        changes.append(dict(pc=hex(x['pc']), kind='correction_guard_predicate',
                            before=x['asm'], after=y['asm'], before_lo=hex(x['lo']),
                            after_lo=hex(y['lo']), before_hi=hex(x['hi']), after_hi=hex(y['hi']),
                            before_predicate_nibble=8, after_predicate_nibble=pred,
                            controls=controls(x)))
    changes.sort(key=lambda x: int(x['pc'], 16))
    assert [x['pc'] for x, y in zip(xs, ys) if x != y] == [int(c['pc'], 16) for c in changes]
    return ys, changes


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
    row_sum, _ = select_targets(snapshot)
    guard, guard_audit = audit_guard(snapshot)
    nop = next(x for x in snapshot if x['asm'] == 'NOP' and controls(x)['wrbar'] == controls(x)['rdbar'] == 7)
    planned = []
    for policy in ['native', 'skip', 'execute']:
        for off in [False, True]:
            arm = policy + '_sum_' + ('off' if off else 'on')
            ys, changes = make_arm(snapshot, row_sum, nop, policy, off)
            planned.append((arm, policy, off, ys, changes))
    if args.local_plan_only:
        print(json.dumps(dict(status='LOCAL_PLAN_ONLY', baseline_sha256=old['sha256'],
                              guard_audit=guard_audit, row_sum_count=len(row_sum),
                              variants=[dict(arm=a, policy=p, row_sum_off=o, changed_instructions=len(c),
                                             expected_function_sha256=sha(encode(y)))
                                        for a, p, o, y, c in planned]), indent=2))
        return
    out = args.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / 'corr_policy_static_audit.json'
    assert not manifest.exists(), 'Inspect existing manifest before rerun'
    for arm, *_ in planned:
        assert not (out / ('corr_policy_' + arm)).exists(), f'Arm already exists: {arm}'
    raw = args.baseline.read_bytes()
    assert sha(raw) == old['sha256'], 'Baseline changed: do not patch stale PCs'
    dump = lambda flag, path: subprocess.check_output([args.cuobjdump, flag, str(path)])
    base_sass = dump('--dump-sass', args.baseline).decode()
    base_sections = sections(base_sass)
    name = old['function']
    xs = base_sections[name]
    assert xs == snapshot
    native_text = encode(xs)
    assert len(native_text) == 78976 and raw.count(native_text) == 1
    offset = raw.index(native_text)
    resources = dump('--dump-resource-usage', args.baseline)
    ptx = dump('--dump-ptx', args.baseline)
    records = []
    texts = {}
    for arm, policy, off, ys, changes in planned:
        dst = out / ('corr_policy_' + arm)
        text = encode(ys)
        patched = raw[:offset] + text + raw[offset + len(native_text):]
        assert len(patched) == len(raw)
        changed = [i for i, (a, b) in enumerate(zip(raw, patched)) if a != b]
        allowed = {offset + x['pc'] + b for x in row_sum for b in range(16)} if off else set()
        if policy != 'native':
            allowed.add(offset + GUARD_PC + 1)
        assert set(changed) <= allowed
        if policy != 'native':
            assert patched[offset + GUARD_PC + 1] & 15 == raw[offset + GUARD_PC + 1] & 15
        dst.write_bytes(patched)
        dst.chmod(0o755)
        sass = dump('--dump-sass', dst).decode()
        expected = dict(base_sections)
        expected[name] = ys
        assert sections(sass) == expected, 'Disassembly differs from precise planned patch'
        assert dump('--dump-resource-usage', dst) == resources
        assert dump('--dump-ptx', dst) == ptx
        sass_path = dst.with_suffix('.sass')
        sass_path.write_text(sass, encoding='utf-8')
        text_path = dst.with_suffix('.function_text.bin')
        text_path.write_bytes(text)
        texts[arm] = text
        records.append(dict(arm=arm, policy=policy, row_sum_off=off,
                            filename=dst.name, sha256=sha(patched),
                            text_filename=text_path.name, function_text_filename=text_path.name,
                            function_text_sha256=sha(text), function_text_bytes=len(text),
                            sass_filename=sass_path.name, changes=changes,
                            changed_bytes=len(changed), changed_instructions=len(changes),
                            removed_arithmetic_count=35 if off else 0,
                            branch_predicate_only=policy != 'native',
                            all_other_file_bytes_identical=True, all_other_functions_identical=True,
                            resources_identical=True, embedded_ptx_identical=True,
                            scheduling_fields_identical=True))
    # Within each policy the same 35 arithmetic encodings are the only differences.
    allowed_sum = {x['pc'] + b for x in row_sum for b in range(16)}
    pair_audits = []
    for policy in ['native', 'skip', 'execute']:
        a, b = texts[policy + '_sum_on'], texts[policy + '_sum_off']
        diff = {i for i, (v, w) in enumerate(zip(a, b)) if v != w}
        assert diff <= allowed_sum
        assert a[GUARD_PC:GUARD_PC + 16] == b[GUARD_PC:GUARD_PC + 16]
        pair_audits.append(dict(policy=policy, same_guard_bytes=True,
                                only_35_row_sum_instruction_encodings_differ=True,
                                changed_bytes=len(diff)))
    result = dict(status='STATIC_PASS_RUNTIME_PENDING', baseline_sha256=sha(raw),
                  baseline_path=str(args.baseline), function=name,
                  function_file_offset=offset, original_function_text_sha256=sha(native_text),
                  full_function_bytes=len(native_text), guard_audit=guard_audit,
                  row_sum_target='35 bare FADD2 in ResidualMask steady loop, 0xa470..0xac20; tail unchanged',
                  comparison='Compare row_sum on/off within each correction policy. Fixed skip/execute eliminate data-dependent O-rescale execution-rate changes as an explanation.',
                  pair_audits=pair_audits,
                  runtime_requirements=[
                      'Unset CUDA_DISABLE_PTX_JIT and CUDA_FORCE_PTX_JIT; preparation kernels can need fallback. Match each NCU embedded native function against text_filename.',
                      'Bounded q129 smoke, then q8193; native_sum_on and execute_sum_on must pass golden and exact O/LSE digest equality before performance interpretation.',
                      'Other four arms are deliberately incorrect attention; check termination and finite valid outputs, report golden error without labeling them accuracy fixes.',
                      'Use identical Q/K/V seed, shape, launch count and warmup=10 across six arms; report timing spread and exact native provenance.',
                      'Force-skip and force-execute semantics must be confirmed by decoded guard; optional independent dynamic evidence must not silently combine failing profiler modes.'],
                  limitations=[
                      'This controls whether the entire conditional O-rescale body executes. It does not hold GPU overlap, cache pressure or timing constant; those are part of the measured effect.',
                      'Row_sum NOP keeps original PCs, issue slots, static stalls, wait masks and allocation. It is arithmetic-duty suppression, not ideal removal/rescheduling.',
                      'row_sum_off keeps masked-tail sum, final scalar sum and sum-rescale; output normalization changes and invalid/zero-dependent epilogue behavior needs reporting.',
                      'skip_sum_on is mathematically incorrect whenever the running row maximum changes; execute_sum_on is expected correct for valid finite inputs but must be tested.',
                      'The correction body has 8 LDTM.x16, 64 FMUL2, 8 STTM.x16 plus factor computation/fence per participating warp; forcing policy changes all this work together.',
                      'Exact runtime native selection and output behavior remain pending; this preparation script never launches CUDA.'],
                  variants=records)
    manifest.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(dict(status=result['status'], manifest=str(manifest),
                          variants=[{k: r[k] for k in ['arm', 'policy', 'row_sum_off', 'changed_bytes', 'sha256']} for r in records]), indent=2))


if __name__ == '__main__':
    main()
