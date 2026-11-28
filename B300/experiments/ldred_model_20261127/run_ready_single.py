"""Finite exclusive-GPU experiment; training prediction frozen before holdouts."""
import hashlib,json,os
from run_ablation import OUT,monitored_run
from audit_ready_single import freeze_training
sha=lambda b:hashlib.sha256(b).hexdigest()
plan=json.loads((OUT/'ready_single_plan.json').read_text())
variants={v['arm']:v for v in plan['variants']}
for v in variants.values():assert sha((OUT/v['file']).read_bytes())==v['sha256']
dest=OUT/'ready_single_runs.json';assert not dest.exists();rows=[]
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1');env.pop('CUDA_FORCE_PTX_JIT',None)
def run(key,arm,mode):
    prefix=OUT/('ready_single_'+key);folder=OUT/(prefix.name+'_outputs')
    assert not folder.exists() and not prefix.with_suffix('.log').exists();folder.mkdir()
    v=variants[arm];exe=OUT/v['file'];assert sha(exe.read_bytes())==v['sha256']
    assert monitored_run([str(exe),str(folder),mode],prefix,env,180),'Invalid exclusive monitoring; do not retry'
    log=prefix.with_suffix('.log').read_text();assert 'READY_SINGLE_CHECK_ALL_PASS' in log
    records=[json.loads(s) for s in log.splitlines() if s.startswith('{')]
    expected=2 if mode=='smoke' else 20 if mode=='train' else 120
    assert len(records)==expected and all(r['pass'] for r in records)
    rows.append(dict(key=prefix.name,arm=arm,mode=mode,ordinary_launches=len(records),
                     executable_sha256=v['sha256'],records=records))
    dest.write_text(json.dumps(rows,indent=2)+'\n');print('READY_SINGLE_RECORDED',key,len(records),flush=True)
for arm in variants:run('smoke_'+arm,arm,'smoke')
for arm in plan['training']['order']:run('train_'+arm,arm,'train')
frozen=freeze_training(rows)
for mode,order in [('forward',plan['heldout']['forward_order']),('reverse',plan['heldout']['reverse_order'])]:
    for arm in order:run(mode+'_'+arm,arm,mode)
print('READY_SINGLE_ALL20_DONE',flush=True)
