"""Freeze independent result latency before every formal heldout condition."""
import hashlib,json,os
from run_ablation import OUT,monitored_run
from audit_ready_single import inspect_run
sha=lambda b:hashlib.sha256(b).hexdigest();plan=json.loads((OUT/'ready_result_plan.json').read_text());vs={v['arm']:v for v in plan['variants']}
for v in vs.values():assert sha((OUT/v['file']).read_bytes())==v['sha256']
dest=OUT/'ready_result_runs.json';assert not dest.exists();rows=[]
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1');env.pop('CUDA_FORCE_PTX_JIT',None)
def run(key,arm,mode):
    prefix=OUT/('ready_result_'+key);folder=OUT/(prefix.name+'_outputs');assert not folder.exists();folder.mkdir()
    v=vs[arm];binary=OUT/v['file'];assert sha(binary.read_bytes())==v['sha256']
    arg='single_'+mode if mode in ('forward','reverse') else mode
    assert monitored_run([str(binary),str(folder),arg],prefix,env,180)
    log=prefix.with_suffix('.log').read_text();assert 'READY_SINGLE_CHECK_ALL_PASS' in log
    records=[json.loads(s) for s in log.splitlines() if s.startswith('{')]
    assert len(records)==(2 if mode=='smoke' else 20 if mode=='train' else 40)
    row=dict(key=prefix.name,arm=arm,mode=mode,ordinary_launches=len(records),records=records,executable_sha256=v['sha256'])
    rows.append(row);dest.write_text(json.dumps(rows,indent=2)+'\n');print('READY_RESULT_RECORDED',key,len(records),flush=True)
    return row
for arm in vs:run('smoke_'+arm,arm,'smoke')
training={};hashes={}
for arm in plan['training_order']:
    r=run('train_'+arm,arm,'train');cs,hs=inspect_run(r);assert len(cs)==1;training[arm]=cs[0];hashes.update(hs)
early,late=[training[a] for a in plan['training_order']];L=late['median']-early['median']+2
frozen=dict(status='Frozen before formal heldouts',candidate_result_cycles=L,training=training,raw_sha256=hashes,
            early_baseline_pass=early['median']==3 and early['minimum']==3,
            plan_sha256=sha((OUT/'ready_result_plan.json').read_bytes()),candidate_accepted_for_FA=False,full_FA_timing_used=False)
f=OUT/'ready_result_training_frozen.json';assert not f.exists();f.write_text(json.dumps(frozen,indent=2)+'\n')
print('READY_RESULT_TRAINING_FROZEN',json.dumps(dict(L=L,early=early['median'],late=late['median'],baseline=frozen['early_baseline_pass'])),flush=True)
for mode in ['forward','reverse']:
    for arm in plan[mode+'_order']:run(mode+'_'+arm,arm,mode)
print('READY_RESULT_ALL38_DONE',flush=True)
