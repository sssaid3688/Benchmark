"""Finite, exclusive-GPU paired test; stop on any failure, no implicit retries."""
import hashlib,json,os
from run_ablation import OUT,monitored_run
a=json.loads((OUT/'ready_wait_mode_static_audit.json').read_text())
arms={v['arm']:OUT/v['filename'] for v in a['variants']}
for v in a['variants']:assert hashlib.sha256(arms[v['arm']].read_bytes()).hexdigest()==v['sha256']
record=OUT/'ready_wait_mode_runs.json';assert not record.exists();rows=[]
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1');env.pop('CUDA_FORCE_PTX_JIT',None)
jobs=[('smoke_'+arm,arm,'smoke') for arm in ['test','try']]
jobs += [(f'o{i}_{arm}',arm,'forward' if i<2 else 'reverse') for i,arm in enumerate(a['plan']['order'])]
for key,arm,mode in jobs:
    prefix=OUT/('ready_wait_mode_'+key);folder=OUT/(prefix.name+'_outputs')
    assert not folder.exists() and not prefix.with_suffix('.log').exists();folder.mkdir()
    assert monitored_run([str(arms[arm]),str(folder),mode],prefix,env,180),'Invalid monitoring; inspect state'
    log=prefix.with_suffix('.log').read_text();assert 'READY_WAIT_ALL_PASS' in log
    records=[json.loads(s) for s in log.splitlines() if s.startswith('{')]
    expected=2 if mode=='smoke' else 240
    assert len(records)==expected and all(r['pass'] for r in records)
    rows.append(dict(key=prefix.name,arm=arm,mode=mode,ordinary_launches=len(records),
                     executable_sha256=hashlib.sha256(arms[arm].read_bytes()).hexdigest(),records=records))
    record.write_text(json.dumps(rows,indent=2)+'\n');print('READY_WAIT_RECORDED',key,len(records),flush=True)
print('READY_WAIT_ALL6_DONE',flush=True)
