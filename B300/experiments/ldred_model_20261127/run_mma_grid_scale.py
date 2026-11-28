"""Finite GPU grid-scaling probe, protected by the existing idle/foreign-job guard."""
from pathlib import Path
import hashlib,json,os,sys
from run_ablation import OUT,monitored_run
mode=sys.argv[1] if len(sys.argv)>1 else 'smoke'
assert mode in ['smoke','full']
a=json.loads((OUT/'mma_grid_scale_static_audit.json').read_text())
b=OUT/'mma_grid_scale'
assert hashlib.sha256(b.read_bytes()).hexdigest()==a['executable_sha256']
if mode=='full':
    r=json.loads((OUT/'mma_grid_scale_smoke_runs.json').read_text())
    assert r['status']=='PASS' and len(r['configs'])==2 and r['executable_sha256']==a['executable_sha256']
prefix=OUT/('mma_grid_scale_'+mode)
folder=OUT/(prefix.name+'_outputs')
assert not folder.exists() and not prefix.with_suffix('.log').exists()
folder.mkdir()
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1')
env.pop('CUDA_FORCE_PTX_JIT',None)
cmd=[str(b),str(folder)]+(['smoke'] if mode=='smoke' else [])
assert monitored_run(cmd,prefix,env,120 if mode=='smoke' else 900),'Invalid run: inspect before any retry'
log=prefix.with_suffix('.log').read_text()
assert 'MMA_GRID_SCALE_ALL_PASS' in log and 'MAXCLUSTERS=74' in log
rows=[json.loads(s) for s in log.splitlines() if s.startswith('{')]
assert len(rows)==(2 if mode=='smoke' else 32) and all(x['pass'] for x in rows)
record=dict(status='PASS',mode=mode,executable_sha256=a['executable_sha256'],configs=rows,
            log_sha256=hashlib.sha256(prefix.with_suffix('.log').read_bytes()).hexdigest(),
            source_sha256=a['source_sha256'],no_PTX_JIT=True)
(OUT/(prefix.name+'_runs.json')).write_text(json.dumps(record,indent=2)+'\n')
print('MMA_GRID_SCALE_RECORDED',mode,len(rows),flush=True)
