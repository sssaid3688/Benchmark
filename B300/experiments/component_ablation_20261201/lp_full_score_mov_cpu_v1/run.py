"""Single observed-gap execution; no overlapping GPU jobs."""
import argparse,json,math,os,sqlite3,subprocess,sys
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from prepare import sha,save,validate,ARMS
from resident_gap import monitored
from prepare_recompiled_corr_policy import parse_sections
from run_lp_sw32_runtime import ncu_audit,REPO,NCU
from run_combo_counters import METRICS,OPS,INST,READ,WRITE,integer

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--run',action='store_true');p.add_argument('--phase',choices=['smoke','identity','perf','counters'],required=True)
    p.add_argument('--arm',choices=ARMS,required=True);p.add_argument('--policy',choices=['native','skip','execute'],required=True)
    p.add_argument('--sequence',type=int,choices=[127,257,8065,8193,170100,510300],required=True);p.add_argument('--seed',type=int,default=0);p.add_argument('--out-dir',type=Path,required=True)
    a=p.parse_args();a.ncu=NCU;a.out_dir=a.out_dir.resolve()
    if not a.run:print(vars(a));sys.exit(0)
    assert not a.out_dir.exists();validate(H/'overlay_v1');a.out_dir.mkdir(parents=True)
    if a.phase!='smoke':
        gate=json.loads((H/'gate.json').read_text());assert gate['status']=='PASS_FULL_SCORE_EXP_GATES' and gate['worker_sha256']==sha(H/'worker.py')
    if a.phase in ('perf','counters'):
        df=json.loads((H/'dataflow.json').read_text());assert df['status']=='PASS_FULL_SCORE_EXP_DATAFLOW' and df['non_softmax_semantic_sequences_match'] and df['non_softmax_schedule_controls_match']
        identity=json.loads((H/f'identity_{a.arm}_{a.policy}_v1/result.json').read_text())
        assert identity['status']=='PASS_FULL_SCORE_EXP_IDENTITY' and identity['actual_full_function_bytes_match'] and identity['selected_source_matches']
        assert identity['selected_cubin_sha256']==gate['cases'][a.arm+'/'+a.policy]['selected_cubin_sha256']
        assert sha(Path(identity['ncu_report']))==identity['report_sha256']
    prefix=a.out_dir/'profile/capture'
    cmd=[str(REPO/'.venv-cu13/bin/python'),'-u',str(H/'worker.py'),'--phase',a.phase,'--arm',a.arm,'--policy',a.policy,'--sequence',str(a.sequence),'--seed',str(a.seed),'--out-dir',str(a.out_dir/'worker')]
    if a.phase=='perf':cmd=['/usr/local/bin/nsys','profile','--trace=cuda','--sample=none','--cpuctxsw=none','--capture-range=cudaProfilerApi','--capture-range-end=stop','--force-overwrite=false','-o',str(prefix)]+cmd
    if a.phase in ('identity','counters'):
        metrics=METRICS if a.phase=='counters' else ['gpu__time_duration.sum','sm__cycles_elapsed.avg']
        cmd=[NCU,'--config-file','off','--clock-control','none','--cache-control','none','--profile-from-start','off','--replay-mode','kernel','--kernel-name-base','demangled','--kernel-name','regex:.*FlashAttentionForwardSm100.*','--launch-count','1','--metrics',','.join(metrics),'--export',str(prefix)]+cmd
    env=dict(os.environ)
    for n in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(n,None)
    log,obs=monitored(cmd,a.out_dir/'profile',env,120,1200)
    r=json.loads((a.out_dir/'worker/run.json').read_text());assert r['finite'] and r['repeat_bitwise_equal']
    if a.phase!='smoke':assert r['status']=='CAPTURE_COMPLETE' and r['post_capture_same']
    r.update(worker_record_sha256=sha(a.out_dir/'worker/run.json'),driver_sha256=sha(__file__),monitor_sha256=sha(H/'resident_gap.py'),observation=obs,
             eligible=obs['labels']==['NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'] and len(obs['configured_clock_power'])==1,log_sha256=sha(log))
    if a.phase=='perf':
        db=prefix.with_suffix('.sqlite')
        with (a.out_dir/'export.log').open('w') as f:subprocess.run(['/usr/local/bin/nsys','export','--type=sqlite','--output',str(db),str(prefix.with_suffix('.nsys-rep'))],stdout=f,stderr=subprocess.STDOUT,check=True)
        with sqlite3.connect(f'file:{db.as_posix()}?mode=ro',uri=True) as con:
            names=dict(con.execute('select id,value from StringIds'))
            rows=con.execute('select start,end,demangledName,gridX,gridY,gridZ,blockX,blockY,blockZ,staticSharedMemory,dynamicSharedMemory from CUPTI_ACTIVITY_KIND_KERNEL order by start').fetchall()
        assert len(rows)==2 and all('FlashAttentionForwardSm100' in names[x[2]] and tuple(x[3:])==(148,1,1,512,1,1,0,190464) for x in rows)
        r.update(samples_ms=[(x[1]-x[0])/1e6 for x in rows],kernel_records=rows,sqlite_sha256=sha(db));r['observed_best_ms']=min(r['samples_ms'])
    elif a.phase in ('identity','counters'):
        body=parse_sections((a.out_dir/'worker/selected.sass').read_text())[r['function']];v,u=ncu_audit(a,prefix,body,r)
        assert all(k in v and math.isfinite(float(v[k].replace(',',''))) for k in metrics)
        r.update(metrics={k:v[k] for k in metrics},units={k:u[k] for k in metrics},replay_passes=integer(v['profiler__replayer_passes']))
        if a.phase=='counters':
            w=40*((a.sequence+255)//256)*((a.sequence+127)//128);assert integer(v[OPS])==4*w*256*128*128 and integer(v[INST])==16*w
            dt=float(v['gpu__time_duration.sum'].replace(',',''))*{'ns':1e-9,'us':1e-6,'second':1}[u['gpu__time_duration.sum']]
            cycles=float(v['sm__cycles_elapsed.avg'].replace(',',''));r.update(cycles_per_W=cycles*148/w,MHz=cycles/dt/1e6,raw_reads=integer(v[READ]),raw_writes=integer(v[WRITE]))
    r['status']='PASS_FULL_SCORE_EXP_'+a.phase.upper();save(a.out_dir/'result.json',r)
    print(json.dumps(dict(status=r['status'],arm=a.arm,policy=a.policy,sequence=a.sequence,eligible=r['eligible'],samples_ms=r.get('samples_ms'))),flush=True)
