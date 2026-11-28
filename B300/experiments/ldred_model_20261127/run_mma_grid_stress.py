from pathlib import Path
import hashlib,json,os
from run_ablation import OUT,monitored_run
a=json.loads((OUT/'mma_grid_stress_static_audit.json').read_text());b=OUT/'mma_grid_stress'
assert hashlib.sha256(b.read_bytes()).hexdigest()==a['executable_sha256']
prefix=OUT/'mma_grid_stress_full';folder=OUT/'mma_grid_stress_full_outputs'
assert not folder.exists() and not prefix.with_suffix('.log').exists();folder.mkdir()
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1');env.pop('CUDA_FORCE_PTX_JIT',None)
assert monitored_run([str(b),str(folder)],prefix,env,600)
log=prefix.with_suffix('.log').read_text();assert 'MMA_GRID_SCALE_ALL_PASS' in log and 'MAXCLUSTERS=74' in log
rows=[json.loads(x) for x in log.splitlines() if x.startswith('{')];assert len(rows)==4 and all(x['rounds']==4096 and x['tiles']==512 and x['pass'] for x in rows)
(OUT/'mma_grid_stress_runs.json').write_text(json.dumps(dict(status='PASS',configs=rows,executable_sha256=a['executable_sha256'],
  log_sha256=hashlib.sha256(prefix.with_suffix('.log').read_bytes()).hexdigest()),indent=2)+'\n')
print('LONG_GRID_STRESS_RECORDED_80_LAUNCHES',flush=True)
