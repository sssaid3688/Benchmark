"""Hardware-only whole-kernel diagnosis; never a theoretical latency fit."""
import hashlib,json,os,re,struct,subprocess
from run_ablation import OUT,BIN,monitored_run
sha=lambda b:hashlib.sha256(b).hexdigest()
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu';binary=BIN/'b300_fa_ldred32'
raw=binary.read_bytes();sass=(OUT/'ldred32.sass').read_text()
matches=re.findall(r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/',sass)
code=b''.join(struct.pack('<QQ',int(m[2],16),int(m[3],16)) for m in matches)
assert len(code)>50000 and raw.count(code)==1,'Audited ResidualMask SASS must occur exactly in unchanged executable'
metrics=['smsp__warps_eligible.avg.per_cycle_active','smsp__warps_active.avg.per_cycle_active',
         'sm__warps_active.avg.pct_of_peak_sustained_active','smsp__issue_active.avg.per_cycle_active',
         'sm__cycles_active.avg','sm__cycles_active.min','sm__cycles_active.max','sm__cycles_elapsed.avg',
         'sm__pipe_tensor_cycles_active.avg.pct_of_peak_sustained_elapsed',
         'dram__throughput.avg.pct_of_peak_sustained_elapsed','lts__t_sector_hit_rate.pct',
         'smsp__inst_issued.sum','dram__bytes.sum','lts__t_bytes.sum','gpu__time_duration.sum']
cases=[(16,8192),(16,170100),(40,170100)]
plan=dict(status='Finite hardware-only whole-kernel diagnostic plan, frozen before launch',
          metrics=metrics,cases=cases,order=['forward','reverse'],warmups=10,profiled_kernel_launches_per_process=1,
          processes=6,binary=str(binary),binary_sha256=sha(raw),audited_residual_native_words_identical=True,
          residual_sass_sha256=sha((OUT/'ldred32.sass').read_bytes()),clock_control='none',cache_control='none',
          SourceCounters=False,globaltimer=False,source_instrumentation=False,
          durations_are_diagnostic_not_benchmark=True,full_FA_times_used_to_fit_theory=False,
          hypotheses=['Eligible warp supply vs active resident warps','SM-wide imbalance/tail','TC activity vs issue activity and memory demand'],
          limitations=['NCU replay and changing clocks differ from best-sample performance measurements.',
                       'Low aggregate utilization is diagnostic; no single counter proves a causal bottleneck.',
                       'Aligned8192 NoMask specialization is outside the current ResidualMask dependency model.'])
pf=OUT/'whole_kernel_diagnostic_plan.json';assert not pf.exists();pf.write_text(json.dumps(plan,indent=2)+'\n')
dest=OUT/'whole_kernel_diagnostic_runs.json';assert not dest.exists();records=[]
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1');env.pop('CUDA_FORCE_PTX_JIT',None)
for sweep in ['forward','reverse']:
    for h,q in cases if sweep=='forward' else reversed(cases):
        key=f'whole_kernel_{sweep}_h{h}_q{q}';prefix=OUT/key
        assert not prefix.with_suffix('.ncu-rep').exists() and not prefix.with_suffix('.log').exists()
        assert sha(binary.read_bytes())==plan['binary_sha256']
        cmd=[NCU,'--clock-control','none','--cache-control','none','--target-processes','all',
             '--kernel-name-base','demangled','--kernel-name','regex:Sm100FmhaFwdKernelTmaWarpspecialized',
             '--launch-skip','10','--launch-count','1','--metrics',','.join(metrics),'--export',str(prefix),
             str(binary),'--b=1',f'--h={h}',f'--q={q}',f'--k={q}','--d=128','--mask=no','--warmup_iterations=10','--iterations=1']
        assert monitored_run(cmd,prefix,env,300),'Conflict/timeout; preserve failure and do not retry automatically'
        with prefix.with_suffix('.csv').open('w') as out:
            subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv','--print-units','base'],stdout=out,check=True)
        record=dict(key=key,h=h,q=q,sweep=sweep,report_sha256=sha(prefix.with_suffix('.ncu-rep').read_bytes()),
                    csv_sha256=sha(prefix.with_suffix('.csv').read_bytes()),binary_sha256=plan['binary_sha256'])
        records.append(record);dest.write_text(json.dumps(records,indent=2)+'\n')
        print('WHOLE_KERNEL_DIAGNOSTIC_RECORDED',key,flush=True)
print('WHOLE_KERNEL_ALL6_DONE',flush=True)
