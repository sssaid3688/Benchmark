"""Explicitly scheduled late-window timeline capture; ordinary/NSYS only.

Never calls NCU. Default prints a plan. --run additionally requires the root
operator to confirm that the external clock-control task has ended or paused.
An interference failure retains isolated evidence and never completes a series.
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
PROBES = ['probe_w1_tile128', 'probe_w1_tile1024']
ARMS = ['disabled'] + PROBES
Q = 170100


def sha(data):
    return hashlib.sha256(data).hexdigest()


def save_json(path, data):
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')


def parse_output(text, arm, q, expected=None):
    digests = re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)', text)
    assert len(digests) == 2 and {x[0] for x in digests} == {'O', 'LSE'}
    digests = {name: dict(bytes=int(size), fnv1a=int(value)) for name, size, value in digests}
    stamps = [[int(v) for v in row] for row in re.findall(r'^TL2,STAMP,(\d+),(\d+),(\d+),(\d+),(\d+)$', text, re.M)]
    smids = [[int(v) for v in row] for row in re.findall(r'^TL2,SMID,(\d+),(\d+),(\d+)$', text, re.M)]
    flags = [[int(v) for v in row] for row in re.findall(r'^TL2,RESCALE,(\d+),(\d+),(\d+),(\d+)$', text, re.M)]
    meta = re.findall(r'^TL2,META,ns,(\d+),(\d+),(\d+),(\d+),(\d+),(\d+)$', text, re.M)
    assert 'TL2,ERROR,' not in text
    if arm == 'disabled':
        assert not stamps and not smids and not flags and not meta
        return dict(digests=digests, stamps=[], smids=[], correction_flags=[], stamp_count=0, sampling=None)
    assert len(meta) == 1
    values = [int(v) for v in meta[0]]
    sampling = dict(zip(['cta_base', 'head', 'batch', 'first_tile', 'tile_count', 'warp_samples'], values))
    assert values[:3] == [0, 0, 0] and values[-1] == 1
    assert sampling['first_tile'] == expected['first_tile'] and sampling['tile_count'] == expected['count']
    first, count = sampling['first_tile'], sampling['tile_count']
    assert len({tuple(x[:4]) for x in stamps}) == len(stamps)
    assert len({tuple(x[:3]) for x in flags}) == len(flags)
    assert all(first <= x[2] < first + count and x[4] > 0 for x in stamps)
    assert all(x[0] in (0, 1) and x[1] == 10 and x[3] in (0, 1) for x in flags)
    complete_window = q > (first + count) * 128
    if complete_window:
        required = [(0, 0), (0, 1)] + [(peer, role) for peer in (0, 1) for role in (2, 6, 10, 14)]
        keys = {tuple(x[:4]) for x in stamps}
        for peer, role in required:
            assert any(x[:2] == [peer, role] for x in smids)
            for tile in range(first, first + count):
                assert (peer, role, tile, 0) in keys and (peer, role, tile, 1) in keys
        assert {(a, b, c) for a, b, c, _ in flags} == {(peer, 10, tile) for peer in (0, 1) for tile in range(first, first + count)}
        for peer, role, tile, taken in flags:
            assert ((peer, role, tile, 6) in keys) == bool(taken)
            assert ((peer, role, tile, 7) in keys) == bool(taken)
    elif (q + 127) // 128 <= first:
        assert not stamps and not smids and not flags, 'Inactive window unexpectedly emitted samples'
    return dict(digests=digests, stamps=stamps, smids=smids, correction_flags=flags,
                stamp_count=len(stamps), sampling=sampling, complete_window=complete_window)


def clock_state():
    # Read-only. This does not set clocks or power limits. Locked SM ranges are
    # not fully exposed by these fields; operator exclusivity remains required.
    fields = 'clocks.applications.graphics,clocks.applications.memory,enforced.power.limit'
    value = subprocess.check_output(['nvidia-smi', '--query-gpu=' + fields,
                                     '--format=csv,noheader,nounits'], text=True).strip()
    assert value
    return dict(fields=fields, value=value, time=time.time())


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--run', action='store_true')
    ap.add_argument('--exclusive-clock-window-confirmed', action='store_true',
                    help='Root confirms the external frequency task is ended/paused for this entire series')
    ap.add_argument('--clock-window-note', default='', help='Record who/what establishes clock exclusivity; not an automatic verification')
    ap.add_argument('--build-manifest', type=Path, default=P / 'timeline_late_build/build_manifest.json')
    ap.add_argument('--base-manifest', type=Path, default=P / 'timeline_build/build_manifest.json')
    ap.add_argument('--out-dir', type=Path, default=P / 'timeline_late_runs')
    ap.add_argument('--old-dir', type=Path, default=P.parent / 'ldred_model_20261127')
    ap.add_argument('--cuobjdump', default='/usr/local/cuda/bin/cuobjdump')
    ap.add_argument('--nsys', default='nsys')
    args = ap.parse_args()
    plan = dict(status='RUN_REQUESTED' if args.run else 'PLAN_ONLY', gpu_requested=args.run, arms=ARMS,
                golden=dict(q129=ARMS, q8193=ARMS, q18433=['disabled', PROBES[0]]),
                active_capture=dict(q=Q, arms=ARMS, full_golden=False, checks='output digests identical to native; full window coverage'),
                performance=dict(q=Q, each_window='disabled,probe,probe,disabled', warmup=10, iterations=10),
                measurement_processes=19, NCU=False, SourceCounters=False,
                required_before_run='external clock task ended/paused for whole series; explicit --exclusive-clock-window-confirmed',
                interference='stop own group, retain isolated partial files, never label as completed perturbation data')
    if not args.run:
        print(json.dumps(plan, indent=2)); return
    assert args.exclusive_clock_window_confirmed, 'Do not run during the external clock-control experiment'
    assert args.clock_window_note.strip(), 'Record the established exclusive clock window in --clock-window-note'
    assert sys.platform.startswith('linux')
    assert not args.out_dir.exists(), 'Retain all earlier and interrupted evidence; use a fresh directory'
    build = json.loads(args.build_manifest.read_text())
    base = json.loads(args.base_manifest.read_text())
    assert build['status'] == base['status'] == 'COMPILED_RUNTIME_PENDING'
    assert build['GPU_launches'] == 0 and base['disabled_native_words_identical']
    arms = {x['arm']: x for x in build['arms']}
    assert set(arms) == set(PROBES)
    arms['disabled'] = next(x for x in base['arms'] if x['arm'] == 'disabled')
    assert arms['disabled']['native_all_functions_identical']
    for first, name in zip((128, 1024), PROBES):
        assert (arms[name]['first_tile'], arms[name]['count'], arms[name]['warp_samples']) == (first, 16, 1)
    for row in arms.values():
        assert sha(Path(row['executable']).read_bytes()) == row['sha256']
    out = args.out_dir.resolve(); out.mkdir(parents=True)
    sys.path.insert(0, str(args.old_dir))
    from run_ablation import gpu_state, process_identity, kernel_times
    from prepare_allhw_exp import sass_sections, function_summary
    from run_recompiled_corr_policy import require_idle
    rows = []
    initial_clock = None
    env = dict(os.environ, FA_OUTPUT_DIGEST='1', FA_VERIFY_DIAG='1')
    for name in ('CUDA_DISABLE_PTX_JIT', 'CUDA_FORCE_PTX_JIT', 'FA_UNIFORM_DUMP_PREFIX'):
        env.pop(name, None)
    save_json(out / 'plan.json', dict(plan=plan, clock_window_note=args.clock_window_note,
                                    base_manifest_sha256=sha(args.base_manifest.read_bytes()),
                                    build_manifest_sha256=sha(args.build_manifest.read_bytes()),
                                    binary_sha256={name: row['sha256'] for name, row in arms.items()}))

    def save(row):
        rows.append(row); save_json(out / 'timeline_runs.json', rows)
        print('RECORDED', row['key'], flush=True)

    def app(arm, q, warm=0, iterations=1, verify=False):
        return [arms[arm]['executable'], '--b=1', '--h=16', f'--q={q}', f'--k={q}', '--d=128', '--mask=no',
                '--tensor_ring_buffers=1', f'--warmup_iterations={warm}', f'--iterations={iterations}'] + (['--verify'] if verify else [])

    def run(command, key, timeout):
        prefix = out / key
        assert not prefix.with_suffix('.log').exists()
        require_idle(gpu_state, prefix.with_suffix('.settling.json'))
        before = clock_state()
        save_json(prefix.with_suffix('.clock_before.json'), before)
        assert before['value'] == initial_clock['value'], 'Configured clock/power fields changed; isolate this series'
        with prefix.with_suffix('.log').open('w') as log, prefix.with_suffix('.telemetry.jsonl').open('w') as telemetry:
            log.write('COMMAND ' + json.dumps(command) + '\n'); log.flush()
            proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
            owned = {}; ident = process_identity(proc.pid)
            if ident: owned[proc.pid] = ident['start_ticks']
            start = time.monotonic()
            def stop():
                try: os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError: pass
                try: proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    os.killpg(proc.pid, signal.SIGKILL); proc.wait()
            try:
                while proc.poll() is None:
                    state = gpu_state(proc.pid, owned)
                    config = clock_state()
                    telemetry.write(json.dumps(dict(**state, clock_config=config)) + '\n'); telemetry.flush()
                    assert not state['foreign'], 'Foreign GPU task appeared; all partial samples are isolated'
                    assert config['value'] == initial_clock['value'], 'Clock/power configuration changed during run'
                    assert time.monotonic() - start <= timeout, 'Bounded watchdog timeout'
                    time.sleep(0.25)
                final_state = gpu_state(proc.pid, owned)
                telemetry.write(json.dumps(dict(final_observation=True, **final_state)) + '\n'); telemetry.flush()
                assert not final_state['foreign'], 'Foreign GPU task in final observation'
                assert proc.returncode == 0, f'Application exited {proc.returncode}; inspect retained log'
            except BaseException:
                if proc.poll() is None: stop()
                raise
        after = clock_state(); save_json(prefix.with_suffix('.clock_after.json'), after)
        assert after['value'] == initial_clock['value'], 'Clock/power fields changed after run'
        return prefix, prefix.with_suffix('.log').read_text()

    try:
        # CPU disassembly only: prohibit any profiler identity check of timer probes.
        for name, row in arms.items():
            sass = subprocess.check_output([args.cuobjdump, '--dump-sass', row['executable']], text=True)
            actual = {name: function_summary(xs) for name, xs in sass_sections(sass).items()}
            assert actual == row['functions'], 'Compiled executable machine words/resources differ from build record'
            (out / (name + '.sass')).write_text(sass)
        require_idle(gpu_state, out / 'series.preflight.json')
        initial_clock = clock_state(); save_json(out / 'clock_power_initial.json', dict(config=initial_clock, gpu=gpu_state()))
        with (out / 'clock_power_initial.txt').open('w') as stream:
            subprocess.run(['nvidia-smi', '-q', '-d', 'CLOCK,POWER,PERFORMANCE'], stdout=stream, check=True)
        for q, names in [(129, ARMS), (8193, ARMS), (18433, ['disabled', PROBES[0]])]:
            digests = []
            for arm in names:
                key = f'golden_q{q}_{arm}'; prefix, text = run(app(arm, q, verify=True), key, 600)
                assert 'passed_O: 1' in text and 'passed_LSE: 1' in text
                diag = re.findall(r'\[FA_DIAG\] (\S+) candidate_nonfinite=(\d+) reference_nonfinite=(\d+) first_index=(\d+)', text)
                assert len(diag) == 2 and all(int(a) == int(b) == 0 for _, a, b, _ in diag)
                result = parse_output(text, arm, q, arms[arm]); digests.append(result['digests'])
                save(dict(key=key, kind='golden', q=q, arm=arm, passed=True, finite=True, **result))
            assert all(x == digests[0] for x in digests), 'Golden probe/native digest differs'
        native_large = None
        for arm in ARMS:
            key = f'capture_q{Q}_{arm}'; _, text = run(app(arm, Q), key, 600)
            result = parse_output(text, arm, Q, arms[arm])
            if native_large is None: native_large = result['digests']
            assert result['digests'] == native_large, 'Active-window probe changed large-shape output'
            save(dict(key=key, kind='capture', q=Q, arm=arm, full_golden=False, native_digest_identical=True, **result))
        for probe in PROBES:
            for position, arm in enumerate(['disabled', probe, probe, 'disabled']):
                key = f'perf_q{Q}_{probe}_abba{position}_{arm}'; prefix = out / key
                command = [args.nsys, 'profile', '--trace=cuda', '--sample=none', '--cpuctxsw=none',
                           '--export=sqlite', '--output=' + str(prefix)] + app(arm, Q, 10, 10)
                prefix, text = run(command, key, 900)
                times, attributes, kernel = kernel_times(prefix.with_suffix('.sqlite'), 10)
                assert len(times) == 10 and 'ResidualMask' in kernel and 'VariableLength' not in kernel
                assert all(math.isfinite(x) and x > 0 for x in times)
                result = parse_output(text, arm, Q, arms[arm]); assert result['digests'] == native_large
                save(dict(key=key, kind='performance', q=Q, arm=arm, comparison=probe, position=position,
                          ms=times, best_ms=min(times), median_ms=statistics.median(times), attributes=attributes,
                          kernel=kernel, warmup=10, iterations=10, **result))
        save_json(out / 'timeline_complete.json', dict(status='complete', runs=len(rows), time=time.time(),
            no_NCU=True, no_SourceCounters=True, exclusive_clock_window_confirmed=True,
            configured_clock_power_unchanged=True, clock_window_note=args.clock_window_note,
            limitation='No lock-range query or process monitor alone proves clock exclusivity; active clock telemetry is retained for final review. Late1024 has large-shape digest equivalence, not independent full golden.'))
        print('LATE_TIMELINE_RUNTIME_DONE', flush=True)
    except BaseException as error:
        save_json(out / 'timeline_stopped.json', dict(status='ISOLATED_INCOMPLETE_NOT_FORMAL_PERTURBATION_DATA',
            time=time.time(), error=repr(error), traceback=traceback.format_exc(), retained_rows=len(rows),
            automatic_retry=False, no_NCU=True))
        raise


if __name__ == '__main__':
    main()
