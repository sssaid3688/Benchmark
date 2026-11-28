"""Finite native-FA reuse diagnostic. No SourceCounters and no model fitting."""
import csv,hashlib,json,os,re,statistics,subprocess
from pathlib import Path
from run_ablation import OUT,monitored_run,kernel_times

NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
audit=json.loads((OUT/'native_reuse_static_audit.json').read_text())
arms={v['arm']:OUT/v['filename'] for v in audit['variants']}
for v in audit['variants']: assert hashlib.sha256(arms[v['arm']].read_bytes()).hexdigest()==v['sha256']
file=OUT/'native_reuse_runs.json'
assert not file.exists(), 'Inspect completed or partial state; do not rerun blindly'
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1',FA_OUTPUT_DIGEST='1');env.pop('CUDA_FORCE_PTX_JIT',None)
rows=[]
def save(row):
    rows.append(row);file.write_text(json.dumps(rows,indent=2)+'\n');print('RECORDED',row['key'],flush=True)
def run(cmd,key,timeout=900):
    prefix=OUT/key
    assert not prefix.with_suffix('.log').exists()
    if not monitored_run(cmd,prefix,env,timeout):raise RuntimeError('Invalid run; retain evidence and inspect before continuation')
    return prefix
def args(arm,q,warm=10,iters=10,verify=False):
    return [str(arms[arm]),'--b=1','--h=16',f'--q={q}',f'--k={q}','--d=128','--mask=no',
            f'--warmup_iterations={warm}',f'--iterations={iters}']+(['--verify'] if verify else [])
for rep,q in enumerate([129,8193,8193]):
    ds=[]
    for arm in arms:
        key=f'native_reuse_golden_r{rep}_q{q}_{arm}'
        prefix=run(args(arm,q,0,1,True),key)
        s=prefix.with_suffix('.log').read_text()
        assert 'passed_O: 1' in s and 'passed_LSE: 1' in s
        d=re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)',s);assert len(d)==2;ds.append(d)
        save(dict(key=key,kind='golden',arm=arm,q=q,rep=rep,digests=d,passed=True))
    assert ds[0]==ds[1]
for mode in ['nsys','ncu']:
    for order,arm in enumerate(audit['plan']['order']):
        q=170100;key=f'native_reuse_{mode}_o{order}_{arm}';prefix=OUT/key
        if mode=='nsys':
            cmd=['nsys','profile','--trace=cuda','--sample=none','--cpuctxsw=none','--export=sqlite',
                 f'--output={prefix}']+args(arm,q)
        else:
            cmd=[NCU,'--clock-control','base','--pipeline-boost-state','stable','--cache-control','none',
                 '--kernel-name-base','demangled','--kernel-name','regex:Sm100FmhaFwdKernelTmaWarpspecialized',
                 '--launch-skip','10','--launch-count','10','--metrics',
                 'gpu__time_duration.sum,gpc__cycles_elapsed.avg.per_second,sm__cycles_elapsed.avg',
                 '--export',str(prefix)]+args(arm,q)
        run(cmd,key)
        s=prefix.with_suffix('.log').read_text()
        digest=re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)',s); assert len(digest)==2
        row=dict(key=key,kind=mode,arm=arm,q=q,order=order,digests=digest)
        if mode=='nsys':
            times,attrs,kernel=kernel_times(prefix.with_suffix('.sqlite'),10)
            assert 'ResidualMask' in kernel
            row.update(ms=times,best_ms=min(times),median_ms=statistics.median(times),attributes=attrs,kernel=kernel)
        else:
            with prefix.with_suffix('.csv').open('w') as f:
                subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv','--print-units','base'],stdout=f,check=True)
        save(row)
print('NATIVE_REUSE_ALL_RUNS_DONE',flush=True)
