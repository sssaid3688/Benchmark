"""Start LP-FA4 correctness in an observed GPU gap; never claim clean timing."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

P = Path(__file__).resolve().parent
REPO = Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', action='store_true')
    parser.add_argument('--out-dir', type=Path, default=P/'lp_accuracy_opportunistic_v1')
    args = parser.parse_args()
    if not args.run:
        print('PLAN: start in a process-free GPU gap; record later concurrency; correctness only, no timing claim')
        return
    assert sys.platform.startswith('linux')
    out = args.out_dir.resolve()
    assert not out.exists(), 'Retain previous evidence; use a fresh directory'
    out.mkdir()
    sys.path.insert(0, str(P.parent/'ldred_model_20261127'))
    from run_ablation import gpu_state, process_identity
    driver = REPO/'comparison_b300/bench_lpfa4.py'
    command = [str(REPO/'.venv-cu13/bin/python'), '-u', str(driver), '--run', '--mode', 'accuracy',
               '--repo', str(REPO), '--arms', 'mxfp8_default,mxfp8_broadcast_b1', '--output', str(out/'accuracy.json')]
    record = dict(status='WAITING_FOR_START_GAP', command=command,
        driver_sha256=hashlib.sha256(driver.read_bytes()).hexdigest(),
        authorization='User requested use of gaps while tensor_freq is not running',
        timing='No performance claims; foreign processes and frequency changes may occur during correctness')
    save = lambda: (out/'status.json').write_text(json.dumps(record, indent=2)+'\n')
    save()
    proc = None
    try:
        deadline = time.monotonic()+120
        with (out/'telemetry.jsonl').open('w') as monitor, (out/'run.log').open('w') as log:
            while True:
                state = gpu_state()
                monitor.write(json.dumps(dict(stage='preflight', **state))+'\n'); monitor.flush()
                if not state['apps'] and int(state['gpu'].split(',')[0]) <= 5:
                    break
                assert time.monotonic() < deadline, 'No start gap within 120 seconds; nothing launched'
                time.sleep(0.5)
            env = dict(os.environ)
            for name in ['PYTHONPATH', 'CUDA_FORCE_PTX_JIT', 'CUDA_DISABLE_PTX_JIT']:
                env.pop(name, None)
            log.write('COMMAND '+json.dumps(command)+'\n'); log.flush()
            proc = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env, start_new_session=True)
            owned = {}
            identity = process_identity(proc.pid)
            if identity:
                owned[proc.pid] = identity['start_ticks']
            record.update(status='CORRECTNESS_RUNNING', pid=proc.pid, started=time.time())
            save(); print('STARTED_LP_ACCURACY', proc.pid, flush=True)
            started = time.monotonic()
            foreign_seen = set()
            while proc.poll() is None:
                state = gpu_state(proc.pid, owned)
                foreign_seen.update(state['foreign'])
                monitor.write(json.dumps(dict(stage='correctness', **state))+'\n'); monitor.flush()
                assert time.monotonic()-started < 1800, 'Correctness/JIT watchdog exceeded 1800 seconds'
                time.sleep(0.25)
            record.update(returncode=proc.returncode, foreign_processes_observed=sorted(foreign_seen), ended=time.time())
            assert proc.returncode == 0, 'LP-FA4 correctness/JIT failed; inspect preserved run.log'
            result = json.loads((out/'accuracy.json').read_text())
            assert result['status'] == 'PASS'
            record['status'] = 'PASS_CORRECTNESS_ONLY'
            save(); print(record['status'], flush=True)
    except BaseException as error:
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL); proc.wait()
        record.update(status='STOPPED', reason=repr(error), ended=time.time())
        save()
        raise


if __name__ == '__main__':
    main()
