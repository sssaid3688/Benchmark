import subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
if (OUT/'global_handoff_profile_quarantine.json').exists():
    raise RuntimeError('Quarantined after Xid13/43 during SourceCounters replay. Do not retry automatically; inspect the incident and GPU recovery first.')
for mode in (0,1,2):
    stem=f'ncu_global_handoff_mode{mode}';prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
    cmd=[NCU,'--clock-control','none','--cache-control','none','--target-processes','all',
        '--kernel-name-base','mangled','--kernel-id',f'::regex:^_Z14global_handoff:{1+20*mode}',
        '--launch-count','1','--section','SourceCounters','--export',str(prefix),str(BIN/'b300_fa_global_handoff')]
    if not monitored_run(cmd,prefix,timeout=240):raise RuntimeError('Invalid profile; inspect before retry')
    with prefix.with_suffix('.source.csv').open('w') as f:
        subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','source','--print-source','sass','--csv'],stdout=f,check=True)
    print('GLOBAL_HANDOFF_LOADED_SOURCE_EXPORTED',mode,flush=True)
