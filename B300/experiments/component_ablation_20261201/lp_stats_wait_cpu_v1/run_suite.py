"""Serial, gap-monitored two-shape suite after both frozen smoke gates pass."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

H = Path(__file__).resolve().parent
def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--run', action='store_true')
    a = ap.parse_args()
    assert sha(H/'run.py') == '05cccd9e22111ee35350c2c3161f5298de41e299056f02ce6cbc68b706551168'
    gates = {}
    for name, status in [('smoke_v1', 'PASS_STATS_WAIT_ALL_SHAPES_AND_STATIC_GATE'),
                         ('even_boundary_v1', 'PASS_PERSISTENT_EVEN_N_BOUNDARY')]:
        p = H/name/'gate.json'
        g = json.loads(p.read_text())
        assert g['status'] == status
        gates[name] = sha(p)
    jobs = [('identity', arm, 8193) for arm in ('control', 'skip_interior_wait')]
    jobs += [(phase, arm, q) for phase in ('perf', 'counters')
             for q in (170100, 510300) for arm in ('control', 'skip_interior_wait')]
    if not a.run:
        print(json.dumps(dict(gates=gates, jobs=jobs, GPU_launches=0))); return
    ledger = H/'suite_v1.json'
    assert not ledger.exists()
    record = dict(gates=gates, driver_sha256=sha(H/'run.py'), wrapper_sha256=sha(Path(__file__)), jobs=[])
    def save():
        ledger.write_text(json.dumps(record, indent=2)+'\n')
    save()
    for phase, arm, q in jobs:
        for name, digest in gates.items():
            assert sha(H/name/'gate.json') == digest
        out = H/(f'identity_{arm}_v1' if phase == 'identity' else f'{phase}_{arm}_{q}_v1')
        assert not out.exists()
        cmd = [sys.executable, '-u', str(H/'run.py'), '--run', '--phase', phase,
               '--arm', arm, '--sequence', str(q), '--out-dir', str(out), '--gap-timeout', '120', '--timeout', '1200']
        if arm != 'control' and phase != 'identity':
            cmd += ['--control-object', str(H/f'perf_control_{q}_v1/worker/selected.o')]
        row = dict(phase=phase, arm=arm, sequence=q, command=cmd, state='RUNNING')
        record['jobs'].append(row); save()
        code = subprocess.call(cmd)
        row['exit_code'] = code
        row['state'] = 'FINISHED' if code == 0 else 'STOPPED_RETAINED'; save()
        if code != 0:
            raise SystemExit(code)
        p = out/'result.json'; r = json.loads(p.read_text())
        assert r['status'] == 'PASS_STATS_WAIT_'+phase.upper()
        row.update(result=str(p), result_sha256=sha(p), eligible=r['eligible']); save()
    record['status'] = 'ALL_TEN_JOBS_COMPLETE_REVIEW_ELIGIBILITY'; save()
    print(record['status'], flush=True)

if __name__ == '__main__':
    main()
