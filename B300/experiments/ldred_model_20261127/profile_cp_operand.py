"""Audit actually loaded SASS for all eight timestamp-boundary copies."""
import json,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
prefix=OUT/f'ncu_cp_operand_try{next_attempt(OUT/"ncu_cp_operand")}'
cmd=[NCU,'--clock-control','none','--cache-control','none','--target-processes','all',
    '--kernel-name-base','mangled','--kernel-id','::regex:^_Z16cp_operand_probe:1',
    '--launch-count','1','--section','SourceCounters','--export',str(prefix),
    str(BIN/'b300_fa_cp_operand_wait')]
if not monitored_run(cmd,prefix,timeout=180):raise RuntimeError('Loaded SASS audit profiling failed; inspect before restart')
with prefix.with_suffix('.source.csv').open('w') as f:
    subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','source',
        '--print-source','sass','--csv'],stdout=f,check=True)
print('LOADED_SASS_EXPORTED',str(prefix),flush=True)
