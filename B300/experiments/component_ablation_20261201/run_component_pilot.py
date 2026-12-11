"""Finite, exclusive-GPU native-binary diagnostic; intentionally invalid math arms.

No SourceCounters. Kernel-only timing. Native module identity from NCU report.
Run only after prepare_component_pilot.py passes its exact binary audit.
"""
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time

P = Path(__file__).resolve().parent
OLD = P.parent / 'ldred_model_20261127'
sys.path.insert(0, str(OLD))
from run_ablation import monitored_run, kernel_times

NCU = '/opt/nvidia/nsight-compute/2025.3.1/ncu'
env = dict(os.environ, FA_OUTPUT_DIGEST='1')
env.pop('CUDA_DISABLE_PTX_JIT', None)
env.pop('CUDA_FORCE_PTX_JIT', None)

def run(cmd, key, timeout=600):
    prefix = P / key
    assert not prefix.with_suffix('.log').exists(), 'Inspect prior attempt before any retry'
    ok = monitored_run(cmd, prefix, env, timeout)
    if not ok:
        raise RuntimeError('Run invalidated; inspect retained telemetry. No automatic retry.')
    return prefix

def save(row):
    rows.append(row)
    (P/'pilot_runs.json').write_text(json.dumps(rows, indent=2)+'\n')
    print('RECORDED', json.dumps({k:v for k,v in row.items() if k not in ['ms','kernel','digests']}), flush=True)

def args(arm, q, warm=10, iters=10, verify=False):
    return [str(arms[arm]), '--b=1','--h=16',f'--q={q}',f'--k={q}','--d=128','--mask=no',
            f'--warmup_iterations={warm}',f'--iterations={iters}'] + (['--verify'] if verify else [])

def digest(prefix):
    return re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)', prefix.with_suffix('.log').read_text())

if __name__ == '__main__':
    # Manifest schema agreed with preparer: variants array, baseline arm named original.
    audit = json.loads((P/'pilot_static_audit.json').read_text())
    arms = {v['arm']: P/v['filename'] for v in audit['variants']}
    baseline = 'original'
    assert baseline in arms
    for v in audit['variants']:
        assert hashlib.sha256(arms[v['arm']].read_bytes()).hexdigest() == v['sha256']
    assert not (P/'pilot_runs.json').exists(), 'Inspect partial run; do not restart blindly'
    rows = []
    (P/'pilot_runner_identity.json').write_text(json.dumps(dict(pid=os.getpid(),start=time.time(),argv=sys.argv), indent=2)+'\n')
    # Revalidate correctness of the real baseline. Destructive arms are explicitly not FA implementations.
    for q in [129,8193]:
        key=f'pilot_golden_q{q}_{baseline}'
        prefix=run(args(baseline,q,0,1,True),key)
        s=prefix.with_suffix('.log').read_text()
        assert 'passed_O: 1' in s and 'passed_LSE: 1' in s
        save(dict(key=key,kind='baseline_golden',q=q,arm=baseline,passed=True,digests=digest(prefix)))
    # One ordinary NCU hardware pass per arm: watchdog smoke, resource check and exact loaded code proof.
    for arm in arms:
        key=f'pilot_identity_q8193_{arm}'; prefix=P/key
        cmd=[NCU,'--clock-control','base','--pipeline-boost-state','stable','--cache-control','none',
             '--kernel-name-base','demangled','--kernel-name','regex:Sm100FmhaFwdKernelTmaWarpspecialized',
             '--launch-skip','0','--launch-count','1','--metrics',
             'gpu__time_duration.sum,gpc__cycles_elapsed.avg.per_second,sm__cycles_elapsed.avg',
             '--export',str(prefix)] + args(arm,8193,0,1)
        prefix=run(cmd,key,180)
        report=prefix.with_suffix('.ncu-rep').read_bytes()
        native=(P / next(v['text_filename'] for v in audit['variants'] if v['arm']==arm)).read_bytes()
        assert report.count(native)==1, (arm,'Native text missing or duplicated')
        for v in audit['variants']:
            if v['arm'] != arm:
                assert report.count((P/v['text_filename']).read_bytes())==0, (arm,'Wrong variant code present')
        with prefix.with_suffix('.csv').open('w') as f:
            subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv','--print-units','base'],stdout=f,check=True)
        save(dict(key=key,kind='native_identity',q=8193,arm=arm,exact_module=True,digests=digest(prefix),
                  mathematical_result='baseline' if arm==baseline else 'deliberately invalid performance diagnostic'))
    # Reversed orders, identical warmup count and launch boundary; preserve all samples.
    for q in [8193,170100]:
        for sweep, order in enumerate([list(arms),list(reversed(arms))]):
            for arm in order:
                key=f'pilot_perf_q{q}_s{sweep}_{arm}'; prefix=P/key
                cmd=['nsys','profile','--trace=cuda','--sample=none','--cpuctxsw=none','--export=sqlite',
                     f'--output={prefix}'] + args(arm,q)
                prefix=run(cmd,key,900)
                times,attrs,kernel=kernel_times(prefix.with_suffix('.sqlite'),10)
                assert 'ResidualMask' in kernel
                save(dict(key=key,kind='performance',q=q,h=16,arm=arm,sweep=sweep,ms=times,
                          best_ms=min(times),median_ms=statistics.median(times),attributes=attrs,
                          kernel=kernel,digests=digest(prefix),
                          equivalent_fa_tflops=4*16*q*q*128/min(times)/1e9,
                          note='Equivalent workload for comparison only; modified arms do not compute valid attention.'))
    (P/'pilot_complete.json').write_text(json.dumps(dict(status='pilot complete',runs=len(rows),time=time.time()),indent=2)+'\n')
    print('COMPONENT_PILOT_DONE', flush=True)
