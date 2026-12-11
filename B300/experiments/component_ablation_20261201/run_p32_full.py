"""Explicitly scheduled runtime for the complete 32-F2FP fixed-output pair.

Both arms retain the runtime mask parameter read and sixteen LOP3 consumers.
The comparison measures F2FP execution duty in that common control, not the
absolute cost of production P conversion. SourceCounters/globaltimer off.
GPU work never queues behind other processes. Only process-free utilization
sampling lag may settle for at most three seconds before each launch.
"""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import statistics
import subprocess
import sys
import time
import traceback

P = Path(__file__).resolve().parent
OLD = P.parent / 'ldred_model_20261127'
NCU = '/opt/nvidia/nsight-compute/2025.3.1/ncu'
ARMS = ['p32_mask0_keep', 'p32_mask0_nop']
SMOKE_Q = [129, 8193]
PERF_Q = [8193, 170100, 510300]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def write_json(path, data):
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def require_idle_now(gpu_state, path, *, clock=time.monotonic, sleep=time.sleep):
    """Bounded utilization settling; another GPU process is an immediate stop."""
    assert not path.exists(), 'Retain prior preflight evidence; no automatic retry'
    samples = []
    began = clock()
    while True:
        state = gpu_state()
        samples.append(state)
        elapsed = clock() - began
        write_json(path, dict(elapsed_seconds=elapsed, samples=samples,
                             scope='At most 3 seconds of process-free utilization sampling lag; no queue'))
        assert not state['apps'], 'GPU process present; no P32 job queued or started'
        if int(state['gpu'].split(',')[0]) <= 5:
            return
        assert elapsed < 3.0, 'GPU utilization did not settle within 3 seconds; no P32 job started'
        sleep(min(0.25, 3.0 - elapsed))


def monitored_run_now(cmd, prefix, env, timeout, *, gpu_state, process_identity,
                      clock=time.monotonic, sleep=time.sleep, popen=subprocess.Popen, kill_group=None):
    """Observe only our newly created process group; retain every failed attempt.

    Injectable process/clock functions support CPU fake-state checks without
    starting CUDA, profilers, nvidia-smi, or a real child process.
    """
    status_path = prefix.with_suffix('.monitor_status.json')
    assert not status_path.exists() and not prefix.with_suffix('.log').exists()
    proc = None
    if kill_group is None:
        kill_group = os.killpg  # Linux runtime only; CPU checks inject a fake.

    def stop_owned():
        # start_new_session=True established this PGID. Never use a PID from
        # the GPU monitor's foreign-process list as a signal target.
        try:
            kill_group(proc.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            try:
                kill_group(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()

    try:
        require_idle_now(gpu_state, prefix.with_suffix('.settling.json'), clock=clock, sleep=sleep)
        with prefix.with_suffix('.log').open('w') as log, prefix.with_suffix('.telemetry.jsonl').open('w') as telemetry:
            log.write('COMMAND ' + json.dumps(cmd) + '\n'); log.flush()
            proc = popen(cmd, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
            owned = {}
            identity = process_identity(proc.pid)
            if identity:
                owned[proc.pid] = identity['start_ticks']
            began = clock()
            while proc.poll() is None:
                state = gpu_state(proc.pid, owned)
                telemetry.write(json.dumps(state) + '\n'); telemetry.flush()
                assert not state['foreign'], 'Foreign GPU task appeared; stop P32 and retain evidence'
                assert clock() - began <= timeout, 'Bounded P32 watchdog timeout'
                sleep(0.25)
            final_state = gpu_state(proc.pid, owned)
            telemetry.write(json.dumps(dict(final_observation=True, **final_state)) + '\n'); telemetry.flush()
            assert not final_state['foreign'], 'Foreign GPU task appeared in final observation'
            assert proc.returncode == 0, f'P32 process exited {proc.returncode}; inspect log, no retry'
        write_json(status_path, dict(status='completed', pid=proc.pid, returncode=proc.returncode,
                                     time=time.time(), automatic_retry=False))
    except BaseException as error:
        cleanup_error = None
        if proc is not None:
            try:
                stop_owned()
            except BaseException as cleanup:
                cleanup_error = repr(cleanup)
        write_json(status_path, dict(status='stopped', pid=proc.pid if proc is not None else None,
                                     reason=repr(error), traceback=traceback.format_exc(),
                                     cleanup_error=cleanup_error, time=time.time(), automatic_retry=False))
        raise


def info(prefix, diagnostic=False):
    text = prefix.with_suffix('.log').read_text()
    digests = re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)', text)
    assert len(digests) == 2, (prefix, 'Missing O/LSE digests')
    result = dict(digests=digests)
    if diagnostic:
        diag = re.findall(r'\[FA_DIAG\] (\S+) candidate_nonfinite=(\d+) reference_nonfinite=(\d+) first_index=(\d+)', text)
        errors = re.findall(r'(O|lse) max_diff:([^,]+), mean_diff:([^\s]+)', text)
        exits = re.findall(r'P32_APPLICATION_EXIT (-?\d+)', text)
        assert len(diag) == len(errors) == 2 and len(exits) == 1, (prefix, text[-2500:])
        rc = int(exits[0]); assert rc in [0, 1, 255], (prefix, rc)
        if rc: assert '[FAIL]' in text and ('passed_O: 0' in text or 'passed_LSE: 0' in text)
        result.update(application_exit=rc, diagnostics=diag,
                      finite=all(int(a) == int(b) == 0 for _, a, b, _ in diag),
                      passed_O='passed_O: 1' in text, passed_LSE='passed_LSE: 1' in text,
                      errors={name: dict(max_diff=float(mx), mean_diff=float(mean)) for name, mx, mean in errors},
                      golden_is_required=False,
                      interpretation='Both controls intentionally fix steady P; golden error is retained, not required to pass.')
    return result


def main():
    ap = argparse.ArgumentParser()
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--run', action='store_true', help='Root explicitly schedules the finite GPU series')
    mode.add_argument('--plan-only', action='store_true')
    ap.add_argument('--manifest', type=Path, default=P / 'p32_full_build/p32_static_audit.json')
    ap.add_argument('--ncu', default=NCU)
    args = ap.parse_args()
    if args.plan_only:
        print(json.dumps(dict(status='LOCAL_PLAN_ONLY', explicit_run_flag_required=True,
                              completion_gate='max_p_complete.json', no_bypass_dependency=True,
                              arms=ARMS, smoke_q=SMOKE_Q, smoke_checks='finite candidate/reference, identical O/LSE digest; record golden errors',
                              ncu='three ordinary metrics, full native function text identity for each arm',
                              perf_q=PERF_Q, perf_order=[ARMS[0], ARMS[1], ARMS[1], ARMS[0]],
                              warmups=10, samples_per_process=10, measurement_processes=18,
                              common_extra_cost='runtime kernel parameter read plus sixteen LOP3 consumers',
                              source_counters=False, globaltimer=False, automatic_retries=False), indent=2))
        return
    gate = P / 'max_p_complete.json'
    assert gate.exists(), 'max/P pilot completion is required before P32 runtime'
    assert 'complete' in json.loads(gate.read_text())['status'].lower()
    assert not any((P / f).exists() for f in ['p32_runs.json', 'p32_complete.json', 'p32_stopped.json']), 'Inspect prior attempt; no blind retry/overwrite'
    audit = json.loads(args.manifest.read_text())
    assert audit['status'] == 'STATIC_PASS_RUNTIME_PENDING'
    assert audit['host_keep_mask'] == 0 and audit['baseline_all_device_words_identical']
    assert audit['nop_all_non_target_bytes_identical'] and audit['nop_resources_and_ptx_identical']
    assert len(audit['nop_changes']) == 32 and len({c['pc'] for c in audit['nop_changes']}) == 32
    assert audit['added_smem_arrays'] == audit['added_global_allocations'] == 0
    assert audit['dataflow_audit']['guarded_conversions'] == 32
    assert len(audit['dataflow_audit']['clamp_links']) == 16
    variants = {v['arm']: v for v in audit['variants']}
    assert set(ARMS) <= set(variants)
    build_dir = args.manifest.resolve().parent
    arms = {a: build_dir / variants[a]['filename'] for a in ARMS}
    texts = {a: (build_dir / v['text_filename']).read_bytes() for a, v in variants.items()}
    for a, v in variants.items():
        assert sha((build_dir / v['filename']).read_bytes()) == v['sha256']
        assert sha(texts[a]) == v['function_text_sha256']
        assert len(texts[a]) == v['function_text_bytes'] and len(texts[a]) % 16 == 0
    assert len(texts[ARMS[0]]) == len(texts[ARMS[1]]) and texts[ARMS[0]] != texts[ARMS[1]]
    env = dict(os.environ, FA_OUTPUT_DIGEST='1', FA_VERIFY_DIAG='1')
    env.pop('CUDA_DISABLE_PTX_JIT', None); env.pop('CUDA_FORCE_PTX_JIT', None)
    sys.path.insert(0, str(OLD))
    from run_ablation import gpu_state, process_identity, kernel_times
    rows = []
    write_json(P / 'p32_runner_identity.json', dict(pid=os.getpid(), start=time.time(), argv=sys.argv,
        manifest=str(args.manifest), manifest_sha256=sha(args.manifest.read_bytes()), gate_sha256=sha(gate.read_bytes()),
        source_counters=False, globaltimer=False, common_extra_work='parameter read + 16 real LOP3 consumers'))

    def save(row):
        rows.append(row); write_json(P / 'p32_runs.json', rows)
        print('RECORDED', json.dumps({k: v for k, v in row.items() if k not in ['ms', 'kernel', 'digests']}), flush=True)

    def app_args(arm, q, warm=10, iterations=10, verify=False):
        return [str(arms[arm]), '--b=1', '--h=16', f'--q={q}', f'--k={q}', '--d=128', '--mask=no',
                f'--warmup_iterations={warm}', f'--iterations={iterations}'] + (['--verify'] if verify else [])

    def run(cmd, key, timeout):
        prefix = P / key
        assert not any(prefix.with_suffix(x).exists() for x in ['.log', '.ncu-rep', '.sqlite', '.nsys-rep'])
        monitored_run_now(cmd, prefix, env, timeout, gpu_state=gpu_state, process_identity=process_identity)
        return prefix

    try:
        for q in SMOKE_Q:
            checks = []
            for arm in ARMS:
                key = f'p32_smoke_q{q}_{arm}'
                cmd = [sys.executable, str(Path(__file__).resolve()), '--child'] + app_args(arm, q, 0, 1, True)
                prefix = run(cmd, key, 240)
                result = info(prefix, diagnostic=True)
                save(dict(key=key, kind='output_diagnostic', q=q, h=16, arm=arm, **result))
                assert result['finite'], (q, arm, 'Nonfinite control rejected')
                assert all(math.isfinite(x) for e in result['errors'].values() for x in e.values())
                checks.append(result['digests'])
            assert checks[0] == checks[1], (q, 'Runtime-mask matched outputs differ')
            save(dict(kind='matched_pair', phase='smoke', q=q, arms=ARMS, finite=True, identical_digest=True))

        identity = []
        for arm in ARMS:
            key = f'p32_identity_q8193_{arm}'; prefix = P / key
            cmd = [args.ncu, '--clock-control', 'base', '--pipeline-boost-state', 'stable', '--cache-control', 'none',
                   '--kernel-name-base', 'demangled', '--kernel-name', 'regex:Sm100FmhaFwdKernelTmaWarpspecialized',
                   '--launch-skip', '0', '--launch-count', '1', '--metrics',
                   'gpu__time_duration.sum,gpc__cycles_elapsed.avg.per_second,sm__cycles_elapsed.avg',
                   '--export', str(prefix)] + app_args(arm, 8193, 0, 1)
            prefix = run(cmd, key, 180)
            report = prefix.with_suffix('.ncu-rep').read_bytes()
            assert report.count(texts[arm]) == 1
            assert all(report.count(text) == 0 for other, text in texts.items() if other != arm)
            with prefix.with_suffix('.csv').open('w') as stream:
                subprocess.run([args.ncu, '--import', str(prefix.with_suffix('.ncu-rep')), '--page', 'raw',
                                '--csv', '--print-units', 'base'], stdout=stream, check=True)
            result = info(prefix); identity.append(result['digests'])
            save(dict(key=key, kind='native_identity', arm=arm, q=8193, exact_module=True,
                      function_text_sha256=sha(texts[arm]), **result))
        assert identity[0] == identity[1], 'NCU output pair differs'

        for q in PERF_Q:
            reference_digest = None
            for position, arm in enumerate([ARMS[0], ARMS[1], ARMS[1], ARMS[0]]):
                key = f'p32_perf_h16_q{q}_abba{position}_{arm}'; prefix = P / key
                cmd = ['nsys', 'profile', '--trace=cuda', '--sample=none', '--cpuctxsw=none',
                       '--export=sqlite', f'--output={prefix}'] + app_args(arm, q)
                prefix = run(cmd, key, 900)
                times, attributes, kernel = kernel_times(prefix.with_suffix('.sqlite'), 10)
                assert 'ResidualMask' in kernel and len(times) == 10
                assert all(math.isfinite(t) and t > 0 for t in times)
                result = info(prefix)
                save(dict(key=key, kind='performance', q=q, h=16, arm=arm, abba_position=position,
                          warmup=10, iterations=10, ms=times, best_ms=min(times), median_ms=statistics.median(times),
                          attributes=attributes, kernel=kernel, trace=str(prefix), **result))
                if reference_digest is None: reference_digest = result['digests']
                assert result['digests'] == reference_digest, (q, arm, 'ABBA pair output mismatch')
            save(dict(kind='matched_pair', phase='performance', q=q, arms=ARMS, identical_digest=True,
                      note='32-F2FP execution duty under common runtime mask read and sixteen LOP3 consumers; not absolute production conversion cost.'))
        write_json(P / 'p32_complete.json', dict(status='complete', runs=len(rows), time=time.time(), arms=ARMS,
                                                matched_output_checks=True, native_identity_verified=True,
                                                source_counters=False, globaltimer=False,
                                                common_extra_work='parameter read + 16 LOP3'))
        print('P32_FULL_RUNTIME_DONE', flush=True)
    except (Exception, KeyboardInterrupt) as error:
        write_json(P / 'p32_stopped.json', dict(status='stopped', time=time.time(), reason=str(error),
                                               retained_rows=len(rows), traceback=traceback.format_exc(), automatic_retry=False))
        raise


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == '--child':
        result = subprocess.run(sys.argv[2:])
        print('P32_APPLICATION_EXIT', result.returncode, flush=True)
        sys.exit(0)
    main()
