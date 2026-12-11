"""2 x 3 native binary factorial: row_sum on/off x O-rescale policy.

Policies fix the rescale-body execution rate, while retaining every original
pipeline wait/release and the final epilogue. All perf measurements are NSYS
main-kernel GPU spans. This is a diagnostic, not an attention optimization.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import time
P=Path(__file__).resolve().parent
sys.path.insert(0,str(P.parent/'ldred_model_20261127'))
from run_ablation import monitored_run,kernel_times
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
env=dict(os.environ,FA_OUTPUT_DIGEST='1',FA_VERIFY_DIAG='1')
env.pop('CUDA_DISABLE_PTX_JIT',None);env.pop('CUDA_FORCE_PTX_JIT',None)

def run(cmd,key,timeout=600):
    prefix=P/key;assert not prefix.with_suffix('.log').exists()
    assert monitored_run(cmd,prefix,env,timeout),'Invalid run; inspect, do not automatically repeat'
    return prefix

def save(row):
    rows.append(row);(P/'corr_policy_runs.json').write_text(json.dumps(rows,indent=2)+'\n')
    print('RECORDED',json.dumps({k:v for k,v in row.items() if k not in ['kernel','ms','digests']}),flush=True)

def args(arm,q,warm=10,iters=10,verify=False):
    return [str(arms[arm]),'--b=1','--h=16',f'--q={q}',f'--k={q}','--d=128','--mask=no',
            f'--warmup_iterations={warm}',f'--iterations={iters}']+(['--verify'] if verify else [])

def digest(prefix):
    result=re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)',prefix.with_suffix('.log').read_text())
    assert len(result)==2;return result

if __name__=='__main__':
    assert (P/'pilot_complete.json').exists()
    assert len(json.loads((P/'pilot_output_diagnostics.json').read_text()))==4
    assert not (P/'corr_policy_runs.json').exists(),'Inspect existing run before any restart'
    audit=json.loads((P/'corr_policy_static_audit.json').read_text())
    arms={v['arm']:P/v['filename'] for v in audit['variants']}
    assert set(arms)=={'native_sum_on','native_sum_off','skip_sum_on','skip_sum_off','execute_sum_on','execute_sum_off'}
    for v in audit['variants']:assert hashlib.sha256(arms[v['arm']].read_bytes()).hexdigest()==v['sha256']
    rows=[]
    (P/'corr_policy_runner_identity.json').write_text(json.dumps(dict(pid=os.getpid(),start=time.time(),argv=sys.argv),indent=2)+'\n')
    for q in [129,8193]:
        ds=[]
        for arm in ['native_sum_on','execute_sum_on']:
            key=f'corr_policy_golden_q{q}_{arm}';prefix=run(args(arm,q,0,1,True),key,180)
            s=prefix.with_suffix('.log').read_text()
            assert 'passed_O: 1' in s and 'passed_LSE: 1' in s
            d=digest(prefix);ds.append(d)
            save(dict(key=key,kind='golden',arm=arm,q=q,passed=True,digests=d))
        assert ds[0]==ds[1], 'Force-execute should preserve O/LSE bitwise on baseline inputs'
    for arm in arms:
        key=f'corr_policy_identity_q8193_{arm}';prefix=P/key
        cmd=[NCU,'--clock-control','base','--pipeline-boost-state','stable','--cache-control','none',
             '--kernel-name-base','demangled','--kernel-name','regex:Sm100FmhaFwdKernelTmaWarpspecialized',
             '--launch-skip','0','--launch-count','1','--metrics',
             'gpu__time_duration.sum,gpc__cycles_elapsed.avg.per_second,sm__cycles_elapsed.avg',
             '--export',str(prefix)]+args(arm,8193,0,1)
        prefix=run(cmd,key,180);report=prefix.with_suffix('.ncu-rep').read_bytes()
        v=next(v for v in audit['variants'] if v['arm']==arm)
        assert report.count((P/v['text_filename']).read_bytes())==1
        for other in audit['variants']:
            if other['arm']!=arm:assert report.count((P/other['text_filename']).read_bytes())==0
        with prefix.with_suffix('.csv').open('w') as f:
            subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv','--print-units','base'],stdout=f,check=True)
        save(dict(key=key,kind='native_identity',arm=arm,q=8193,exact_module=True,digests=digest(prefix)))
    for q in [8193,170100]:
        for sweep,order in enumerate([list(arms),list(reversed(arms))]):
            for arm in order:
                key=f'corr_policy_perf_q{q}_s{sweep}_{arm}';prefix=P/key
                cmd=['nsys','profile','--trace=cuda','--sample=none','--cpuctxsw=none','--export=sqlite',f'--output={prefix}']+args(arm,q)
                prefix=run(cmd,key,900);times,attrs,kernel=kernel_times(prefix.with_suffix('.sqlite'),10)
                assert 'ResidualMask' in kernel
                save(dict(key=key,kind='performance',arm=arm,q=q,h=16,sweep=sweep,ms=times,
                          best_ms=min(times),median_ms=statistics.median(times),attributes=attrs,kernel=kernel,digests=digest(prefix)))
    (P/'corr_policy_complete.json').write_text(json.dumps(dict(status='complete',runs=len(rows),time=time.time()),indent=2)+'\n')
    print('CORR_POLICY_MATRIX_DONE',flush=True)
