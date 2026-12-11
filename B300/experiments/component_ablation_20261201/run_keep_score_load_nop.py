"""Bounded KEEP64 score-load NOP validation; default prints a plan, never queues.

Independent smoke/oracle/identity gates. Only same-parent KEEP/NOP timings are
compared. This script neither compiles nor changes binaries or device settings.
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
PARENTS = ['softmax_oneadd', 'softmax_bypass']
POLICIES = ['keep', 'nop']
SMOKE_Q = [128, 256, 257, 8193]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def clock_state():
    fields = 'clocks.applications.graphics,clocks.applications.memory,enforced.power.limit'
    value = subprocess.check_output(['nvidia-smi', '--query-gpu=' + fields,
                                     '--format=csv,noheader,nounits'], text=True).strip()
    assert value
    return dict(fields=fields, value=value, time=time.time())


def finite_diagnostics(text):
    rows = re.findall(r'\[FA_DIAG\] (\S+) candidate_nonfinite=(\d+) reference_nonfinite=(\d+) first_index=(\d+)', text)
    assert len(rows) == 2 and {row[0] for row in rows} == {'O', 'LSE'}
    assert all(int(a) == int(b) == 0 for _, a, b, _ in rows), 'Nonfinite candidate/reference'
    exits = re.findall(r'SCORE_APPLICATION_EXIT (-?\d+)', text)
    assert len(exits) == 1 and int(exits[0]) in (0, 1, 255)
    if int(exits[0]):
        assert '[FAIL]' in text and ('passed_O: 0' in text or 'passed_LSE: 0' in text)
    errors = re.findall(r'(O|lse) max_diff:([^,]+), mean_diff:([^\s]+)', text)
    assert len(errors) == 2
    errors = {name: dict(max_diff=float(mx), mean_diff=float(mean)) for name, mx, mean in errors}
    assert all(math.isfinite(value) for row in errors.values() for value in row.values())
    return dict(finite=True, application_exit=int(exits[0]), normal_FA_golden_required=False,
                passed_O='passed_O: 1' in text, passed_LSE='passed_LSE: 1' in text, errors=errors)


def validate_manifest(manifest, directory, check_executables=True):
    assert manifest['status'] == 'STATIC_ONLY_SCOREBOARD_RUNTIME_UNPROVEN'
    assert manifest['GPU_launches'] == 0 and manifest['host_export_variants_included']
    assert manifest['host_export_all_functions_match_corresponding_benchmark']
    variants = {(row['parent_arm'], row['policy'], row['export']): row for row in manifest['variants']}
    assert len(variants) == len(manifest['variants']) == 8
    assert set(variants) == {(p, s, e) for p in PARENTS for s in POLICIES for e in (False, True)}
    texts = {}
    for (parent, policy, exported), row in variants.items():
        assert row['binary_kind'] == ('host_export' if exported else 'benchmark')
        if check_executables:
            assert sha(Path(row['executable']).read_bytes()) == row['sha256']
        assert all(row[key] is True for key in ['all_bytes_outside_target_slots_identical',
            'all_untargeted_instructions_identical', 'unselected_functions_identical', 'embedded_ptx_identical',
            'resources_identical', 'target_stall_yield_wait_rdbar_preserved',
            'no_write_barrier_producing_NOP_generated', 'instruction_addresses_and_count_identical'])
        assert row['patched_instruction_slots'] == (6 if policy == 'nop' else 0)
        assert row['removed_write_barriers'] == (3 if policy == 'nop' else 0)
        assert len(row['functions']) == 2
        for mask in ('NoMask', 'ResidualMask'):
            names = [name for name in row['functions'] if mask in name and 'VariableLength' not in name]
            assert len(names) == 1
            name = names[0]; entry = row['functions'][name]
            words = (directory / entry['text_filename']).read_bytes()
            assert len(words) == entry['bytes'] and len(words) % 16 == 0
            assert sha(words) == entry['text_sha256'] == row['all_device_function_text_sha256'][name]
            texts[row['arm'], mask] = (name, words)
    for parent in PARENTS:
        for policy in POLICIES:
            benchmark, export = variants[parent, policy, False], variants[parent, policy, True]
            assert benchmark['all_device_function_text_sha256'] == export['all_device_function_text_sha256']
    return variants, texts


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--phase', required=True, choices=['smoke', 'oracle', 'identity', 'perf', 'longperf'])
    ap.add_argument('--run', action='store_true')
    ap.add_argument('--exclusive-clock-window-confirmed', action='store_true')
    ap.add_argument('--clock-window-note', default='')
    ap.add_argument('--manifest', type=Path, default=P / 'keep_score_load_nop_v1/keep_score_load_nop_static_audit.json')
    ap.add_argument('--out-dir', type=Path, default=P / 'keep_score_load_nop_runs')
    ap.add_argument('--old-dir', type=Path, default=P.parent / 'ldred_model_20261127')
    ap.add_argument('--ncu', default='/opt/nvidia/nsight-compute/2025.3.1/ncu')
    ap.add_argument('--nsys', default='nsys')
    args = ap.parse_args()
    plan = dict(phase=args.phase, GPU_execution_requested=args.run, parents=PARENTS, policies=POLICIES,
                smoke_q=SMOKE_Q, oracle_q=SMOKE_Q, identity_q=[256, 257],
                performance_q=[510300] if args.phase == 'longperf' else [8193, 170100],
                performance_order='KEEP,NOP,NOP,KEEP separately within each parent', warmup=10, iterations=10,
                measurement_processes={'smoke':16, 'oracle':16, 'identity':8, 'perf':16, 'longperf':8}[args.phase],
                gates='Only this manifest/series: smoke -> oracle -> identity -> perf -> optional longperf',
                SourceCounters=False, no_automatic_wait_or_retry=True,
                external_clock_task_must_be_ended_or_paused=True)
    if not args.run:
        print(json.dumps(plan, indent=2)); return
    assert args.exclusive_clock_window_confirmed and args.clock_window_note.strip(), 'Confirm the entire exclusive clock window before --run'
    assert sys.platform.startswith('linux')
    manifest = json.loads(args.manifest.read_text())
    variants, texts = validate_manifest(manifest, args.manifest.parent)
    benchmark = [variants[parent, policy, False] for parent in PARENTS for policy in POLICIES]
    hashes = {row['arm']: row['sha256'] for row in variants.values()}
    manifest_hash = sha(args.manifest.read_bytes())
    out = args.out_dir.resolve(); out.mkdir(parents=True, exist_ok=True)
    assert not any((out / (args.phase + suffix)).exists() for suffix in ('.started.json', '.partial.json', '.complete.json', '.stopped.json'))
    gates = {}
    prerequisites = {'smoke':[], 'oracle':['smoke'], 'identity':['smoke','oracle'],
                     'perf':['smoke','oracle','identity'], 'longperf':['smoke','oracle','identity','perf']}
    for phase in prerequisites[args.phase]:
        assert not (out / (phase + '.stopped.json')).exists(), 'A required phase has stopped evidence; inspect without automatic retry'
        gate = json.loads((out / (phase + '.complete.json')).read_text())
        assert gate['status'] == 'PASS' and gate['manifest_sha256'] == manifest_hash and gate['binary_sha256'] == hashes
        gates[phase] = gate
    sys.path.insert(0, str(args.old_dir))
    from run_ablation import gpu_state, process_identity, kernel_times
    from run_p32_full import monitored_run_now
    from run_softmax_bypass import output_digest, uniform_oracle
    # This is a new series. Imports supply utilities, never historical gates.
    env = dict(os.environ, FA_OUTPUT_DIGEST='1', FA_VERIFY_DIAG='1')
    for name in ('CUDA_DISABLE_PTX_JIT', 'CUDA_FORCE_PTX_JIT', 'FA_UNIFORM_DUMP_PREFIX'):
        env.pop(name, None)
    results = []
    initial_clock = clock_state()
    write_json(out / (args.phase + '.started.json'), dict(plan=plan, time=time.time(), pid=os.getpid(),
        manifest_sha256=manifest_hash, binary_sha256=hashes, clock_window_note=args.clock_window_note,
        clock_power_initial=initial_clock, gpu_initial=gpu_state(),
        clock_note='Identity uses its own NCU base-clock control; its timing is never a performance result.'))

    def save(row):
        results.append(row); write_json(out / (args.phase + '.partial.json'), dict(plan=plan, results=results))
        print('RECORDED', row['key'], flush=True)

    def app(row, q, verify=False, warm=0, iterations=1):
        return [row['executable'], '--b=1', '--h=16', f'--q={q}', f'--k={q}', '--d=128', '--mask=no',
                '--tensor_ring_buffers=1', f'--warmup_iterations={warm}', f'--iterations={iterations}'] + (['--verify'] if verify else [])

    def monitored_state(*positional):
        state = gpu_state(*positional)
        config = clock_state()
        state['clock_power_config'] = config
        # NCU may itself change clock settings; ordinary/performance stages must
        # keep the configured clock/power fingerprint throughout the phase.
        if args.phase != 'identity':
            assert config['value'] == initial_clock['value'], ('Clock/power configuration changed; isolate the series', initial_clock, config)
        return state

    def run(command, key, timeout, extra_env=None):
        prefix = out / key
        assert not any(prefix.with_suffix(s).exists() for s in ('.log','.sqlite','.nsys-rep','.ncu-rep','.meta.json'))
        monitored_run_now(command, prefix, dict(env, **(extra_env or {})), timeout,
                          gpu_state=monitored_state, process_identity=process_identity)
        text = prefix.with_suffix('.log').read_text()
        return prefix, text, output_digest(text)

    def expected_digest(parent, policy, q):
        rows = [row for row in gates['smoke']['results'] if row['parent_arm'] == parent and row['policy'] == policy and row['q'] == q]
        assert len(rows) == 1 and rows[0]['finite']
        return rows[0]['digests']

    try:
        if args.phase == 'smoke':
            for q in SMOKE_Q:
                for parent in PARENTS:
                    pair = []
                    for policy in POLICIES:
                        row = variants[parent, policy, False]; key = f'smoke_q{q}_{row["arm"]}'
                        command = [sys.executable, str(Path(__file__).resolve()), '--child'] + app(row, q, verify=True)
                        _, text, digests = run(command, key, 240)
                        info = finite_diagnostics(text); pair.append(digests)
                        save(dict(key=key, parent_arm=parent, policy=policy, arm=row['arm'], q=q, digests=digests, **info))
                    assert pair[0] == pair[1], 'Same-parent KEEP/NOP smoke outputs differ'
        elif args.phase == 'oracle':
            for q in SMOKE_Q:
                for parent in PARENTS:
                    pair = []
                    for policy in POLICIES:
                        row = variants[parent, policy, True]; key = f'oracle_q{q}_{row["arm"]}'; prefix = out / key
                        prefix, text, digests = run(app(row, q), key, 240, {'FA_UNIFORM_DUMP_PREFIX': str(prefix)})
                        assert re.findall(r'^\[UNIFORM_DUMP\] prefix=(.*)$', text, re.M) == [str(prefix)]
                        assert digests == expected_digest(parent, policy, q), 'Export differs from corresponding benchmark smoke'
                        check = uniform_oracle(prefix); write_json(prefix.with_suffix('.oracle.json'), check)
                        assert check['status'] == 'PASS', 'Actual V/SFV FP64 uniform-P oracle failed'
                        pair.append(check['input_sha256'])
                        save(dict(key=key, arm=row['arm'], parent_arm=parent, policy=policy, q=q, digests=digests,
                                  oracle_status='PASS', all_device_words_match_benchmark=True,
                                  input_sha256=check['input_sha256'],
                                  max_abs_O=max(x['max_abs_error'] for x in check['heads']), max_abs_LSE=check['LSE']['max_abs_error']))
                    assert pair[0] == pair[1], 'KEEP/NOP actual V/SFV or O/LSE raw exports differ'
        elif args.phase == 'identity':
            for q, mask in [(256, 'NoMask'), (257, 'ResidualMask')]:
                for row in benchmark:
                    key = f'identity_q{q}_{row["arm"]}'; prefix = out / key
                    command = [args.ncu, '--config-file', 'off', '--clock-control', 'base', '--pipeline-boost-state', 'stable',
                        '--cache-control', 'none', '--kernel-name-base', 'demangled', '--kernel-name', 'regex:Sm100FmhaFwdKernelTmaWarpspecialized',
                        '--launch-skip', '0', '--launch-count', '1', '--metrics',
                        'gpu__time_duration.sum,gpc__cycles_elapsed.avg.per_second,sm__cycles_elapsed.avg', '--export', str(prefix)] + app(row, q)
                    prefix, _, digests = run(command, key, 180)
                    name, words = texts[row['arm'], mask]; report = prefix.with_suffix('.ncu-rep').read_bytes()
                    assert report.count(words) == 1, 'Expected exact function missing/duplicated'
                    for other in benchmark:
                        _, other_words = texts[other['arm'], mask]
                        if other_words != words: assert report.count(other_words) == 0, 'Wrong policy/parent text in report'
                    assert digests == expected_digest(row['parent_arm'], row['policy'], q)
                    with prefix.with_suffix('.csv').open('w') as stream:
                        subprocess.run([args.ncu, '--config-file', 'off', '--import', str(prefix.with_suffix('.ncu-rep')),
                                        '--page', 'raw', '--csv', '--print-units', 'base'], stdout=stream, check=True)
                    save(dict(key=key, arm=row['arm'], parent_arm=row['parent_arm'], policy=row['policy'], q=q,
                              exact_module=True, function=name, text_sha256=sha(words), digests=digests))
        else:
            for q in plan['performance_q']:
                for parent in PARENTS:
                    pair_digest = None
                    for position, policy in enumerate(['keep','nop','nop','keep']):
                        row = variants[parent, policy, False]; key = f'{args.phase}_q{q}_abba{position}_{row["arm"]}'; prefix = out / key
                        command = [args.nsys, 'profile', '--trace=cuda', '--sample=none', '--cpuctxsw=none', '--export=sqlite',
                                   '--output=' + str(prefix)] + app(row, q, warm=10, iterations=10)
                        prefix, _, digests = run(command, key, 900)
                        times, attributes, kernel = kernel_times(prefix.with_suffix('.sqlite'), 10)
                        assert len(times) == 10 and 'ResidualMask' in kernel and 'VariableLength' not in kernel
                        assert all(math.isfinite(x) and x > 0 for x in times)
                        if pair_digest is None: pair_digest = digests
                        assert digests == pair_digest, 'Same-parent ABBA outputs differ'
                        if q == 8193: assert digests == expected_digest(parent, policy, q)
                        save(dict(key=key, arm=row['arm'], parent_arm=parent, policy=policy, q=q, position=position,
                                  h=16, warmup=10, iterations=10, ms=times, best_ms=min(times), median_ms=statistics.median(times),
                                  attributes=attributes, kernel=kernel, digests=digests,
                                  comparison_scope='Same parent only; score load issue/TMEM traffic/completion dependency, not universal LD.RED latency'))
        write_json(out / (args.phase + '.complete.json'), dict(status='PASS', phase=args.phase, time=time.time(),
            manifest_sha256=manifest_hash, binary_sha256=hashes, clock_window_note=args.clock_window_note, plan=plan, results=results))
        print('SCORE_LOAD_PHASE_COMPLETE', args.phase, flush=True)
    except BaseException as error:
        write_json(out / (args.phase + '.stopped.json'), dict(status='ISOLATED_STOPPED', time=time.time(),
            reason=repr(error), traceback=traceback.format_exc(), retained_rows=len(results), automatic_retry=False))
        raise


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--child':
        result = subprocess.run(sys.argv[2:])
        print('SCORE_APPLICATION_EXIT', result.returncode, flush=True)
        sys.exit(0 if result.returncode in (0, 1, 255) else 93)
    main()
