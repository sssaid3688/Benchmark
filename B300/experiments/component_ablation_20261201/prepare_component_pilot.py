"""Static-only native FA component-duty patches; this script never launches CUDA.

Run on B300 after copying this script into the new experiment directory.
NOPs keep PCs and original scheduling fields: this measures arithmetic duty,
not the full benefit of deleting and rescheduling a software component.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess


def sha(data):
    return hashlib.sha256(data).hexdigest()


PAT = re.compile(r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/')
CTRL_MASK = ((1 << 17) - 1) << 41


def parse(text):
    return [dict(pc=int(m[1], 16), asm=m[2].strip(), lo=int(m[3], 16), hi=int(m[4], 16))
            for m in PAT.finditer(text)]


def sections(text):
    parts = text.split('Function :')[1:]
    result = {part.splitlines()[0].strip(): parse(part) for part in parts}
    assert len(result) == len(parts), 'Duplicate function names require explicit ELF/module selection'
    return result


def encode(xs):
    return b''.join(struct.pack('<QQ', x['lo'], x['hi']) for x in xs)


def controls(x):
    hi = x['hi']
    return dict(stall=(hi >> 41) & 15, yield_raw=(hi >> 45) & 1,
                wrbar=(hi >> 46) & 7, rdbar=(hi >> 49) & 7, wait_mask=(hi >> 52) & 63)


def select_targets(xs):
    row_sum = [x for x in xs if 0x9b00 <= x['pc'] < 0xae80 and x['asm'].startswith('FADD2 ')]
    correction = [x for x in xs if 0x7e00 <= x['pc'] <= 0x82c0 and x['asm'].startswith('FMUL2 ')]
    assert len(row_sum) == 35 and (row_sum[0]['pc'], row_sum[-1]['pc']) == (0xa470, 0xac20)
    assert len(correction) == 64 and (correction[0]['pc'], correction[-1]['pc']) == (0x7e00, 0x82c0)
    by_pc = {x['pc']: x for x in xs}
    assert by_pc[0x7d60]['asm'] == '@!P0 BRA 0x82f0'
    assert by_pc[0xac40]['asm'] == 'FADD.FTZ R68, R46, R47'
    for x in row_sum + correction:
        assert controls(x)['wrbar'] == controls(x)['rdbar'] == 7
        assert not x['asm'].startswith('@'), 'This pilot only supports unconditional arithmetic'
    for x in correction:
        # NOP is an identity on O: the original multiply writes the same pair
        # that its third operand reads. No replacement MOV is required.
        m = re.fullmatch(r'FMUL2 (R\d+), R75(?:\.reuse)?\.F32, (R\d+)\.F32x2\.HI_LO', x['asm'])
        assert m and m[1] == m[2], x
    return row_sum, correction


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--baseline', type=Path, default=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8/b300_fa_ldred32'))
    ap.add_argument('--old-dir', type=Path, default=Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/ldred_model_20261127'))
    ap.add_argument('--out-dir', type=Path, default=Path(__file__).resolve().parent)
    ap.add_argument('--cuobjdump', default='/usr/local/cuda-13.0/bin/cuobjdump')
    ap.add_argument('--local-plan-only', action='store_true', help='Inspect archived SASS only; never produce runnable binaries')
    args = ap.parse_args()
    old = json.loads((args.old_dir / 'binary_audit.json').read_text(encoding='utf-8'))['ldred32']
    snapshot = parse((args.old_dir / 'ldred32.sass').read_text(encoding='utf-8'))
    assert len(snapshot) == 4936 and all(x['pc'] == i * 16 for i, x in enumerate(snapshot))
    row_sum, correction = select_targets(snapshot)
    if args.local_plan_only:
        print(json.dumps(dict(status='LOCAL_PLAN_ONLY', baseline_sha256=old['sha256'],
                              row_sum_count=len(row_sum), correction_count=len(correction),
                              row_sum_pcs=[hex(x['pc']) for x in row_sum],
                              correction_pcs=[hex(x['pc']) for x in correction],
                              all_target_write_read_barriers_are_7=True), indent=2))
        return

    out = args.out_dir.resolve()
    out.mkdir(parents=True, exist_ok=True)
    manifest = out / 'pilot_static_audit.json'
    assert not manifest.exists(), 'Inspect existing manifest before any rerun'
    raw = args.baseline.read_bytes()
    assert sha(raw) == old['sha256'], 'Baseline executable changed; re-audit instead of patching unknown code'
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
    nop = next(x for x in xs if x['asm'] == 'NOP' and controls(x)['wrbar'] == controls(x)['rdbar'] == 7)
    arms = [('original', []), ('row_sum_add_nop', row_sum), ('corr_mul_nop', correction),
            ('row_sum_add_and_corr_mul_nop', row_sum + correction)]
    records = []
    for arm, targets in arms:
        dst = out / ('component_pilot_' + arm)
        assert not dst.exists(), f'Refusing to replace {dst}'
        ys = [dict(x) for x in xs]
        changes = []
        for x in targets:
            y = ys[x['pc'] // 16]
            y.update(lo=nop['lo'], hi=(nop['hi'] & ~CTRL_MASK) | (x['hi'] & CTRL_MASK), asm='NOP')
            assert controls(y) == controls(x)
            changes.append(dict(pc=hex(x['pc']), before=x['asm'], after='NOP',
                                before_lo=hex(x['lo']), before_hi=hex(x['hi']),
                                after_lo=hex(y['lo']), after_hi=hex(y['hi']), controls=controls(x)))
        text = encode(ys)
        patched = raw[:offset] + text + raw[offset + len(native_text):]
        assert len(patched) == len(raw)
        actual_changed_bytes = [i for i, (a, b) in enumerate(zip(raw, patched)) if a != b]
        permitted = {offset + x['pc'] + j for x in targets for j in range(16)}
        assert all(i in permitted for i in actual_changed_bytes)
        assert [x['pc'] for x, y in zip(xs, ys) if x != y] == sorted(x['pc'] for x in targets)
        dst.write_bytes(patched)
        dst.chmod(0o755)
        sass = dump('--dump-sass', dst).decode()
        expected_sections = dict(base_sections)
        expected_sections[name] = ys
        assert sections(sass) == expected_sections
        assert dump('--dump-resource-usage', dst) == resources
        assert dump('--dump-ptx', dst) == ptx
        sass_path = dst.with_suffix('.sass')
        sass_path.write_text(sass, encoding='utf-8')
        text_path = dst.with_suffix('.function_text.bin')
        text_path.write_bytes(text)
        records.append(dict(arm=arm, filename=dst.name, sha256=sha(patched),
                            text_filename=text_path.name,
                            function_text_filename=text_path.name, function_text_sha256=sha(text),
                            function_text_bytes=len(text), sass_filename=sass_path.name,
                            removed_arithmetic_count=len(targets), changed_bytes=len(actual_changed_bytes),
                            changes=changes, all_other_file_bytes_identical=True,
                            all_other_functions_identical=True, resources_identical=True,
                            embedded_ptx_identical=True, scheduling_fields_identical=True,
                            opcode_counts=dict(Counter(x['asm'].split()[0] for x in ys))))
    result = dict(status='STATIC_PASS_RUNTIME_PENDING', baseline_sha256=sha(raw),
                  baseline_path=str(args.baseline), function=name, function_file_offset=offset,
                  original_function_text_sha256=sha(native_text), full_function_bytes=len(native_text),
                  target_regions=dict(row_sum='ResidualMask unmasked loop, 35 bare FADD2, 0xa470..0xac20',
                                      correction='Conditional rescale body, 64 in-place FMUL2, 0x7e00..0x82c0'),
                  preserved_items=['score LDTM.STAT and row-max chain', 'softmax hardware and polynomial exp2',
                                   'FP8 P conversion and STTM', 'row-sum rescale and final scalar FADD at 0xac40',
                                   'masked-tail softmax arithmetic', 'O TMEM loads/stores and rescale EX2',
                                   'correction vote and branch operands', 'final output epilogue',
                                   'all synchronization/phase/commit instructions', 'all PC/control/resource/PTX bytes outside target opcode fields'],
                  runtime_requirements=['No ablated arm is a mathematically valid attention kernel',
                                        'Require native baseline golden; ablated arms need termination/finite-output checks, not a misleading golden-pass claim',
                                        'Unset CUDA_DISABLE_PTX_JIT and CUDA_FORCE_PTX_JIT for all arms because preparation kernels can require PTX fallback; verify each arm in NCU by its exact full native function text',
                                        'Collect rescale-path execution evidence if using dynamic-count assertions',
                                        'Do not patch a new binary by stale PC positions; all hashes and disassembly assertions are mandatory'],
                  limitations=['NOP keeps issue slots, static stalls, wait masks and register allocation; this is arithmetic-duty suppression, not ideal removal/rescheduling',
                               'row_sum changes affect later row_sum arithmetic and final normalization inputs; final zero/NaN-sensitive behavior can differ and must be reported',
                               'O values change but do not feed QK scores or the max-derived correction branch; only arithmetic is removed from the conditional body',
                               'The scalar row-sum finish and its rescale remain, so row_sum_add_nop is not removal of the entire row_sum component',
                               'Native register reuse bits outside the control field disappear on target NOPs; non-target instruction encodings remain identical',
                               'No proof of dynamic timing equivalence beyond explicit non-target bytes; this script performs no GPU execution'],
                  variants=records)
    manifest.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(dict(status=result['status'], variants=[{k: r[k] for k in ['arm', 'removed_arithmetic_count', 'changed_bytes', 'sha256']} for r in records]), indent=2))


if __name__ == '__main__':
    main()
