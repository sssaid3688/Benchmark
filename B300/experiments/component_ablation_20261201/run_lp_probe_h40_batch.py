"""Finite LP probe off/on H40 measurements. Default prints a plan only."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time

P = Path(__file__).resolve().parent
PROBE = P / 'lp_timeline_probe_cpu_v1'
REPO = Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')

def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p, x): Path(p).write_text(json.dumps(x, indent=2) + '\n')

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--run', action='store_true')
    ap.add_argument('--out-dir', type=Path, required=True)
    ap.add_argument('--sequence', type=int, choices=[170100, 510300], required=True)
    ap.add_argument('--order', nargs='+', choices=['off', 'probe'], default=['off', 'probe', 'probe', 'off'])
    ap.add_argument('--samples', type=int, choices=[1, 2, 3], default=2)
    a = ap.parse_args()
    gate = PROBE / 'smoke_v1/result.json'
    plan = dict(shape=[1, 40, a.sequence, 128], order=a.order, samples=a.samples,
                warmup=10, timer_is_last_launch_only=True, clocks_changed=False,
                metric='NSYS main-kernel duration only', finite_start_gap_seconds=60,
                gate=str(gate), monitor_scope='whole profiled process, not exact kernel boundaries')
    if not a.run:
        print(json.dumps(plan, indent=2)); return
    assert sys.platform.startswith('linux')
    assert json.loads(gate.read_text())['status'] == 'PASS'
    assert not a.out_dir.exists(); a.out_dir.mkdir(parents=True)
    sys.path.insert(0, str(P.parent / 'ldred_model_20261127'))
    from run_ablation import gpu_state, process_identity
    from run_keep_score_load_nop import clock_state
    from idle_resident_monitor import ResidentMonitor, assess
    records = []
    save(a.out_dir / 'plan.json', dict(plan, driver_sha256=sha(__file__), gate_sha256=sha(gate)))
    for index, variant in enumerate(a.order):
        out = a.out_dir / f'{index}_{variant}'; out.mkdir()
        command = ['/usr/local/bin/nsys', 'profile', '--trace=cuda', '--sample=none', '--cpuctxsw=none',
                   '--capture-range=cudaProfilerApi', '--capture-range-end=stop', '--force-overwrite=false',
                   '-o', str(out / 'capture'), str(REPO / '.venv-cu13/bin/python'), '-u',
                   str(PROBE / 'run_probe.py'), '--run', '--mode', 'capture', '--sequence', str(a.sequence),
                   '--variant', variant, '--samples', str(a.samples), '--export', '--accuracy-gate', str(gate),
                   '--out-dir', str(out / 'worker')]
        record = dict(status='WAITING_FOR_OBSERVED_GAP', variant=variant, command=command)
        monitor = ResidentMonitor(out, gpu_state, clock_state).start(); proc = None
        save(out / 'status.json', record)
        try:
            monitor.wait_start_gap(timeout=60)
            env = dict(os.environ)
            for key in ['PYTHONPATH', 'CUDA_FORCE_PTX_JIT', 'CUDA_DISABLE_PTX_JIT']: env.pop(key, None)
            with (out / 'run.log').open('w') as stream:
                start = time.monotonic_ns()
                proc = subprocess.Popen(command, stdout=stream, stderr=subprocess.STDOUT, env=env, start_new_session=True)
                monitor.owner = proc.pid; ident = process_identity(proc.pid)
                if ident: monitor.known[proc.pid] = ident['start_ticks']
                record.update(status='RUNNING', pid=proc.pid); save(out / 'status.json', record)
                while proc.poll() is None:
                    assert (time.monotonic_ns() - start) / 1e9 < 900, 'Own capture timeout'
                    time.sleep(.1)
                stop = time.monotonic_ns()
            assert proc.returncode == 0, 'Probe failed; inspect preserved run.log'
            monitor.close()
            observation = assess(monitor.samples, start, stop)
            worker = json.loads((out / 'worker/result.json').read_text())
            assert worker['status'] == 'PASS' and worker['captured_calls'] == a.samples
            with (out / 'export.log').open('w') as stream:
                subprocess.run(['/usr/local/bin/nsys', 'export', '--type=sqlite', '--output', str(out / 'capture.sqlite'),
                                str(out / 'capture.nsys-rep')], stdout=stream, stderr=subprocess.STDOUT, check=True)
            with sqlite3.connect(f'file:{(out / "capture.sqlite").as_posix()}?mode=ro', uri=True) as con:
                names = dict(con.execute('select id,value from StringIds'))
                rows = list(con.execute('select start,end,demangledName,gridX,gridY,gridZ,blockX,blockY,blockZ,dynamicSharedMemory,staticSharedMemory from CUPTI_ACTIVITY_KIND_KERNEL order by start'))
            assert len(rows) == a.samples and len({r[2] for r in rows}) == 1
            assert all('FlashAttentionForwardSm100' in names[r[2]] and r[1] > r[0] for r in rows)
            times = [(r[1] - r[0]) / 1e6 for r in rows]
            record.update(status='RECORDED', shape=plan['shape'], samples_ms=times, best_ms=min(times),
                          best_tflops=4 * 40 * a.sequence ** 2 * 128 / (min(times) * 1e9),
                          attributes=rows[0][3:], kernel=names[rows[0][2]], observation=observation,
                          eligible_for_observed_gap_comparison=observation['labels'] == ['NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'],
                          monitor_scope=plan['monitor_scope'], worker_result_sha256=sha(out / 'worker/result.json'),
                          probe_sha256=sha(out / 'worker/probe.json'), sqlite_sha256=sha(out / 'capture.sqlite'),
                          process_start_ns=start, process_stop_ns=stop)
            save(out / 'result.json', record); records.append(record)
            save(a.out_dir / 'results.json', records)
            print(json.dumps({k: record[k] for k in ['status', 'variant', 'shape', 'samples_ms', 'eligible_for_observed_gap_comparison']}), flush=True)
        except BaseException as error:
            if proc is not None and proc.poll() is None:
                os.killpg(proc.pid, signal.SIGTERM)
                try: proc.wait(timeout=10)
                except subprocess.TimeoutExpired: os.killpg(proc.pid, signal.SIGKILL); proc.wait()
            record.update(status='STOPPED_RETAINED_EVIDENCE', error=repr(error)); raise
        finally:
            monitor.close(); save(out / 'status.json', record)

if __name__ == '__main__': main()
