"""Execute the frozen prospective check once. Stop on invalid data."""
import hashlib,json,os
from run_ablation import OUT,monitored_run
p=json.loads((OUT/'ready_wait_unroll_plan.json').read_text());variants={r['checks']:r for r in p['records']}
record=OUT/'ready_wait_unroll_runs.json';assert not record.exists();rows=[]
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1');env.pop('CUDA_FORCE_PTX_JIT',None)
jobs=[(f'smoke_n{n}',n,'smoke') for n in p['heldout_body_checks']]
jobs += [(f'o{i}_n{n}',n,'forward' if i<3 else 'reverse') for i,n in enumerate(p['order'])]
for key,n,mode in jobs:
    v=variants[n];exe=OUT/v['filename'];assert hashlib.sha256(exe.read_bytes()).hexdigest()==v['sha256']
    prefix=OUT/('ready_wait_unroll_'+key);folder=OUT/(prefix.name+'_outputs')
    assert not folder.exists() and not prefix.with_suffix('.log').exists();folder.mkdir()
    assert monitored_run([str(exe),str(folder),mode],prefix,env,180)
    log=prefix.with_suffix('.log').read_text();assert 'READY_WAIT_ALL_PASS' in log
    records=[json.loads(s) for s in log.splitlines() if s.startswith('{')]
    assert len(records)==(2 if mode=='smoke' else 120) and all(r['pass'] for r in records)
    rows.append(dict(key=prefix.name,checks=n,mode=mode,executable_sha256=v['sha256'],records=records))
    record.write_text(json.dumps(rows,indent=2)+'\n');print('READY_UNROLL_RECORDED',key,len(records),flush=True)
print('READY_UNROLL_ALL9_DONE',flush=True)
