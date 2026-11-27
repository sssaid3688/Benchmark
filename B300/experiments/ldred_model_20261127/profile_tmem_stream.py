"""Loaded code and dynamic trip-count check; profile timings never used."""
import csv,hashlib,json,re,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
prefix=OUT/f'ncu_tmem_stream_try{next_attempt(OUT/"ncu_tmem_stream")}'
cmd=[NCU,'--clock-control','none','--cache-control','none','--target-processes','all',
     '--kernel-name-base','mangled','--kernel-id','::regex:^_Z11tmem_stream:221',
     '--launch-count','3','--section','SourceCounters','--export',str(prefix),
     str(BIN/'b300_fa_tmem_stream'),str(OUT/'tmem_stream_probe.cubin')]
if not monitored_run(cmd,prefix,timeout=240):raise RuntimeError('Profile interrupted; inspect before retry')
source=prefix.with_suffix('.source.csv')
with source.open('w') as f:
    subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','source','--print-source','sass','--csv'],stdout=f,check=True)
subprocess.run(['python3',str(OUT/'audit_tmem_stream.py'),str(source)],check=True)
