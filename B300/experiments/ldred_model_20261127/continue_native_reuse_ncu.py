"""Continue only missing NCU runs after a preparation failure; retain failed evidence."""
import hashlib,json,os,re,subprocess
from run_ablation import OUT,monitored_run

NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
static=json.loads((OUT/'native_reuse_static_audit.json').read_text())
file=OUT/'native_reuse_runs.json';rows=json.loads(file.read_text())
assert len(rows)==10 and sum(r['kind']=='nsys' for r in rows)==4
failed=OUT/'native_reuse_ncu_o0_original.log'
assert 'Failed to prepare kernel for profiling' in failed.read_text()
assert not (OUT/'native_reuse_ncu_o0_original.ncu-rep').exists()
record=OUT/'native_reuse_ncu_recovery.json';assert not record.exists()
record.write_text(json.dumps(dict(
    status='planned finite continuation; cause not yet established',
    failed_log=failed.name,failed_log_sha256=hashlib.sha256(failed.read_bytes()).hexdigest(),
    failed_runs_used_for_performance=False,completed_golden_and_nsys_not_rerun=True,
    only_environment_change='unset CUDA_DISABLE_PTX_JIT for profiling both arms',
    reason='Test whether disabled JIT prevents profiler preparation; successful continuation alone is suggestive, not a complete mechanism proof',
    loaded_SASS_check_required=True),indent=2)+'\n')
env=dict(os.environ,FA_OUTPUT_DIGEST='1');env.pop('CUDA_DISABLE_PTX_JIT',None);env.pop('CUDA_FORCE_PTX_JIT',None)
for order,arm in enumerate(static['plan']['order']):
    v=next(v for v in static['variants'] if v['arm']==arm);exe=OUT/v['filename']
    assert hashlib.sha256(exe.read_bytes()).hexdigest()==v['sha256']
    key=f'native_reuse_ncu_jitallowed_o{order}_{arm}';prefix=OUT/key
    assert not prefix.with_suffix('.log').exists()
    cmd=[NCU,'--clock-control','base','--pipeline-boost-state','stable','--cache-control','none',
         '--kernel-name-base','demangled','--kernel-name','regex:Sm100FmhaFwdKernelTmaWarpspecialized',
         '--launch-skip','10','--launch-count','10','--metrics',
         'gpu__time_duration.sum,gpc__cycles_elapsed.avg.per_second,sm__cycles_elapsed.avg',
         '--export',str(prefix),str(exe),'--b=1','--h=16','--q=170100','--k=170100','--d=128',
         '--mask=no','--warmup_iterations=10','--iterations=10']
    if not monitored_run(cmd,prefix,env,900):raise RuntimeError('Invalid run; inspect')
    s=prefix.with_suffix('.log').read_text()
    digest=re.findall(r'\[OUTPUT_DIGEST\] (\S+) bytes=(\d+) fnv1a=(\d+)',s);assert len(digest)==2
    with prefix.with_suffix('.csv').open('w') as f:
        subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv','--print-units','base'],stdout=f,check=True)
    with prefix.with_suffix('.source.csv').open('w') as f:
        subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','source','--print-source','sass','--csv'],stdout=f,check=True)
    rows.append(dict(key=key,kind='ncu',arm=arm,q=170100,order=order,digests=digest,
                     CUDA_DISABLE_PTX_JIT='unset for profiler; loaded SASS must match'))
    file.write_text(json.dumps(rows,indent=2)+'\n');print('NCU_CONTINUATION_RECORDED',key,flush=True)
print('NATIVE_REUSE_NCU_CONTINUATION_DONE',flush=True)
