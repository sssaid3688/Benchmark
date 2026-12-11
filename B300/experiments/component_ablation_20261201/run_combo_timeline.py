"""Combo timeline validation and NSYS capture. Default plan only; never NCU.

Each parent/policy/window gets an independent off/on ABBA. Full execution of
the native arithmetic requires FA golden; destructive controls require finite
diagnostics and identical outputs to their own validated timer-off control.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time
import traceback

P = Path(__file__).resolve().parent
PARENTS = ('native_publication_control', 'softmax_oneadd')
POLICIES = ('skip', 'execute')
VIEWS = ('off', 'early', 'late')
Q = 170100


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def name_of(row):
    return row['parent_arm'] + '_' + row['policy'] + '_' + row['view']


def validate_manifest(manifest, check_executables=True):
    assert manifest['status'] == 'STATIC_PASS_RUNTIME_PENDING'
    rows = {(x['parent_arm'], x['policy'], x['view']): x for x in manifest['variants']}
    assert len(rows) == len(manifest['variants']) == 12
    assert set(rows) == {(p, c, v) for p in PARENTS for c in POLICIES for v in VIEWS}
    for (parent, policy, view), row in rows.items():
        assert row['timer_enabled'] == (view != 'off')
        assert row['tile_count'] == 16 and row['first_tile'] == (128 if view == 'late' else 8)
        assert row['functions'] and row['guard_audit']
        assert all(row[field] for field in ('all_other_executable_bytes_identical', 'resources_identical', 'ptx_identical'))
        assert len(row['changed_bytes']) == len(row['changes']) == len(row['guard_audit']) == 2
        if view == 'off':
            assert row['off_policy_device_words_match_existing']
        if check_executables:
            assert sha(Path(row['executable']).read_bytes()) == row['sha256']
    return rows


def parse_output(text, row, q):
    from run_timeline_late import parse_output as parse_late
    view = row['view']
    result = parse_late(text, 'disabled' if view == 'off' else name_of(row), q,
                        dict(first_tile=row['first_tile'], count=row['tile_count']))
    if result.get('complete_window'):
        expected = int(row['policy'] == 'execute')
        assert result['correction_flags'] and all(x[3] == expected for x in result['correction_flags']), 'Actual rescale path disagrees with forced policy'
        keys = {tuple(x[:4]) for x in result['stamps']}
        first, count = row['first_tile'], row['tile_count']
        for peer in (0, 1):
            for role in (2, 6):
                for tile in range(first, first + count):
                    assert all((peer, role, tile, slot) in keys for slot in (0, 1, 2, 5, 6, 7, 8, 9))
                    assert all((peer, role, tile, slot) not in keys for slot in (3, 4)), 'Native-only exp subintervals must not be present'
    return result


def diagnostics(text, require_golden):
    from run_keep_score_load_nop import finite_diagnostics
    # Reuse the already checked diagnostic parser, not its experiment gates.
    assert 'SCORE_APPLICATION_EXIT' not in text
    result = finite_diagnostics(text.replace('COMBO_TIMELINE_APPLICATION_EXIT', 'SCORE_APPLICATION_EXIT'))
    if require_golden:
        assert result['application_exit'] == 0 and result['passed_O'] and result['passed_LSE'], 'Native/execute FA golden failed'
    result['normal_FA_golden_required'] = require_golden
    return result


def check_matrix_gates(manifest, matrix_path, gates_dir, base_dir, old_dir):
    from run_combo_counters import check_gates
    matrix = json.loads(matrix_path.read_text())
    assert matrix['status'] == 'STATIC_PREDICATE_PATCH_PASS_RUNTIME_PENDING'
    reference = json.loads((old_dir / 'binary_audit.json').read_text())['ldred32']['function']
    texts = {}
    for item in matrix['variants']:
        entry = item['functions'][reference]
        words = (matrix_path.parent / entry['text_filename']).read_bytes()
        assert sha(words) == entry['text_sha256'] and len(words) == entry['bytes']
        texts[item['arm']] = words
    gate_hashes = check_gates(matrix, sha(matrix_path.read_bytes()), gates_dir, texts, reference)
    smoke = json.loads((gates_dir / 'smoke.complete.json').read_text())
    oracle_path = base_dir / 'oracle.complete.json'
    assert smoke['base_gate_sha256']['oracle'] == sha(oracle_path.read_bytes())
    oracle = json.loads(oracle_path.read_text())
    assert oracle['status'] == 'PASS'
    for q in (129, 257, 8193):
        found = [x for x in oracle['results'] if x.get('arm') == 'softmax_oneadd' and x.get('q') == q]
        assert len(found) == 1 and found[0]['oracle_status'] == 'PASS'
    old = {(x['parent_arm'], x['policy']): x for x in matrix['variants']}
    for row in manifest['variants']:
        if row['view'] == 'off':
            item = old[row['parent_arm'], row['policy']]
            for symbol, entry in item['functions'].items():
                assert row['functions'][symbol]['text_sha256'] == entry['text_sha256'], 'Timer-off code differs from validated matrix'
    return smoke, old, gate_hashes


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--phase', choices=('smoke', 'perf'), default='smoke')
    ap.add_argument('--run', action='store_true')
    ap.add_argument('--exclusive-clock-window-confirmed', action='store_true')
    ap.add_argument('--clock-window-note', default='')
    ap.add_argument('--manifest', type=Path, default=P / 'combo_timeline_policy_build/policy_manifest.json')
    ap.add_argument('--matrix-manifest', type=Path, default=P / 'recompiled_corr_policy_v1/recompiled_corr_policy_static_audit.json')
    ap.add_argument('--matrix-gates-dir', type=Path, default=P / 'recompiled_corr_policy_runs')
    ap.add_argument('--base-runs-dir', type=Path, default=P / 'softmax_bypass_runs')
    ap.add_argument('--out-dir', type=Path, default=P / 'combo_timeline_runs')
    ap.add_argument('--old-dir', type=Path, default=P.parent / 'ldred_model_20261127')
    ap.add_argument('--cuobjdump', default='/usr/local/cuda/bin/cuobjdump')
    ap.add_argument('--nsys', default='nsys')
    args = ap.parse_args()
    plan = dict(status='RUN_REQUESTED' if args.run else 'PLAN_ONLY', phase=args.phase, GPU_requested=args.run,
                combos=[dict(parent_arm=p, policy=c) for p in PARENTS for c in POLICIES],
                smoke=[dict(q=129, views=list(VIEWS)), dict(q=8193, views=['off', 'early']), dict(q=18433, views=['off', 'late'])],
                smoke_processes=28, perf_processes=32, perf_q=Q, perf_order='off,on,on,off independently for each combo/window',
                warmup=10, iterations=10, NCU=False, SourceCounters=False,
                external_clock_task='Must have ended for the entire series; no queue/retry',
                semantics='Program spans, not asynchronous MMA execution; oneadd is uniform-P diagnostic, not FA')
    if not args.run:
        print(json.dumps(plan, indent=2)); return
    assert args.exclusive_clock_window_confirmed and args.clock_window_note.strip(), 'Root must confirm the complete exclusive clock window'
    assert sys.platform.startswith('linux')
    manifest = json.loads(args.manifest.read_text())
    variants = validate_manifest(manifest)
    matrix_smoke, matrix_arms, matrix_gate_hashes = check_matrix_gates(manifest, args.matrix_manifest, args.matrix_gates_dir, args.base_runs_dir, args.old_dir)
    digest_hashes = {name_of(x): x['sha256'] for x in variants.values()}
    manifest_hash = sha(args.manifest.read_bytes())
    out = args.out_dir.resolve(); out.mkdir(parents=True, exist_ok=True)
    assert not any((out / (phase + '.stopped.json')).exists() for phase in ('smoke', 'perf')), 'Retain and isolate stopped series; use a new directory'
    assert not any((out / (args.phase + suffix)).exists() for suffix in ('.started.json', '.complete.json', '.partial.json'))
    if args.phase == 'perf':
        smoke = json.loads((out / 'smoke.complete.json').read_text())
        assert smoke['status'] == 'PASS' and smoke['manifest_sha256'] == manifest_hash and smoke['binary_sha256'] == digest_hashes
        assert smoke['matrix_gate_sha256'] == matrix_gate_hashes and len(smoke['results']) == 28
    sys.path.insert(0, str(args.old_dir))
    from run_ablation import gpu_state, process_identity, kernel_times
    from run_p32_full import monitored_run_now
    from run_keep_score_load_nop import clock_state
    from prepare_allhw_exp import sass_sections, function_summary
    env = dict(os.environ, FA_OUTPUT_DIGEST='1', FA_VERIFY_DIAG='1')
    for variable in ('CUDA_DISABLE_PTX_JIT', 'CUDA_FORCE_PTX_JIT', 'FA_UNIFORM_DUMP_PREFIX'):
        env.pop(variable, None)
    initial_clock = clock_state()
    rows = []
    uniform_digests = {}
    write_json(out / (args.phase + '.started.json'), dict(plan=plan, manifest_sha256=manifest_hash,
        binary_sha256=digest_hashes, matrix_gate_sha256=matrix_gate_hashes, time=time.time(),
        clock_window_note=args.clock_window_note, clock_power_initial=initial_clock))

    def monitor(*arguments):
        state = gpu_state(*arguments)
        current = clock_state(); state['clock_power_config'] = current
        assert current['value'] == initial_clock['value'], 'Clock/power configuration changed; isolate this series'
        return state

    def app(row, q, verify=False, warm=0, iterations=1):
        return [row['executable'], '--b=1', '--h=16', f'--q={q}', f'--k={q}', '--d=128', '--mask=no',
                '--tensor_ring_buffers=1', f'--warmup_iterations={warm}', f'--iterations={iterations}'] + (['--verify'] if verify else [])

    def run(command, key, timeout):
        prefix = out / key
        assert not any(prefix.with_suffix(x).exists() for x in ('.log', '.sqlite', '.nsys-rep'))
        monitored_run_now(command, prefix, env, timeout, gpu_state=monitor, process_identity=process_identity)
        return prefix, prefix.with_suffix('.log').read_text()

    def save(row):
        rows.append(row); write_json(out / (args.phase + '.partial.json'), dict(plan=plan, results=rows))
        print('RECORDED', row['key'], flush=True)

    def check_uniform_policy(parent, q, digest):
        # Fixed max=0 makes forced execution a multiply-by-one body. The two
        # policies must preserve the same uniform-P result, including big Q.
        if parent == 'softmax_oneadd':
            if q not in uniform_digests: uniform_digests[q] = digest
            assert digest == uniform_digests[q], 'Oneadd output changed across O policy / timer configuration'

    try:
        # Pure CPU disassembly; no profiler is allowed to inspect timer kernels.
        for row in variants.values():
            text = subprocess.check_output([args.cuobjdump, '--dump-sass', row['executable']], text=True)
            actual = {name: function_summary(xs) for name, xs in sass_sections(text).items()}
            assert actual == row['functions'], 'Device words differ from policy manifest'
        if args.phase == 'smoke':
            for q, views in [(129, VIEWS), (8193, ('off', 'early')), (18433, ('off', 'late'))]:
                for parent in PARENTS:
                    for policy in POLICIES:
                        reference_digest = None
                        for view in views:
                            row = variants[parent, policy, view]
                            key = f'smoke_q{q}_{name_of(row)}'
                            command = [sys.executable, str(Path(__file__).resolve()), '--child'] + app(row, q, verify=True)
                            _, text = run(command, key, 600)
                            info = diagnostics(text, parent == 'native_publication_control' and policy == 'execute')
                            result = parse_output(text, row, q)
                            check_uniform_policy(parent, q, result['digests'])
                            if view == 'off':
                                reference_digest = result['digests']
                                if q in (129, 8193):
                                    old_arm = matrix_arms[parent, policy]['arm']
                                    previous = [x for x in matrix_smoke['results'] if x['arm'] == old_arm and x['q'] == q]
                                    assert len(previous) == 1 and previous[0]['digests'] == reference_digest
                            assert result['digests'] == reference_digest, 'Instrumented output differs from own policy/timer-off control'
                            save(dict(key=key, kind='smoke', q=q, parent_arm=parent, policy=policy, view=view,
                                      arm=name_of(row), **info, **result))
        else:
            large_digest = {}
            for parent in PARENTS:
                for policy in POLICIES:
                    for window in ('early', 'late'):
                        comparison = parent + '_' + policy + '_' + window
                        for position, view in enumerate(('off', window, window, 'off')):
                            row = variants[parent, policy, view]; key = f'perf_q{Q}_{comparison}_abba{position}'
                            prefix = out / key
                            command = [args.nsys, 'profile', '--trace=cuda', '--sample=none', '--cpuctxsw=none',
                                '--export=sqlite', '--output=' + str(prefix)] + app(row, Q, warm=10, iterations=10)
                            prefix, text = run(command, key, 900)
                            times, attributes, kernel = kernel_times(prefix.with_suffix('.sqlite'), 10)
                            assert len(times) == 10 and all(math.isfinite(t) and t > 0 for t in times)
                            assert 'ResidualMask' in kernel and 'VariableLength' not in kernel
                            result = parse_output(text, row, Q)
                            check_uniform_policy(parent, Q, result['digests'])
                            pair = (parent, policy)
                            if pair not in large_digest:
                                assert view == 'off'; large_digest[pair] = result['digests']
                            assert result['digests'] == large_digest[pair], 'Large-shape off/on or repetition output mismatch'
                            save(dict(key=key, kind='performance', q=Q, parent_arm=parent, policy=policy,
                                view=view, arm=name_of(row), comparison=comparison, window=window, position=position,
                                ms=times, best_ms=min(times), median_ms=statistics.median(times), attributes=attributes,
                                kernel=kernel, warmup=10, iterations=10, full_golden=False, **result))
        assert len(rows) == (28 if args.phase == 'smoke' else 32)
        write_json(out / (args.phase + '.complete.json'), dict(status='PASS', phase=args.phase, time=time.time(),
            manifest_sha256=manifest_hash, binary_sha256=digest_hashes, matrix_gate_sha256=matrix_gate_hashes,
            no_NCU=True, no_SourceCounters=True, exclusive_clock_window_confirmed=True,
            configured_clock_power_unchanged=True, clock_window_note=args.clock_window_note, results=rows))
        print('COMBO_TIMELINE_PHASE_COMPLETE', args.phase, flush=True)
    except BaseException as error:
        write_json(out / (args.phase + '.stopped.json'), dict(status='ISOLATED_INCOMPLETE', error=repr(error),
            time=time.time(), traceback=traceback.format_exc(), retained_rows=len(rows), automatic_retry=False))
        raise


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--child':
        result = subprocess.run(sys.argv[2:])
        print('COMBO_TIMELINE_APPLICATION_EXIT', result.returncode, flush=True)
        sys.exit(0)
    if '--opportunistic' in sys.argv:
        from run_combo_timeline_opportunistic import main as gap_main
        sys.argv.remove('--opportunistic')
        gap_main()
    else:
        main()
