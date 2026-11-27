#!/usr/bin/env python3
"""Run independent parameter probes only after the priority ablation completes.

Uses the same exclusive-GPU guard. NCU times are diagnostics, not benchmarks.
No full-FA latency is passed into the theory parameter fitting.
"""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

from run_ablation import BIN, OUT, ARMS, monitored_run

NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'

def wait_priority():
    while True:
        log=OUT/'runner.log'
        tail=log.read_text()[-6000:] if log.exists() else ''
        if tail.rstrip().endswith('DONE'):
            return
        running=False
        for p in Path('/proc').glob('[0-9]*/cmdline'):
            try:
                args=p.read_bytes().split(b'\0')
                if any(a.endswith(b'/run_ablation.py') for a in args):
                    running=True
            except (FileNotFoundError, PermissionError, ProcessLookupError):
                pass
        if not running:
            raise RuntimeError('Priority job stopped without DONE; inspect runner.log before running calibrations')
        print('WAIT_PRIORITY',time.time(),flush=True)
        time.sleep(30)

def checked(cmd,key,timeout=1200):
    attempt=0
    while True:
        prefix=OUT/(key+f'_try{attempt}')
        if monitored_run(cmd,prefix,timeout=timeout):return prefix.with_suffix('.log')
        attempt+=1

def main():
    wait_priority()
    (OUT/'calibration_status.json').write_text(json.dumps({'state':'running','started':time.time()}))
    records=[]
    for stem in ['primitive_microbench','tmem_microbench']:
        src=OUT/stem
        dest=BIN/('b300_fa_'+stem)
        shutil.copy2(src,dest)
        args=[str(dest)]
        if stem=='tmem_microbench':args.append(str(OUT/'tmem_microbench.cubin'))
        log=checked(args,stem)
        subprocess.run(['python3',str(OUT/'analyze_primitives.py'),str(log)],check=True,stdout=subprocess.DEVNULL)
        row={'type':'independent_calibration','binary':str(dest),'sha256':hashlib.sha256(dest.read_bytes()).hexdigest(),'log':str(log)}
        if stem=='tmem_microbench':
            row['cubin_sha256']=hashlib.sha256((OUT/'tmem_microbench.cubin').read_bytes()).hexdigest()
        records.append(row)
        (OUT/'calibration_results.json').write_text(json.dumps(records,indent=2))

    bases=['sm__ops_path_tensor_op_utcqmma_src_fp8_dst_fp32_sparsity_off',
           'sm__inst_executed_pipe_xu','sm__inst_executed_pipe_fmaheavy',
           'sm__inst_executed_pipe_fmalite','sm__inst_executed_pipe_tmem']
    metrics=[b+'.avg.peak_sustained' for b in bases]
    metrics += [b+'.sum' for b in bases]
    metrics += ['sm__cycles_elapsed.avg','sm__cycles_active.avg',
                'smsp__inst_issued.sum','smsp__warps_eligible.avg.per_cycle_active',
                'sm__warps_active.avg.pct_of_peak_sustained_active',
                'dram__bytes.sum','lts__t_bytes.sum','gpu__time_duration.sum']
    for arm in ARMS:
        prefix=OUT/('ncu_h16_q8192_'+arm)
        cmd=[NCU,'--target-processes','all','--clock-control','none','--cache-control','none',
             '--kernel-name-base','demangled','--kernel-name','regex:Sm100FmhaFwdKernelTmaWarpspecialized',
             '--launch-skip','10','--launch-count','1','--metrics',','.join(metrics),
             '--force-overwrite','--export',str(prefix),
             str(BIN/('b300_fa_'+arm)),'--b=1','--h=16','--q=8192','--k=8192','--d=128',
             '--mask=no','--warmup_iterations=10','--iterations=1']
        log=checked(cmd,'ncu_h16_q8192_'+arm,timeout=1800)
        with prefix.with_suffix('.csv').open('w') as out:
            subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv'],stdout=out,check=True)
        records.append({'type':'ncu_diagnostics','arm':arm,'log':str(log),'report':str(prefix.with_suffix('.ncu-rep'))})
        (OUT/'calibration_results.json').write_text(json.dumps(records,indent=2))
    # Separate arithmetic kernels establish pipe routing from counters rather
    # than assuming all scalar operations have independent throughput budgets.
    pipe_bases=['sm__inst_executed_pipe_'+p for p in ['xu','fma','fmaheavy','fmalite','alu','lsu','adu']]
    pipe_metrics=[b+s for b in pipe_bases for s in ['.sum','.avg.peak_sustained']]
    pipe_metrics+=['smsp__inst_executed.sum']
    prefix=OUT/'ncu_primitive_pipes'
    cmd=[NCU,'--clock-control','none','--cache-control','none',
         '--kernel-name-base','mangled','--kernel-name','regex:_Z10arithmetic',
         '--launch-count','6','--metrics',','.join(pipe_metrics),'--force-overwrite',
         '--export',str(prefix),str(BIN/'b300_fa_primitive_microbench'),'--ncu-suite']
    log=checked(cmd,'ncu_primitive_pipes',timeout=1800)
    with prefix.with_suffix('.csv').open('w') as out:
        subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','raw','--csv'],stdout=out,check=True)
    records.append({'type':'independent_pipe_routing','log':str(log),'report':str(prefix.with_suffix('.ncu-rep'))})
    (OUT/'calibration_results.json').write_text(json.dumps(records,indent=2))
    (OUT/'calibration_status.json').write_text(json.dumps({'state':'done','finished':time.time()}))
    print('CALIBRATIONS_DONE',flush=True)

if __name__=='__main__':
    main()
