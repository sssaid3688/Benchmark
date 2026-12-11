"""Explicitly scheduled LP-FA4 versus our H40 kernels. Default plan only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import time
import traceback

P = Path(__file__).resolve().parent
REPO = Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')
COMMIT = 'eea62182ac265dfa264edd5fcc8264d31271124d'
LP_ARMS = ['mxfp8_default', 'mxfp8_broadcast_b1']
OWN_ARMS = ['native_rebuild', 'allhw_exp']


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--phase', choices=['accuracy', 'perf'], required=True)
    ap.add_argument('--run', action='store_true')
    ap.add_argument('--exclusive-clock-window-confirmed', action='store_true')
    ap.add_argument('--clock-window-note', default='')
    ap.add_argument('--repo', type=Path, default=REPO)
    ap.add_argument('--out-dir', type=Path, default=P/'lp_comparison_runs_v1')
    ap.add_argument('--nsys', default='/usr/local/bin/nsys')
    args = ap.parse_args()
    plan = dict(phase=args.phase, LP_arms=LP_ARMS, our_arms=OWN_ARMS,
                shapes=[[1, 40, q, 128] for q in [170100, 510300]],
                accuracy_q=[127, 129, 257, 8193], warmup=10, samples_per_process=10,
                performance_order=LP_ARMS+OWN_ARMS+list(reversed(LP_ARMS+OWN_ARMS)),
                measurement='individual NSYS GPU main-kernel durations; QKV preprocessing excluded',
                user_scheduling='Wait until the complete external frequency experiment finishes',
                differences='LP BF16 output/NHD/BF16-normal then block quantization; our FP16/HND/direct FP8 plus independently generated scales')
    if not args.run:
        print(json.dumps(dict(status='PLAN_ONLY_NO_GPU', **plan), indent=2))
        return
    assert args.exclusive_clock_window_confirmed and args.clock_window_note.strip()
    assert sys.platform.startswith('linux')
    repo, out = args.repo.resolve(), args.out_dir.resolve()
    assert subprocess.check_output(['git', '-C', str(repo), 'rev-parse', 'HEAD'], text=True).strip() == COMMIT
    assert not subprocess.check_output(['git', '-C', str(repo), 'diff', '--name-only', 'HEAD'], text=True).strip(), 'Upstream tracked files changed'
    driver, summary = repo/'comparison_b300/bench_lpfa4.py', repo/'comparison_b300/summarize_nsys.py'
    python = repo/'.venv-cu13/bin/python'
    manifest_path = P/'allhw_exp_build_v2/build_manifest.json'
    manifest = json.loads(manifest_path.read_text())
    arms = {r['arm']: r for r in manifest['arms'] if r['arm'] in OWN_ARMS}
    assert set(arms) == set(OWN_ARMS)
    identities = [r for r in json.loads((P/'allhw_runs.json').read_text()) if r.get('kind') == 'native_identity']
    for name, row in arms.items():
        assert sha(row['executable']) == row['executable_sha256']
        matches = [r for r in identities if r['arm'] == name and r['exact_module']]
        assert len(matches) == 1
        assert matches[0]['function_text_sha256'] in [f['text_sha256'] for f in row['functions'].values()]
    provenance = dict(commit=COMMIT, driver_sha256=sha(driver), summarizer_sha256=sha(summary),
                      own_manifest_sha256=sha(manifest_path),
                      own_executables={a: r['executable_sha256'] for a, r in arms.items()})
    out.mkdir(parents=True, exist_ok=True)
    complete = out/(args.phase+'.complete.json')
    assert not complete.exists() and not (out/(args.phase+'.stopped.json')).exists()
    env = dict(os.environ, FA_OUTPUT_DIGEST='1', FA_VERIFY_DIAG='1')
    for key in ['CUDA_DISABLE_PTX_JIT', 'CUDA_FORCE_PTX_JIT', 'FA_UNIFORM_DUMP_PREFIX', 'PYTHONPATH']:
        env.pop(key, None)
    sys.path.insert(0, str(P.parent/'ldred_model_20261127'))
    from run_ablation import gpu_state, process_identity, kernel_times
    from run_p32_full import monitored_run_now
    from run_keep_score_load_nop import clock_state
    from run_softmax_bypass import output_digest
    initial_clock = clock_state()
    record = dict(status='RUNNING', plan=plan, provenance=provenance,
                  clock_window_note=args.clock_window_note, initial_clock=initial_clock, rows=[])
    save(out/(args.phase+'.partial.json'), record)

    def run(command, key, timeout):
        prefix = out/key
        def checked_state(*a, **kw):
            state = gpu_state(*a, **kw)
            config = clock_state()
            assert config['value'] == initial_clock['value'], 'Clock/power configuration changed'
            return dict(**state, clock_config=config)
        monitored_run_now(command, prefix, env, timeout, gpu_state=checked_state,
                          process_identity=process_identity)
        return prefix

    def add(row):
        record['rows'].append(row)
        save(out/(args.phase+'.partial.json'), record)
        print('RECORDED', row['key'], flush=True)

    def own_command(name, q, verify=False):
        return [arms[name]['executable'], '--b=1', '--h=40', f'--q={q}', f'--k={q}', '--d=128', '--mask=no',
                '--tensor_ring_buffers=1', '--warmup_iterations='+('0' if verify else '10'),
                '--iterations='+('1' if verify else '10')] + (['--verify'] if verify else [])

    try:
        if args.phase == 'accuracy':
            gate = out/'lp_accuracy.json'
            run([str(python), str(driver), '--run', '--mode', 'accuracy', '--repo', str(repo),
                 '--arms', ','.join(LP_ARMS), '--output', str(gate)], 'lp_accuracy', 1800)
            data = json.loads(gate.read_text())
            assert data['status'] == 'PASS'
            add(dict(key='lp_accuracy', gate=str(gate), sha256=sha(gate)))
            for q in [129, 8193]:
                for name in OWN_ARMS:
                    key = f'own_accuracy_q{q}_{name}'
                    prefix = run(own_command(name, q, True), key, 600)
                    log = prefix.with_suffix('.log').read_text()
                    assert 'passed_O: 1' in log and 'passed_LSE: 1' in log
                    add(dict(key=key, arm=name, q=q, golden=True, digests=output_digest(log)))
        else:
            gate_path = out/'accuracy.complete.json'
            gate = json.loads(gate_path.read_text())
            assert gate['status'] == 'PASS' and gate['provenance'] == provenance
            lp_gate = out/'lp_accuracy.json'
            previous = next(r for r in gate['rows'] if r['key'] == 'lp_accuracy')
            assert sha(lp_gate) == previous['sha256']
            native_digests = {}
            all_names = LP_ARMS+OWN_ARMS
            for q in [170100, 510300]:
                for sweep, order in enumerate([all_names, list(reversed(all_names))]):
                    for name in order:
                        key = f'perf_q{q}_s{sweep}_{name}'
                        prefix = out/key
                        command = [args.nsys, 'profile', '--trace=cuda,nvtx', '--sample=none', '--cpuctxsw=none',
                                   '--force-overwrite=false', '-o', str(prefix)]
                        if name in LP_ARMS:
                            output = out/(key+'.run.json')
                            command += ['--capture-range=cudaProfilerApi', '--capture-range-end=stop', str(python), str(driver),
                                        '--run', '--mode', 'profile', '--repo', str(repo), '--arm', name, '--sequence', str(q),
                                        '--accuracy-gate', str(lp_gate), '--output', str(output)]
                        else:
                            command += own_command(name, q)
                        run(command, key, 1200)
                        database = prefix.with_suffix('.sqlite')
                        subprocess.run([args.nsys, 'export', '--type=sqlite', '--output', str(database),
                                        str(prefix.with_suffix('.nsys-rep'))], check=True, stdout=subprocess.DEVNULL)
                        if name in LP_ARMS:
                            target = out/(key+'.summary.json')
                            subprocess.run([str(python), str(summary), '--sqlite', str(database), '--run-json', str(output),
                                            '--output', str(target)], check=True, stdout=subprocess.DEVNULL)
                            result = json.loads(target.read_text())
                            times = result['samples_ms']
                            extra = dict(summary=str(target), kernel=result['all_kernel_records'][0]['name'])
                        else:
                            times, attrs, kernel = kernel_times(database, 10)
                            digests = output_digest(prefix.with_suffix('.log').read_text())
                            prior = native_digests.setdefault((q, name), digests)
                            assert prior == digests, 'Own-kernel repetition changed output'
                            extra = dict(kernel=kernel, attributes=attrs, digests=digests)
                        assert len(times) == 10 and all(t > 0 for t in times)
                        add(dict(key=key, arm=name, q=q, h=40, sweep=sweep, samples_ms=times,
                                 best_ms=min(times), median_ms=statistics.median(times),
                                 best_tflops=(4*40*q*q*128)/(min(times)*1e9), **extra))
        record['status'] = 'PASS'
        record['finished_time'] = time.time()
        save(complete, record)
    except BaseException as error:
        save(out/(args.phase+'.stopped.json'), dict(status='STOPPED_NOT_A_COMPLETE_SERIES', reason=repr(error),
             traceback=traceback.format_exc(), retained_rows=len(record['rows']), automatic_retry=False))
        raise


if __name__ == '__main__':
    main()
