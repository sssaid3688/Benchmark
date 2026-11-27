"""Verify actual loaded branches/clocks; no profiled durations enter the model."""
import hashlib,json,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
audit=json.loads((OUT/'named_uniform_patch_audit.json').read_text())
for tag,gate in [('p_control',1),('p_control',0),('u_not_taken',1),('u_taken',0)]:
    module=OUT/f'named_uniform_{tag}.cubin'
    assert hashlib.sha256(module.read_bytes()).hexdigest()==audit['variants'][tag]['sha256']
    stem=f'ncu_named_uniform_{tag}_gate{gate}';prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
    cmd=[NCU,'--clock-control','none','--cache-control','none','--target-processes','all',
        '--kernel-name-base','mangled','--kernel-id','::regex:^_Z13named_uniform:181',
        '--launch-count','1','--section','SourceCounters','--export',str(prefix),
        str(BIN/'b300_fa_named_uniform'),str(module),str(gate)]
    if not monitored_run(cmd,prefix,timeout=240):raise RuntimeError('Invalid profile; inspect before retry')
    with prefix.with_suffix('.source.csv').open('w') as f:
        subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','source','--print-source','sass','--csv'],stdout=f,check=True)
    print('NAMED_UNIFORM_LOADED_SOURCE_EXPORTED',tag,gate,flush=True)
