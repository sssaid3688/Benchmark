"""Run bounded, fixed-output max/P native probes after timeline completion.

Compare only members of the same fixed-output group. All performance samples
are NSYS main-kernel GPU spans, with 10 warmups followed by 10 samples. No
SourceCounters/globaltimer, automatic retries, source changes, or compilation.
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
OLD = P.parent / 'ldred_model_20261127'
NCU = '/opt/nvidia/nsight-compute/2025.3.1/ncu'
ARM_ORDER = ['original', 'max0_ldred_keep', 'max0_ldred_merge_nop',
             'max0_ldred_merge_update_nop', 'max0_load32_merge_update_nop',
             'pconst_pack16_keep', 'pconst_pack16_nop']
GROUPS = {'max0': ARM_ORDER[1:5], 'pconst': ARM_ORDER[5:]}
SMOKE_Q = [129, 257, 8193]
PERF_Q = [8193, 170100]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def info(prefix, diagnostic=False):
    log = prefix.with_suffix('.log').read_text()
    digests = re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)', log)
    assert len(digests) == 2, (prefix, 'Missing complete O/LSE digest records')
    result = dict(digests=digests)
    if diagnostic:
        diag = re.findall(r'\[FA_DIAG\] (\S+) candidate_nonfinite=(\d+) reference_nonfinite=(\d+) first_index=(\d+)', log)
        errors = re.findall(r'(O|lse) max_diff:([^,]+), mean_diff:([^\s]+)', log)
        exits = re.findall(r'MAX_P_APPLICATION_EXIT (-?\d+)', log)
        assert len(diag) == len(errors) == 2 and len(exits) == 1, (prefix, log[-2500:])
        rc = int(exits[0])
        assert rc in [0, 1, 255], (prefix, 'Unexpected application failure', rc)
        if rc:
            assert '[FAIL]' in log and ('passed_O: 0' in log or 'passed_LSE: 0' in log)
        result.update(application_exit=rc, diagnostics=diag,
                      finite=all(int(a) == int(b) == 0 for _, a, b, _ in diag),
                      passed_O='passed_O: 1' in log, passed_LSE='passed_LSE: 1' in log,
                      errors={name: dict(max_diff=float(mx), mean_diff=float(mean)) for name, mx, mean in errors})
    return result


def validate_groups(checks, complete=False):
    """Check as soon as two results exist; do not wait through a failed sweep."""
    for group, members in GROUPS.items():
        available = [a for a in members if a in checks]
        if complete: assert len(available) == len(members), (group, 'Missing arm result')
        if len(available) >= 2:
            reference = checks[available[0]]
            assert all(checks[a] == reference for a in available[1:]), (group, 'Matched output digests differ', checks)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', type=Path, default=P / 'max_p_static_audit.json')
    ap.add_argument('--ncu', default=NCU)
    ap.add_argument('--plan-only', action='store_true', help='Show run plan without tools, GPU, or manifest requirement')
    args = ap.parse_args()
    if args.plan_only:
        print(json.dumps(dict(status='LOCAL_PLAN_ONLY', gate='timeline_complete.json', arms=ARM_ORDER,
                              groups=GROUPS, smoke_q=SMOKE_Q, original_golden_each_smoke=True,
                              native_identity='each arm, exact full ResidualMask native text, three ordinary hardware metrics',
                              performance_q=PERF_Q, performance_orders=[ARM_ORDER, list(reversed(ARM_ORDER))],
                              warmups=10, samples_per_process=10, expected_processes=56,
                              compare_absolute_gain_across_groups=False,
                              source_counters=False, globaltimer=False, automatic_retries=False), indent=2))
        return
    gate = P / 'timeline_complete.json'
    assert gate.exists(), 'GPU gate: timeline must finish before max/P probes start'
    assert 'complete' in json.loads(gate.read_text())['status'].lower()
    assert not any((P / n).exists() for n in ['max_p_runs.json', 'max_p_complete.json', 'max_p_stopped.json']), 'Inspect previous attempt; no restart/overwrite'
    audit = json.loads(args.manifest.read_text())
    assert audit['status'] == 'STATIC_PASS_RUNTIME_PENDING'
    variants = {v['arm']: v for v in audit['variants']}
    assert set(variants) == set(ARM_ORDER)
    arms = {a: P / variants[a]['filename'] for a in ARM_ORDER}
    texts = {a: (P / variants[a]['text_filename']).read_bytes() for a in ARM_ORDER}
    for a, v in variants.items():
        assert sha(arms[a].read_bytes()) == v['sha256'], (a, 'Executable hash changed')
        assert sha(texts[a]) == v['function_text_sha256']
        assert len(texts[a]) == v['function_text_bytes'] == 78976
        assert v['all_other_functions_identical'] and v['resources_identical'] and v['embedded_ptx_identical']
        expected_group = 'original' if a == 'original' else ('max0' if a.startswith('max0_') else 'pconst')
        assert v['group'] == expected_group
    assert len({sha(t) for t in texts.values()}) == len(ARM_ORDER)
    sys.path.insert(0, str(OLD))
    from run_ablation import monitored_run, kernel_times
    env = dict(os.environ, FA_OUTPUT_DIGEST='1', FA_VERIFY_DIAG='1')
    env.pop('CUDA_DISABLE_PTX_JIT', None)
    env.pop('CUDA_FORCE_PTX_JIT', None)
    rows = []
    write_json(P / 'max_p_runner_identity.json', dict(
        pid=os.getpid(), start=time.time(), argv=sys.argv, gate_sha256=sha(gate.read_bytes()),
        manifest_sha256=sha(args.manifest.read_bytes()), source_counters=False, globaltimer=False))

    def save(row):
        rows.append(row)
        write_json(P / 'max_p_runs.json', rows)
        print('RECORDED', json.dumps({k: v for k, v in row.items() if k not in ['ms', 'kernel', 'digests']}), flush=True)

    def app_args(a, q, warm=10, iterations=10, verify=False):
        return [str(arms[a]), '--b=1', '--h=16', f'--q={q}', f'--k={q}', '--d=128', '--mask=no',
                f'--warmup_iterations={warm}', f'--iterations={iterations}'] + (['--verify'] if verify else [])

    def run(cmd, key, timeout):
        prefix = P / key
        assert not any(prefix.with_suffix(s).exists() for s in ['.log', '.ncu-rep', '.sqlite', '.nsys-rep'])
        assert monitored_run(cmd, prefix, env, timeout), 'Invalid run retained; no automatic retry'
        return prefix

    try:
        for q in SMOKE_Q:
            checks = {}
            for a in ARM_ORDER:
                key = f'max_p_smoke_q{q}_{a}'
                cmd = [sys.executable, str(Path(__file__).resolve()), '--child'] + app_args(a, q, 0, 1, True)
                prefix = run(cmd, key, 180)
                result = info(prefix, diagnostic=True)
                save(dict(key=key, kind='output_diagnostic', arm=a, group=variants[a]['group'], q=q, h=16, **result))
                assert result['finite'], (a, q, 'Nonfinite matched-output probe rejected; stop')
                assert all(math.isfinite(v) for e in result['errors'].values() for v in e.values())
                if a == 'original':
                    assert result['application_exit'] == 0 and result['passed_O'] and result['passed_LSE'], 'Original must pass golden'
                checks[a] = result['digests']
                validate_groups(checks)
            validate_groups(checks, complete=True)
            save(dict(kind='matched_groups', phase='smoke', q=q, groups=GROUPS, digest_identical_within_each_group=True, finite=True))

        identity_checks = {}
        for a in ARM_ORDER:
            key = f'max_p_identity_q8193_{a}'
            prefix = P / key
            cmd = [args.ncu, '--clock-control', 'base', '--pipeline-boost-state', 'stable', '--cache-control', 'none',
                   '--kernel-name-base', 'demangled', '--kernel-name', 'regex:Sm100FmhaFwdKernelTmaWarpspecialized',
                   '--launch-skip', '0', '--launch-count', '1', '--metrics',
                   'gpu__time_duration.sum,gpc__cycles_elapsed.avg.per_second,sm__cycles_elapsed.avg', '--export', str(prefix)] + app_args(a, 8193, 0, 1)
            prefix = run(cmd, key, 180)
            report = prefix.with_suffix('.ncu-rep').read_bytes()
            assert report.count(texts[a]) == 1, (a, 'Expected complete native function missing or duplicated')
            assert all(report.count(t) == 0 for b, t in texts.items() if b != a), (a, 'Wrong native arm present')
            with prefix.with_suffix('.csv').open('w') as stream:
                subprocess.run([args.ncu, '--import', str(prefix.with_suffix('.ncu-rep')), '--page', 'raw',
                                '--csv', '--print-units', 'base'], stdout=stream, check=True)
            result = info(prefix)
            save(dict(key=key, kind='native_identity', arm=a, group=variants[a]['group'], q=8193,
                      exact_module=True, function_text_sha256=sha(texts[a]), **result))
            identity_checks[a] = result['digests']
            validate_groups(identity_checks)
        validate_groups(identity_checks, complete=True)

        for q in PERF_Q:
            shape_checks = {}
            for sweep, order in enumerate([ARM_ORDER, list(reversed(ARM_ORDER))]):
                checks = {}
                for a in order:
                    key = f'max_p_perf_q{q}_s{sweep}_{a}'
                    prefix = P / key
                    cmd = ['nsys', 'profile', '--trace=cuda', '--sample=none', '--cpuctxsw=none',
                           '--export=sqlite', f'--output={prefix}'] + app_args(a, q)
                    prefix = run(cmd, key, 900)
                    times, attributes, kernel = kernel_times(prefix.with_suffix('.sqlite'), 10)
                    assert 'ResidualMask' in kernel and len(times) == 10
                    assert all(math.isfinite(t) and t > 0 for t in times)
                    result = info(prefix)
                    save(dict(key=key, kind='performance', arm=a, group=variants[a]['group'], q=q, h=16, sweep=sweep,
                              warmup=10, iterations=10, ms=times, best_ms=min(times), median_ms=statistics.median(times),
                              attributes=attributes, kernel=kernel, trace=str(prefix), **result))
                    checks[a] = result['digests']
                    validate_groups(checks)
                    if a in shape_checks:
                        assert shape_checks[a] == result['digests'], (q, a, 'Digest changed between reversed sweeps')
                    shape_checks[a] = result['digests']
                    validate_groups(shape_checks)
                validate_groups(checks, complete=True)
                save(dict(kind='matched_groups', phase='performance', q=q, sweep=sweep, groups=GROUPS,
                          digest_identical_within_each_group=True,
                          note='Compare designated matched pairs only; fixed max0 and fixed P groups have different common downstream work.'))
        write_json(P / 'max_p_complete.json', dict(status='complete', runs=len(rows), time=time.time(),
                                                  arms=ARM_ORDER, groups=GROUPS, matched_output_checks=True,
                                                  native_identity_verified=True, source_counters=False, globaltimer=False))
        print('MAX_P_PILOT_DONE', flush=True)
    except Exception as error:
        write_json(P / 'max_p_stopped.json', dict(status='stopped', time=time.time(), retained_rows=len(rows),
                                                 reason=str(error), traceback=traceback.format_exc(), automatic_retry=False))
        raise


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--child':
        result = subprocess.run(sys.argv[2:])
        print('MAX_P_APPLICATION_EXIT', result.returncode, flush=True)
        sys.exit(0)
    main()
