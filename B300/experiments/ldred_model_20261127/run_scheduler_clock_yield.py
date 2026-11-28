"""Four finite A/B/B/A runs, identical driver and launch geometry."""
from pathlib import Path
import hashlib,json,os
from run_ablation import OUT,monitored_run
a=json.loads((OUT/'scheduler_clock_yield_static_audit.json').read_text());driver=OUT/'scheduler_clock_trace_driver'
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1');env.pop('CUDA_FORCE_PTX_JIT',None)
record=OUT/'scheduler_clock_yield_runs.json';assert not record.exists();rows=[]
for order,arm in enumerate(a['order']):
    v=a[arm];binary=OUT/v['filename'];assert hashlib.sha256(binary.read_bytes()).hexdigest()==v['sha256']
    prefix=OUT/f'scheduler_clock_yield_o{order}_{arm}';folder=prefix.with_name(prefix.name+'_outputs')
    assert not folder.exists() and not prefix.with_suffix('.log').exists();folder.mkdir()
    if not monitored_run([str(driver),str(binary),str(folder)],prefix,env,600):raise RuntimeError('Invalid; inspect')
    configs=[json.loads(s) for s in prefix.with_suffix('.log').read_text().splitlines() if s.startswith('{')]
    assert len(configs)==26 and all(x['pass'] for x in configs)
    rows.append(dict(order=order,arm=arm,mode=v['mode'],driver_sha256=hashlib.sha256(driver.read_bytes()).hexdigest(),
                     cubin_sha256=v['sha256'],prefix=prefix.name,configs=configs))
    record.write_text(json.dumps(rows,indent=2)+'\n');print('CLOCK_YIELD_RECORDED',order,arm,flush=True)
print('CLOCK_YIELD_ALL_DONE',flush=True)
