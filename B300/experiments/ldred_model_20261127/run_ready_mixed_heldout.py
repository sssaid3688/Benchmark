"""Finite mixed-address transfer test; stop on functional failure, never refit."""
import hashlib,json,os
from run_ablation import OUT,monitored_run
sha=lambda b:hashlib.sha256(b).hexdigest()
plan=json.loads((OUT/'ready_mixed_heldout_plan.json').read_text());vs={v['arm']:v for v in plan['variants']}
for v in vs.values():assert sha((OUT/v['file']).read_bytes())==v['sha256']
dest=OUT/'ready_mixed_heldout_runs.json';assert not dest.exists();rows=[]
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1');env.pop('CUDA_FORCE_PTX_JIT',None)
def run(arm,mode):
    prefix=OUT/('ready_mixed_heldout_'+mode+'_'+arm);folder=OUT/(prefix.name+'_outputs');assert not folder.exists();folder.mkdir()
    v=vs[arm];binary=OUT/v['file'];assert sha(binary.read_bytes())==v['sha256']
    assert monitored_run([str(binary),str(folder),mode],prefix,env,180)
    log=prefix.with_suffix('.log').read_text();assert 'READY_SINGLE_CHECK_ALL_PASS' in log
    records=[json.loads(s) for s in log.splitlines() if s.startswith('{')]
    assert len(records)==(8 if mode=='smoke' else 80)
    rows.append(dict(key=prefix.name,arm=arm,mode=mode,ordinary_launches=len(records),records=records,executable_sha256=v['sha256']))
    dest.write_text(json.dumps(rows,indent=2)+'\n');print('READY_MIXED_HELDOUT_RECORDED',mode,arm,len(records),flush=True)
for arm in vs:run(arm,'smoke')
for mode in ['forward','reverse']:
    for arm in plan[mode+'_order']:run(arm,mode)
print('READY_MIXED_HELDOUT_ALL12_DONE',flush=True)
