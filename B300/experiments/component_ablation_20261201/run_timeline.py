"""Ordinary launches plus NSYS only. No NCU instrumentation of timer probe."""
import hashlib,json,os,re,statistics,sys,time
from pathlib import Path
P=Path(__file__).resolve().parent
sys.path.insert(0,str(P.parent/'ldred_model_20261127'))
from run_ablation import monitored_run,kernel_times
env=dict(os.environ,FA_OUTPUT_DIGEST='1',FA_VERIFY_DIAG='1')
env.pop('CUDA_DISABLE_PTX_JIT',None);env.pop('CUDA_FORCE_PTX_JIT',None)

def main():
    assert (P/'exp_complete.json').exists(),'Prior GPU experiment must finish'
    assert not (P/'timeline_runs.json').exists()
    build=json.loads((P/'timeline_build/build_manifest.json').read_text())
    assert build['status']=='COMPILED_RUNTIME_PENDING' and build['disabled_native_words_identical']
    arms={x['arm']:x for x in build['arms']}
    for x in arms.values():assert hashlib.sha256(Path(x['executable']).read_bytes()).hexdigest()==x['sha256']
    rows=[]
    def save(x):
        rows.append(x);(P/'timeline_runs.json').write_text(json.dumps(rows,indent=2)+'\n')
        print('RECORDED',json.dumps({k:v for k,v in x.items() if k not in ['stamps','ms','kernel','digests']}),flush=True)
    def args(a,q,w=0,n=1,verify=False):
        return [arms[a]['executable'],'--b=1','--h=16',f'--q={q}',f'--k={q}','--d=128','--mask=no',f'--warmup_iterations={w}',f'--iterations={n}']+(['--verify'] if verify else [])
    def run(cmd,key,timeout):
        pref=P/key;assert not pref.with_suffix('.log').exists()
        assert monitored_run(cmd,pref,env,timeout),'Stop and inspect; no blind retry'
        return pref
    def output(pref,arm,q):
        log=pref.with_suffix('.log').read_text()
        d=re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)',log);assert len(d)==2
        stamps=[[int(z) for z in x] for x in re.findall(r'^TL2,STAMP,(\d+),(\d+),(\d+),(\d+),(\d+)$',log,re.M)]
        smid=[[int(z) for z in x] for x in re.findall(r'^TL2,SMID,(\d+),(\d+),(\d+)$',log,re.M)]
        flags=[[int(z) for z in x] for x in re.findall(r'^TL2,RESCALE,(\d+),(\d+),(\d+),(\d+)$',log,re.M)]
        if arm=='probe_w1' and q>=8193:
            assert stamps and smid and flags
            assert len({tuple(x[:4]) for x in stamps})==len(stamps)
            assert all(8<=x[2]<24 for x in stamps)
            for peer in [0,1]:
                for role in [2,6,10,14]:
                    assert any(x[:2]==[peer,role] for x in stamps),(peer,role,'Missing sampled role')
        return dict(digests=d,stamps=stamps,smids=smid,correction_flags=flags,stamp_count=len(stamps))
    for q in [129,8193]:
        ds=[]
        for arm in arms:
            key=f'timeline_golden_q{q}_{arm}';pref=run(args(arm,q,0,1,True),key,240)
            log=pref.with_suffix('.log').read_text();assert 'passed_O: 1' in log and 'passed_LSE: 1' in log
            x=output(pref,arm,q);ds.append(x['digests']);save(dict(key=key,kind='golden',arm=arm,q=q,passed=True,**x))
        assert ds[0]==ds[1],'Probe changed native math'
    for q in [8193,170100]:
        for pos,arm in enumerate(['disabled','probe_w1','probe_w1','disabled']):
            key=f'timeline_perf_q{q}_abba{pos}_{arm}';pref=P/key
            cmd=['nsys','profile','--trace=cuda','--sample=none','--cpuctxsw=none','--export=sqlite',f'--output={pref}']+args(arm,q,10,10)
            pref=run(cmd,key,900);ts,attrs,kernel=kernel_times(pref.with_suffix('.sqlite'),10)
            assert 'ResidualMask' in kernel
            save(dict(key=key,kind='performance',q=q,arm=arm,position=pos,ms=ts,best_ms=min(ts),median_ms=statistics.median(ts),attributes=attrs,kernel=kernel,**output(pref,arm,q)))
        ds=[x['digests'] for x in rows if x['kind']=='performance' and x['q']==q]
        assert all(d==ds[0] for d in ds),'Instrumented repeated output digest mismatch'
    (P/'timeline_complete.json').write_text(json.dumps(dict(status='complete',runs=len(rows),time=time.time(),no_NCU=True),indent=2)+'\n')
    print('TIMELINE_RUNTIME_DONE',flush=True)

if __name__=='__main__':main()
