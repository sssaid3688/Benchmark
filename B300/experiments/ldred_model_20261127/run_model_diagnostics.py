#!/usr/bin/env python3
"""Full-FA counters validate model hypotheses; never used as latency parameters."""
import subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
prefix=OUT/'ncu_model_q170100'
if prefix.with_suffix('.ncu-rep').exists():raise RuntimeError('Existing report; refusing to overwrite')
cmd=[NCU,'--clock-control','base','--cache-control','none','--target-processes','all',
 '--kernel-name-base','demangled','--kernel-name','regex:Sm100FmhaFwdKernelTmaWarpspecialized',
 '--launch-skip','10','--launch-count','1',
 '--section','SpeedOfLight','--section','WarpStateStats','--section','SourceCounters',
 '--section','MemoryWorkloadAnalysis','--export',str(prefix),
 str(BIN/'b300_fa_ldred32'),'--b=1','--h=16','--q=170100','--k=170100','--d=128',
 '--mask=no','--warmup_iterations=10','--iterations=1']
attempt=next_attempt(prefix)
run=OUT/(prefix.name+'_try'+str(attempt))
if not monitored_run(cmd,run,timeout=600):raise RuntimeError('Diagnostic interrupted; inspect log and retry deliberately')
for page in ['raw','details']:
 with (OUT/(prefix.name+'_'+page+'.csv')).open('w') as f:
  subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page',page,'--csv','--print-units','base'],stdout=f,check=True)
print('MODEL_DIAGNOSTICS_DONE',flush=True)
