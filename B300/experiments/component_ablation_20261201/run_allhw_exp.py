"""Controlled native split-exp versus all-hardware-exp validation and timing.

Preparation by design_controls only; the root schedules actual execution.
Requires correction-policy completion before any profiler or CUDA launch.
No SourceCounters or globaltimer. Ten warmups, then ten main-kernel GPU spans
per performance process, in A/B/B/A order for each H16 sequence length.
"""
import argparse
from collections import Counter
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

from prepare_component_pilot import encode, parse, sections

P = Path(__file__).resolve().parent
OLD = P.parent / 'ldred_model_20261127'
NCU = '/opt/nvidia/nsight-compute/2025.3.1/ncu'
CUOBJDUMP = '/usr/local/cuda-13.0/bin/cuobjdump'
ARMS = ['native_rebuild', 'allhw_exp']
GOLDEN_Q = [129, 8193, 16385]
PERF_Q = [8193, 170100, 510300]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def command(exe, q, warm=10, iters=10, verify=False):
    return [str(exe), '--b=1', '--h=16', f'--q={q}', f'--k={q}', '--d=128', '--mask=no',
            f'--warmup_iterations={warm}', f'--iterations={iters}'] + (['--verify'] if verify else [])


def output_info(prefix, golden=False):
    log = prefix.with_suffix('.log').read_text()
    digests = re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)', log)
    assert len(digests) == 2, (prefix, 'Missing complete O/LSE digests')
    result = dict(digests=digests)
    if golden:
        diag = re.findall(r'\[FA_DIAG\] (\S+) candidate_nonfinite=(\d+) reference_nonfinite=(\d+) first_index=(\d+)', log)
        diffs = re.findall(r'(O|lse) max_diff:([^,]+), mean_diff:([^\s]+)', log)
        exits = re.findall(r'ALLHW_APPLICATION_EXIT (-?\d+)', log)
        assert len(diag) == len(diffs) == 2 and len(exits) == 1, (prefix, log[-2500:])
        errors = {name: dict(max_diff=float(mx), mean_diff=float(mean)) for name, mx, mean in diffs}
        result.update(application_exit=int(exits[0]), diagnostics=diag, errors=errors,
                      passed_O='passed_O: 1' in log, passed_LSE='passed_LSE: 1' in log,
                      all_candidate_and_reference_finite=all(int(a) == int(b) == 0 for _, a, b, _ in diag))
        assert set(errors) == {'O', 'lse'}
    return result


def manifest_gate(build, old):
    assert build['status'] == 'COMPILED_ONLY_SAMEFLAGS_NATIVE_WORDS_MATCH_ALLHW_REVIEW_AND_GOLDEN_PENDING'
    assert build['original_sources_and_baseline_unchanged'] is True
    assert build['only_requested_macro_change'] == {'removed': ['-DMXFP8_FA4_MUFU_SPLIT'], 'added': []}
    assert build['source_edits'] == []
    assert build['baseline_executable_sha256'] == old['sha256']
    recs = {a['arm']: a for a in build['arms']}
    assert set(recs) == set(ARMS)
    assert recs['native_rebuild']['baseline_device_words_identical_for_every_function'] is True
    assert recs['native_rebuild']['mismatching_functions'] == []
    native_defs = Counter(recs['native_rebuild']['defines'])
    allhw_defs = Counter(recs['allhw_exp']['defines'])
    assert native_defs - allhw_defs == Counter({'-DMXFP8_FA4_MUFU_SPLIT': 1})
    assert not (allhw_defs - native_defs)
    diff = next(x for x in recs['allhw_exp']['function_differences'] if x['function'] == old['function'])
    # ResidualMask contains steady and masked-tail copies, so per-copy deltas double.
    expected_delta = {'FADD2.FTZ': -24, 'FADD2.FTZ.RM': -12, 'FFMA2.FTZ': -36,
                      'FMNMX.FTZ': -24, 'LEA': -24, 'MOV': -2, 'MUFU.EX2': 24}
    assert {k: v for k, v in diff['opcode_delta'].items() if k != 'NOP'} == expected_delta
    assert diff['baseline_local_memory_count'] == diff['allhw_local_memory_count']
    assert [x['asm'] for x in diff['baseline_register_control']] == [x['asm'] for x in diff['allhw_register_control']]
    return recs, diff


def static_audit(build, old, recs, cuobjdump):
    baseline = Path(build['baseline_executable'])
    assert sha(baseline.read_bytes()) == old['sha256']
    dump = lambda exe: subprocess.check_output([cuobjdump, '--dump-sass', str(exe)], text=True)
    base_sections = sections(dump(baseline))
    assert encode(base_sections[old['function']]) == encode(parse((OLD / 'ldred32.sass').read_text()))
    arms, texts, audit = {}, {}, []
    for arm in ARMS:
        rec = recs[arm]
        exe = Path(rec['executable'])
        assert sha(exe.read_bytes()) == rec['executable_sha256'], (arm, 'Executable hash changed')
        text = dump(exe)
        actual = sections(text)
        assert set(actual) == set(base_sections), 'Device function set changed'
        if arm == 'native_rebuild':
            assert all(encode(actual[n]) == encode(base_sections[n]) for n in base_sections), 'Baseline rebuild device words differ'
        native_text = encode(actual[old['function']])
        assert native_text and exe.read_bytes().count(native_text) == 1
        path = P / f'allhw_identity_{arm}.function_text.bin'
        assert not path.exists(), 'Inspect existing static provenance before restart'
        path.write_bytes(native_text)
        sass_path = P / f'allhw_identity_{arm}.sass'
        assert not sass_path.exists()
        sass_path.write_text(text, encoding='utf-8')
        arms[arm], texts[arm] = exe, native_text
        audit.append(dict(arm=arm, executable=str(exe), executable_sha256=sha(exe.read_bytes()),
                          function=old['function'], text_filename=path.name,
                          function_text_sha256=sha(native_text), function_text_bytes=len(native_text),
                          all_device_functions_match_original=arm == 'native_rebuild'))
    assert texts['native_rebuild'] != texts['allhw_exp']
    write_json(P / 'allhw_runtime_static_audit.json', dict(
        status='STATIC_PASS_RUNTIME_PENDING', baseline_sha256=old['sha256'],
        function=old['function'], variants=audit, source_counters=False, globaltimer=False))
    return arms, texts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--manifest', type=Path, default=P / 'allhw_exp_build_v2/build_manifest.json')
    ap.add_argument('--cuobjdump', default=CUOBJDUMP)
    ap.add_argument('--ncu', default=NCU)
    ap.add_argument('--plan-only', action='store_true', help='Read build/static schema only; no tools or GPU')
    args = ap.parse_args()
    build = json.loads(args.manifest.read_text())
    old = json.loads((OLD / 'binary_audit.json').read_text())['ldred32']
    recs, diff = manifest_gate(build, old)
    if args.plan_only:
        print(json.dumps(dict(status='LOCAL_PLAN_ONLY', gate='corr_policy_complete.json required before execution',
                              arms={a: recs[a]['executable'] for a in ARMS}, golden_q=GOLDEN_Q,
                              perf_q=PERF_Q, perf_order=['native_rebuild', 'allhw_exp', 'allhw_exp', 'native_rebuild'],
                              warmup=10, iterations=10, source_counters=False, globaltimer=False,
                              residual_opcode_delta=diff['opcode_delta']), indent=2))
        return
    gate = P / 'corr_policy_complete.json'
    assert gate.exists(), 'Correction-policy matrix must complete before allhw runner starts'
    gate_data = json.loads(gate.read_text())
    assert 'complete' in gate_data['status'].lower()
    assert not (P / 'allhw_runs.json').exists(), 'Inspect partial run; no automatic retry or overwrite'
    assert not (P / 'allhw_complete.json').exists()
    arms, texts = static_audit(build, old, recs, args.cuobjdump)
    sys.path.insert(0, str(OLD))
    from run_ablation import monitored_run, kernel_times
    env = dict(os.environ, FA_OUTPUT_DIGEST='1', FA_VERIFY_DIAG='1')
    env.pop('CUDA_DISABLE_PTX_JIT', None)
    env.pop('CUDA_FORCE_PTX_JIT', None)
    rows = []
    write_json(P / 'allhw_runner_identity.json', dict(
        pid=os.getpid(), start=time.time(), argv=sys.argv, build_manifest=str(args.manifest),
        build_manifest_sha256=sha(args.manifest.read_bytes()), gate_sha256=sha(gate.read_bytes())))

    def run(cmd, key, timeout=600):
        prefix = P / key
        assert not any(prefix.with_suffix(suffix).exists() for suffix in ['.log', '.ncu-rep', '.sqlite', '.nsys-rep'])
        assert monitored_run(cmd, prefix, env, timeout), 'Invalidated run; inspect telemetry, do not automatically repeat'
        return prefix

    def save(row):
        rows.append(row)
        write_json(P / 'allhw_runs.json', rows)
        print('RECORDED', json.dumps({k: v for k, v in row.items() if k not in ['ms', 'kernel', 'digests']}), flush=True)

    golden_digests = {}
    for q in GOLDEN_Q:
        golden_digests[q] = {}
        for arm in ARMS:
            key = f'allhw_golden_q{q}_{arm}'
            cmd = [sys.executable, str(Path(__file__).resolve()), '--child'] + command(arms[arm], q, 0, 1, True)
            prefix = run(cmd, key, 600)
            info = output_info(prefix, golden=True)
            golden_digests[q][arm] = info['digests']
            save(dict(key=key, kind='golden', arm=arm, q=q, h=16, **info))
            assert info['application_exit'] == 0 and info['passed_O'] and info['passed_LSE'], 'Golden failure retained; stop before performance'
            assert info['all_candidate_and_reference_finite']
            assert all(math.isfinite(v) for e in info['errors'].values() for v in e.values())
        save(dict(kind='golden_pair', q=q,
                  identical_digest=golden_digests[q]['native_rebuild'] == golden_digests[q]['allhw_exp'],
                  note='Different approximation paths may change digests; both must independently pass golden.'))

    for arm in ARMS:
        key = f'allhw_identity_q8193_{arm}'
        prefix = P / key
        cmd = [args.ncu, '--clock-control', 'base', '--pipeline-boost-state', 'stable', '--cache-control', 'none',
               '--kernel-name-base', 'demangled', '--kernel-name', 'regex:Sm100FmhaFwdKernelTmaWarpspecialized',
               '--launch-skip', '0', '--launch-count', '1', '--metrics',
               'gpu__time_duration.sum,gpc__cycles_elapsed.avg.per_second,sm__cycles_elapsed.avg',
               '--export', str(prefix)] + command(arms[arm], 8193, 0, 1)
        prefix = run(cmd, key, 180)
        report = prefix.with_suffix('.ncu-rep').read_bytes()
        assert report.count(texts[arm]) == 1, (arm, 'Exact native ResidualMask function absent or repeated')
        assert all(report.count(t) == 0 for a, t in texts.items() if a != arm), 'Wrong comparison arm in report'
        with prefix.with_suffix('.csv').open('w') as stream:
            subprocess.run([args.ncu, '--import', str(prefix.with_suffix('.ncu-rep')), '--page', 'raw',
                            '--csv', '--print-units', 'base'], stdout=stream, check=True)
        save(dict(key=key, kind='native_identity', arm=arm, q=8193, exact_module=True,
                  function_text_sha256=sha(texts[arm]), **output_info(prefix)))

    order = ['native_rebuild', 'allhw_exp', 'allhw_exp', 'native_rebuild']
    for q in PERF_Q:
        for position, arm in enumerate(order):
            key = f'allhw_perf_h16_q{q}_abba{position}_{arm}'
            prefix = P / key
            cmd = ['nsys', 'profile', '--trace=cuda', '--sample=none', '--cpuctxsw=none',
                   '--export=sqlite', f'--output={prefix}'] + command(arms[arm], q)
            prefix = run(cmd, key, 900)
            times, attributes, kernel = kernel_times(prefix.with_suffix('.sqlite'), 10)
            assert 'ResidualMask' in kernel and len(times) == 10
            assert all(math.isfinite(t) and t > 0 for t in times)
            save(dict(key=key, kind='performance', arm=arm, q=q, h=16, abba_position=position,
                      warmup=10, iterations=10, ms=times, best_ms=min(times), median_ms=statistics.median(times),
                      best_tflops=4*16*q*q*128/min(times)/1e9, attributes=attributes, kernel=kernel,
                      trace=str(prefix), **output_info(prefix)))
    write_json(P / 'allhw_complete.json', dict(status='complete', runs=len(rows), time=time.time(),
                                              all_golden_pass=True, native_identity_verified=True,
                                              source_counters=False, globaltimer=False))
    print('ALLHW_EXP_DONE', flush=True)


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--child':
        # Preserve structured golden diagnostics even when the example exits on failed accuracy.
        result = subprocess.run(sys.argv[2:])
        print('ALLHW_APPLICATION_EXIT', result.returncode, flush=True)
        sys.exit(0)
    main()
