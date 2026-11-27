import sys,hashlib,json,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
audit=json.loads((OUT/'uniform_branch_patch_audit.json').read_text())
for tag in (sys.argv[1:] or ('fallthrough','taken_next','taken_skip','taken_dynamic')):
    module=OUT/f'uniform_branch_{tag}.cubin'
    assert hashlib.sha256(module.read_bytes()).hexdigest()==audit['variants'][tag]['sha256']
    stem=f'ncu_uniform_branch_{tag}';prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
    cmd=[NCU,'--clock-control','none','--cache-control','none','--target-processes','all',
        '--kernel-name-base','mangled','--kernel-id','::regex:^_Z14uniform_branch:1',
        '--launch-count','3','--section','SourceCounters','--export',str(prefix),
        str(BIN/'b300_fa_uniform_branch'),str(module)]
    if not monitored_run(cmd,prefix,timeout=240):raise RuntimeError('Invalid profile; inspect before retry')
    with prefix.with_suffix('.source.csv').open('w') as f:
        subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','source','--print-source','sass','--csv'],stdout=f,check=True)
    print('UNIFORM_BRANCH_LOADED_SOURCE_EXPORTED',tag,flush=True)
