"""Finite branch-gated calibration; new candidate frozen before formal holdouts."""
import hashlib,json,os
from run_ablation import OUT,monitored_run
from audit_ready_single import inspect_run
sha=lambda b:hashlib.sha256(b).hexdigest()
plan=json.loads((OUT/'ready_gate_plan.json').read_text());variants={v['arm']:v for v in plan['variants']}
for v in variants.values():assert sha((OUT/v['file']).read_bytes())==v['sha256']
protocol=dict(status='Frozen before any gated GPU launch',static_plan_sha256=sha((OUT/'ready_gate_plan.json').read_bytes()),
              training_order=['g1_bypass_fallthrough','g1_bypass_taken','g1_check_fallthrough','g1_check_taken'],
              training_condition=dict(mask=1,windows=32,warmups=10,samples=10),
              formula='L_branch = median(check)-median(bypass)+1, independently for taken/fallthrough; candidate is their arithmetic mean only if they agree within1cycle',
              baseline_predictions=dict(fallthrough=5,taken=14),
              acceptance='Both bypass minimum/median match fixed baseline within1cycle; two L estimates agree within1cycle; every formal single-warp minimum/median matches frozen gap+L+2+branch within1cycle. Do not retune.',
              formal_conditions=dict(gaps=[1,3,7],masks=[1,3,17],windows=[32,128],forward_reverse=True),
              prediction_scope='Conditional PHASECHK-to-SEL chain with uniform address, not complete FA timing',
              ordinary_launches=2012,full_FA_timing_used=False)
f=OUT/'ready_gate_training_plan.json';assert not f.exists();f.write_text(json.dumps(protocol,indent=2)+'\n')
dest=OUT/'ready_gate_runs.json';assert not dest.exists();rows=[]
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1');env.pop('CUDA_FORCE_PTX_JIT',None)
def run(key,arm,mode):
    prefix=OUT/('ready_gate_'+key);folder=OUT/(prefix.name+'_outputs')
    assert not folder.exists() and not prefix.with_suffix('.log').exists();folder.mkdir()
    v=variants[arm];exe=OUT/v['file'];assert sha(exe.read_bytes())==v['sha256']
    assert monitored_run([str(exe),str(folder),mode],prefix,env,180),'Invalid monitoring; no automatic retry'
    log=prefix.with_suffix('.log').read_text();assert 'READY_SINGLE_CHECK_ALL_PASS' in log
    records=[json.loads(s) for s in log.splitlines() if s.startswith('{')]
    expected=2 if mode=='smoke' else 20 if mode=='train' else 120
    assert len(records)==expected and all(r['pass'] for r in records)
    row=dict(key=prefix.name,arm=arm,mode=mode,ordinary_launches=len(records),executable_sha256=v['sha256'],records=records)
    rows.append(row);dest.write_text(json.dumps(rows,indent=2)+'\n');print('READY_GATE_RECORDED',key,len(records),flush=True)
    return row
for arm,v in variants.items():
    if not v['bypass']:run('smoke_'+arm,arm,'smoke')
training={};hashes={}
for arm in protocol['training_order']:
    row=run('train_'+arm,arm,'train');configs,digests=inspect_run(row);hashes.update(digests)
    assert len(configs)==1;training[arm]=configs[0]
estimates={gate:training['g1_check_'+gate]['median']-training['g1_bypass_'+gate]['median']+1 for gate in ['fallthrough','taken']}
baseline=all(abs(training['g1_bypass_'+gate][stat]-expected)<=1 for gate,expected in protocol['baseline_predictions'].items() for stat in ['minimum','median'])
agree=abs(estimates['taken']-estimates['fallthrough'])<=1
L=sum(estimates.values())/2
frozen=dict(status='Frozen before formal gated holdouts',candidate_result_cycles=L,estimates=estimates,
            fixed_baseline_pass=baseline,independent_branch_estimates_agree=agree,training=training,raw_sha256=hashes,
            training_plan_sha256=sha(f.read_bytes()),candidate_accepted_for_FA=False,full_FA_timing_used=False)
f=OUT/'ready_gate_training_frozen.json';assert not f.exists();f.write_text(json.dumps(frozen,indent=2)+'\n')
print('READY_GATE_TRAINING_FROZEN',json.dumps({k:v for k,v in frozen.items() if k not in ['training','raw_sha256']}),flush=True)
for mode,order in [('forward',plan['forward_order']),('reverse',plan['reverse_order'])]:
    for arm in order:run(mode+'_'+arm,arm,mode)
print('READY_GATE_ALL26_DONE',flush=True)
