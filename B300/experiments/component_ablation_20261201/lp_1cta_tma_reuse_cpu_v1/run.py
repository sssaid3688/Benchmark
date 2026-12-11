"""One observed-gap job at a time; no clock/power or external process control."""
import argparse,json,os
from pathlib import Path
from audit import H,sha,audit
from resident_gap import monitored
p=argparse.ArgumentParser();p.add_argument('--run',action='store_true');p.add_argument('--phase',choices=['single','smoke','matrix','counter'],required=True)
p.add_argument('--ts',type=int,choices=[0,1],default=0);p.add_argument('--stages',type=int,choices=[1,2,4],default=1)
p.add_argument('--grid',type=int,choices=[1,148],default=1);p.add_argument('--groups',type=int,default=19)
p.add_argument('--pool',type=int,choices=[1,8,64,256],default=8);p.add_argument('--pattern',type=int,choices=[0,1],default=1)
p.add_argument('--reuse',type=int,choices=[1,2],default=2);p.add_argument('--tma',type=int,choices=[0,1],default=1);p.add_argument('--out-dir',type=Path,required=True);a=p.parse_args()
if not a.run:print(vars(a));raise SystemExit
static=audit();assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
if a.phase in ('matrix','counter'):
    g=json.loads((H/'smoke_v1/result.json').read_text());assert g['status']=='PASS_TMA_SUPPLY_SMOKE' and g['binary_sha256']==sha(H/'tma_supply')
cmd=[str(H/'tma_supply'),'--'+a.phase]
if a.phase in ('single','counter'):
    cmd=[str(H/'tma_supply'),str(a.ts),str(a.stages),str(a.grid),str(a.groups),str(a.pool),str(a.pattern),str(a.tma),str(a.reuse),'1' if a.phase=='counter' else '0']
if a.phase=='counter':raise RuntimeError('Counter collection remains disabled until smoke, matrix and actual-load capture design are reviewed')
env=dict(os.environ)
for n in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(n,None)
log,obs=monitored(cmd,a.out_dir/'profile',env,120,120 if a.phase=='single' else 1200)
rows=[json.loads(l) for l in log.read_text().splitlines() if l.startswith('{')];expected={'single':2,'smoke':384,'matrix':720}[a.phase]
assert len(rows)==expected and all(r['output_exact'] and r['warmup']==10 and r['threads']==512 and r['smem']==190464 for r in rows)
assert all(r['unique_sms']==r['grid'] and len(r['cycles'])==r['grid'] and min(r['cycles'])>0 for r in rows)
r=dict(status='PASS_TMA_SUPPLY_'+a.phase.upper(),binary_sha256=sha(H/'tma_supply'),build_manifest_sha256=sha(H/'build_manifest.json'),
       driver_sha256=sha(__file__),monitor_sha256=sha(H/'resident_gap.py'),static_audit_sha256=sha(H/'static_audit.json'),rows=rows,observation=obs,
       eligible=obs['labels']==['NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'] and len(obs['configured_clock_power'])==1,log_sha256=sha(log))
(a.out_dir/'result.json').write_text(json.dumps(r,indent=2)+'\n');print(json.dumps(dict(status=r['status'],rows=len(rows),eligible=r['eligible'])),flush=True)
