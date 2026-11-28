"""Evidence-based profiler recovery; no timing data becomes a model parameter."""
from pathlib import Path
import hashlib,json,os,re,struct,subprocess,time,traceback
from run_ablation import OUT,monitored_run
sha=lambda b:hashlib.sha256(b).hexdigest()
plan=json.loads((OUT/'whole_kernel_diagnostic_plan.json').read_text())
failed=OUT/'whole_kernel_forward_h16_q8192.log'
assert 'Failed to prepare kernel for profiling' in failed.read_text()
assert not failed.with_suffix('.ncu-rep').exists()
prior=OUT/'native_reuse_ncu_recovery.json'
assert prior.exists()
assert json.loads((OUT/'loader_register_completion.json').read_text())['status']=='complete','Do not overlap controlled experiments'
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu';exe=Path(plan['binary'])
assert sha(exe.read_bytes())==plan['binary_sha256']
sass=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(exe)],text=True)
(OUT/'whole_kernel_recovery_original.all.sass').write_text(sass)
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
codes=[]
for block in re.split(r'(?=\t\tFunction :)',sass):
    if not block.splitlines() or not block.splitlines()[0].strip().startswith('Function : '):continue
    symbol=block.splitlines()[0].strip().removeprefix('Function : ')
    if 'Sm100FmhaFwdKernelTmaWarpspecialized' not in symbol:continue
    words=b''.join(struct.pack('<QQ',int(m[3],16),int(m[4],16)) for m in re.finditer(pat,block))
    if words:codes.append((symbol,words))
assert codes and all(exe.read_bytes().count(c)==1 for _,c in codes)
rec=dict(status='Finite continuation after diagnosed environment difference; frozen before launch',
         parent_plan_sha256=sha((OUT/'whole_kernel_diagnostic_plan.json').read_bytes()),
         failed_log_sha256=sha(failed.read_bytes()),prior_same_failure_recovery_sha256=sha(prior.read_bytes()),
         only_configuration_change='Unset CUDA_DISABLE_PTX_JIT for profiler; keep binary, metrics, shapes, warmups, clock/cache settings',
         rationale='Earlier native_reuse experiment had the same error with JIT disabled and succeeded with it unset; actual module bytes were audited.',
         cause_proven=False,required_loaded_module_check='Exact native text including all control bits occurs in each report; no substituted kernel accepted',
         finite_runs=6,SourceCounters=False,globaltimer=False,full_FA_timing_used_to_fit_theory=False,
         kernel_candidates=[dict(symbol=s,sha256=sha(c),bytes=len(c)) for s,c in codes])
dest=OUT/'whole_kernel_recovery_plan.json';assert not dest.exists();dest.write_text(json.dumps(rec,indent=2)+'\n')
env=dict(os.environ);env.pop('CUDA_DISABLE_PTX_JIT',None);env.pop('CUDA_FORCE_PTX_JIT',None)
rows=[];key=None
try:
    for sweep in ['forward','reverse']:
        for h,q in plan['cases'] if sweep=='forward' else reversed(plan['cases']):
            key=f'whole_kernel_jitallowed_{sweep}_h{h}_q{q}';prefix=OUT/key
            assert not prefix.with_suffix('.log').exists()
            cmd=[NCU,'--clock-control','none','--cache-control','none','--target-processes','all',
                 '--kernel-name-base','demangled','--kernel-name','regex:Sm100FmhaFwdKernelTmaWarpspecialized',
                 '--launch-skip','10','--launch-count','1','--metrics',','.join(plan['metrics']),'--export',str(prefix),
                 str(exe),'--b=1',f'--h={h}',f'--q={q}',f'--k={q}','--d=128','--mask=no','--warmup_iterations=10','--iterations=1']
            assert monitored_run(cmd,prefix,env,300),'Conflict/timeout; no automatic retry'
            report=prefix.with_suffix('.ncu-rep').read_bytes()
            matched=[dict(symbol=s,sha256=sha(c),bytes=len(c),occurrences=report.count(c)) for s,c in codes if c in report]
            assert matched and all(m['occurrences']==1 for m in matched),'No exact native module or ambiguous copies'
            expected='NoMask' if q%256==0 else 'ResidualMask'
            assert any(expected in m['symbol'] for m in matched),matched
            with prefix.with_suffix('.csv').open('w') as f:
                subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv','--print-units','base'],stdout=f,check=True)
            rows.append(dict(key=key,h=h,q=q,sweep=sweep,exact_native_modules=matched,
                             report_sha256=sha(report),csv_sha256=sha(prefix.with_suffix('.csv').read_bytes())))
            (OUT/'whole_kernel_recovery_runs.json').write_text(json.dumps(rows,indent=2)+'\n')
            print('WHOLE_KERNEL_RECOVERY_RECORDED',key,'exact_native_modules',len(matched),flush=True)
    print('WHOLE_KERNEL_RECOVERY_ALL6_DONE',flush=True)
except BaseException as e:
    (OUT/'whole_kernel_recovery_failure.json').write_text(json.dumps(dict(key=key,error=str(e),traceback=traceback.format_exc(),
         completed=len(rows),time=time.time()),indent=2)+'\n')
    raise
