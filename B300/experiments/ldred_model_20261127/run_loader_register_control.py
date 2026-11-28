"""Finite whole-kernel register-control experiment, with mandatory accuracy gates."""
from pathlib import Path
import hashlib,json,os,re,statistics,time,traceback
from run_ablation import OUT,monitored_run,kernel_times
sha=lambda b:hashlib.sha256(b).hexdigest()
def save(name,obj): (OUT/name).write_text(json.dumps(obj,indent=2)+'\n')
build=json.loads((OUT/'loader_register_build_results.json').read_text())
control=json.loads((OUT/'loader_register_schedule_control.json').read_text())
assert build[0]['baseline_device_words_identical'] and control['static_gate']
arms={f'r{r["budget"]}':{'binary':r['binary'],'sha256':r['binary_sha256']} for r in build}
arms['r48_sched32']={'binary':control['binary'],'sha256':control['binary_sha256']}
order=list(arms)
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1',FA_OUTPUT_DIGEST='1');env.pop('CUDA_FORCE_PTX_JIT',None)
verification=[(127,0),(129,0),(8192,0),(8193,0),(8193,1),(8193,2),(16385,0)]
shapes=[(16,8193),(16,170100),(16,510300),(40,170100)]
plan=dict(status='Frozen before first GPU launch',created=time.time(),arms=arms,
    verification_h16=verification,performance_shapes=shapes,performance_order=['forward','reverse'],
    warmup_launches=10,measured_launches=10,total_samples_per_arm_shape=20,
    statistic='Best valid individual main-kernel GPU duration; all samples and medians retained',
    timer='NSYS CUPTI GPU kernel start/end only, no CPU launch/wait/allocation/other kernels',
    clock_control='none; telemetry retained; sub-percent differences not considered stable by default',
    hypotheses=['Do Load spills / register limits materially constrain whole FA?',
                'Does the non-Load compiler scheduling change explain any benefit?'],
    theoretical_model_fitting=False,NCU=False,production_source_changed=False,
    stop_on='Any golden/digest mismatch, runtime failure, foreign GPU process, or timeout; no automatic retry',
    limitations=['Three source/binary controls are not an isolated spill-latency measurement.',
                'Schedule control applies to ResidualMask, which all performance shapes use.',
                'Large shapes checked by cross-arm output digest, not giant golden.'])
assert not (OUT/'loader_register_run_plan.json').exists()
save('loader_register_run_plan.json',plan)
correctness=[];performance=[];current=None
def args(arm,h,q,verify,warm,iters):
    rec=arms[arm];assert sha(Path(rec['binary']).read_bytes())==rec['sha256']
    return [rec['binary'],'--b=1',f'--h={h}',f'--q={q}',f'--k={q}','--d=128','--mask=no',
            f'--warmup_iterations={warm}',f'--iterations={iters}']+(['--verify'] if verify else [])
def digest(log):
    d=re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)',log)
    assert len(d)==2,(len(d),log[-1000:])
    return d
try:
    for q,rep in verification:
        group={}
        for arm in order:
            current=f'loader_verify_q{q}_rep{rep}_{arm}';prefix=OUT/current
            assert not prefix.with_suffix('.log').exists()
            assert monitored_run(args(arm,16,q,True,0,1),prefix,env,timeout=300)
            log=prefix.with_suffix('.log').read_text()
            assert 'passed_O: 1' in log and 'passed_LSE: 1' in log,log[-2000:]
            group[arm]=digest(log)
            correctness.append(dict(q=q,rep=rep,arm=arm,pass_golden=True,digest=group[arm],log=current+'.log'))
            save('loader_register_correctness.json',correctness)
        assert all(d==group[order[0]] for d in group.values()),group
        print('LOADER_GOLDEN_IDENTICAL',q,rep,flush=True)
    for h,q in shapes:
        reference_digest=None;reference_attrs=None
        for sweep,sequence in enumerate([order,list(reversed(order))]):
            for arm in sequence:
                current=f'loader_perf_h{h}_q{q}_sweep{sweep}_{arm}';prefix=OUT/current
                assert not prefix.with_suffix('.log').exists()
                cmd=['nsys','profile','--trace=cuda','--sample=none','--cpuctxsw=none',
                     '--force-overwrite=false','--export=sqlite',f'--output={prefix}',*args(arm,h,q,False,10,10)]
                assert monitored_run(cmd,prefix,env,timeout=600)
                log=prefix.with_suffix('.log').read_text();d=digest(log)
                if reference_digest is None: reference_digest=d
                assert d==reference_digest,(h,q,arm,'output mismatch')
                ms,attrs,kernel=kernel_times(prefix.with_suffix('.sqlite'),10)
                assert 'ResidualMask' in kernel
                if reference_attrs is None: reference_attrs=attrs
                assert attrs==reference_attrs,(h,q,arm,'launch/resource change',attrs,reference_attrs)
                row=dict(h=h,q=q,sweep=sweep,arm=arm,ms=ms,best_ms=min(ms),median_ms=statistics.median(ms),
                         attributes=attrs,kernel=kernel,digest=d,trace=current,
                         sqlite_sha256=sha(prefix.with_suffix('.sqlite').read_bytes()))
                performance.append(row);save('loader_register_performance.json',performance)
                print('LOADER_PERF',h,q,sweep,arm,'best_ms',min(ms),'median_ms',statistics.median(ms),flush=True)
    save('loader_register_completion.json',dict(status='complete',golden_runs=len(correctness),performance_runs=len(performance),
         main_kernel_samples=sum(len(r['ms']) for r in performance),all_digests_match=True,ended=time.time()))
    print('LOADER_CONTROL_ALL_DONE',flush=True)
except BaseException as e:
    save('loader_register_failure.json',dict(current=current,type=type(e).__name__,error=str(e),traceback=traceback.format_exc(),
         golden_runs=len(correctness),performance_runs=len(performance),time=time.time()))
    raise
