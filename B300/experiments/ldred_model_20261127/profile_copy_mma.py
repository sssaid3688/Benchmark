"""Actual loaded code and dynamic CP/MMA counts; profiling time is not a model input."""
import subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
for mode in (0,1,2):
    stem=f'ncu_copy_mma_mode{mode}';prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
    regex='^_Z14copy_mma_probe'+('ILi128ELb[01]ELi4EE' if mode<2 else '')
    count=2 if mode<2 else 8
    cmd=[NCU,'--clock-control','none','--cache-control','none','--target-processes','all',
        '--kernel-name-base','mangled','--kernel-id',f'::regex:{regex}:{1+20*mode}',
        '--launch-count',str(count),'--section','SourceCounters','--export',str(prefix),
        str(BIN/'b300_fa_copy_mma')]
    if not monitored_run(cmd,prefix,timeout=240):raise RuntimeError('Invalid profile; inspect before retry')
    with prefix.with_suffix('.source.csv').open('w') as f:
        subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','source','--print-source','sass','--csv'],stdout=f,check=True)
    print('COPY_MMA_LOADED_SOURCE_EXPORTED',mode,flush=True)
