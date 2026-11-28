"""Finite same-PC writer A/B/B/A controls, plus an unchanged NOP reference."""
from pathlib import Path
import hashlib,json,os
from run_ablation import OUT,monitored_run
a=json.loads((OUT/'scheduler_writer_static_audit.json').read_text());driver=OUT/a['driver'];sha=lambda b:hashlib.sha256(b).hexdigest();assert sha(driver.read_bytes())==a['driver_sha256']
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1');env.pop('CUDA_FORCE_PTX_JIT',None)
record=OUT/'scheduler_writer_runs.json';assert not record.exists();rows=[]
order=[('nop',1)]+[(kind,y) for kind in ['cs2rz','mov1'] for y in [1,0,0,1]]
for index,(kind,y) in enumerate(order):
    if kind=='nop':v=dict(a['nop_baseline'],expected_marker=-1)
    else:v=next(v for v in a['variants'] if v['kind']==kind and v['raw_yield']==y)
    binary=OUT/v['filename'];assert sha(binary.read_bytes())==v['sha256']
    prefix=OUT/f'scheduler_writer_o{index}_{kind}_y{y}';folder=prefix.with_name(prefix.name+'_outputs')
    assert not folder.exists() and not prefix.with_suffix('.log').exists();folder.mkdir()
    if not monitored_run([str(driver),str(binary),str(folder),str(v['expected_marker'])],prefix,env,600):raise RuntimeError('Invalid run; inspect before continuing')
    configs=[json.loads(s) for s in prefix.with_suffix('.log').read_text().splitlines() if s.startswith('{')];assert len(configs)==26 and all(x['pass'] for x in configs)
    rows.append(dict(index=index,kind=kind,raw_yield=y,mode=v['mode'],expected_marker=v['expected_marker'],prefix=prefix.name,
                     driver_sha256=a['driver_sha256'],cubin_sha256=v['sha256'],configs=configs))
    record.write_text(json.dumps(rows,indent=2)+'\n');print('WRITER_CONTROL_RECORDED',index,kind,y,flush=True)
neg=[]
for marker in [0,1]:
    prefix=OUT/f'scheduler_writer_negative_marker{marker}';folder=prefix.with_name(prefix.name+'_outputs');assert not folder.exists();folder.mkdir()
    cmd=[str(driver),str(OUT/a['nop_baseline']['filename']),str(folder),str(marker)]
    try:
        ok=monitored_run(cmd,prefix,env,600)
    except RuntimeError as e:
        log=prefix.with_suffix('.log').read_text();assert 'return code 5' in str(e) and 'TAG_MISMATCH' in log
        neg.append(dict(marker=marker,prefix=prefix.name,expected_rejection=True,error=str(e),log_sha256=sha(prefix.with_suffix('.log').read_bytes())))
    else:raise AssertionError(('Negative control did not fail as expected',ok))
(OUT/'scheduler_writer_negative_audit.json').write_text(json.dumps(neg,indent=2)+'\n')
print('SCHEDULER_WRITER_ALL_DONE_WITH_NEGATIVES',flush=True)
