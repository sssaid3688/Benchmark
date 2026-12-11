"""Bounded exp diagnostics after allhw completes. Matched pair checked at runtime."""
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
PAIR=['poly_const_output_compute_kept','poly_const_output_arithmetic_nop']

def main():
    assert (P/'allhw_complete.json').exists(),'GPU gate: allhw must finish first'
    assert not (P/'exp_runs.json').exists()
    audit=json.loads((P/'exp_pilot_static_audit.json').read_text())
    variants={v['arm']:v for v in audit['variants']}
    arms={a:P/v['filename'] for a,v in variants.items()}
    for a,v in variants.items():assert hashlib.sha256(arms[a].read_bytes()).hexdigest()==v['sha256']
    rows=[]
    def save(r):
        rows.append(r);(P/'exp_runs.json').write_text(json.dumps(rows,indent=2)+'\n')
        print('RECORDED',json.dumps({k:v for k,v in r.items() if k not in ['ms','kernel','digests']}),flush=True)
    def args(a,q,w=10,n=10,verify=False):
        return [str(arms[a]),'--b=1','--h=16',f'--q={q}',f'--k={q}','--d=128','--mask=no',f'--warmup_iterations={w}',f'--iterations={n}']+(['--verify'] if verify else [])
    def run(cmd,key,timeout):
        prefix=P/key;assert not prefix.with_suffix('.log').exists()
        assert monitored_run(cmd,prefix,env,timeout),'Invalid run retained; do not retry blindly'
        return prefix
    def info(prefix,diagnostic=False):
        s=prefix.with_suffix('.log').read_text();d=re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)',s)
        assert len(d)==2
        r=dict(digests=d)
        if diagnostic:
            diag=re.findall(r'\[FA_DIAG\] (\S+) candidate_nonfinite=(\d+) reference_nonfinite=(\d+) first_index=(\d+)',s)
            assert len(diag)==2
            rc=int(re.search(r'EXP_APPLICATION_EXIT (-?\d+)',s)[1]);assert rc in [0,1,255]
            if rc:assert '[FAIL]' in s and ('passed_O: 0' in s or 'passed_LSE: 0' in s)
            r.update(diagnostics=diag,finite=all(int(x[1])==int(x[2])==0 for x in diag),application_exit=rc,
                     passed_O='passed_O: 1' in s,passed_LSE='passed_LSE: 1' in s)
        return r
    approved=set(arms)
    for q in [129,8193]:
        check={}
        for a in list(arms):
            if a not in approved:continue
            key=f'exp_smoke_q{q}_{a}'
            prefix=run([sys.executable,str(Path(__file__).resolve()),'--child']+args(a,q,0,1,True),key,180)
            r=info(prefix,True);save(dict(key=key,kind='output_diagnostic',arm=a,q=q,**r));check[a]=r
            if not r['finite']:
                assert a=='hw_exp48_predoff','Matched polynomial pair must be finite'
                approved.remove(a);save(dict(kind='rejected_nonfinite_probe',arm=a,q=q))
            if a=='original':assert r['passed_O'] and r['passed_LSE'] and r['finite']
        assert check[PAIR[0]]['digests']==check[PAIR[1]]['digests'],'Matched polynomial outputs differ'
        save(dict(kind='matched_pair',q=q,arms=PAIR,digest_identical=True,finite=True))
    for a in arms:
        if a not in approved:continue
        key=f'exp_identity_q8193_{a}';prefix=P/key
        cmd=[NCU,'--clock-control','base','--pipeline-boost-state','stable','--cache-control','none',
             '--kernel-name-base','demangled','--kernel-name','regex:Sm100FmhaFwdKernelTmaWarpspecialized',
             '--launch-skip','0','--launch-count','1','--metrics',
             'gpu__time_duration.sum,gpc__cycles_elapsed.avg.per_second,sm__cycles_elapsed.avg','--export',str(prefix)]+args(a,8193,0,1)
        prefix=run(cmd,key,180);report=prefix.with_suffix('.ncu-rep').read_bytes()
        assert report.count((P/variants[a]['text_filename']).read_bytes())==1
        assert all(report.count((P/v['text_filename']).read_bytes())==0 for b,v in variants.items() if b!=a)
        save(dict(kind='native_identity',key=key,arm=a,q=8193,exact_module=True,**info(prefix)))
    order=[a for a in arms if a in approved]
    for q in [8193,170100]:
        for sweep,seq in enumerate([order,list(reversed(order))]):
            checks={}
            for a in seq:
                key=f'exp_perf_q{q}_s{sweep}_{a}';prefix=P/key
                cmd=['nsys','profile','--trace=cuda','--sample=none','--cpuctxsw=none','--export=sqlite',f'--output={prefix}']+args(a,q)
                prefix=run(cmd,key,900);ts,attrs,kernel=kernel_times(prefix.with_suffix('.sqlite'),10);assert 'ResidualMask' in kernel
                r=info(prefix);checks[a]=r['digests']
                save(dict(key=key,kind='performance',arm=a,q=q,h=16,sweep=sweep,ms=ts,best_ms=min(ts),median_ms=statistics.median(ts),attributes=attrs,kernel=kernel,**r))
            assert checks[PAIR[0]]==checks[PAIR[1]],'Matched pair diverges on performance shape'
    (P/'exp_complete.json').write_text(json.dumps(dict(status='complete',approved_arms=sorted(approved),runs=len(rows),time=time.time()),indent=2)+'\n')
    print('EXP_PILOT_DONE',flush=True)

if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--child':
        r=subprocess.run(sys.argv[2:]);print('EXP_APPLICATION_EXIT',r.returncode,flush=True);sys.exit(0)
    main()
