"""Finite ordinary trace runs. No profiler; guarded GPU ownership."""
from pathlib import Path
import hashlib,json,os,subprocess
from run_ablation import OUT,monitored_run
a=json.loads((OUT/'scheduler_clock_trace_static_audit.json').read_text())
driver=OUT/'scheduler_clock_trace_driver'
assert driver.exists();sha=lambda b:hashlib.sha256(b).hexdigest()
record=OUT/'scheduler_clock_trace_runs.json';assert not record.exists();rows=[]
env=dict(os.environ,CUDA_DISABLE_PTX_JIT='1');env.pop('CUDA_FORCE_PTX_JIT',None)
order=['cs1_tail1','cs4_tail0','cs4_tail1','cs1_tail0']
for mode in order:
    v=next(v for v in a['variants'] if v['mode']==mode);binary=OUT/v['filename'];assert sha(binary.read_bytes())==v['sha256']
    prefix=OUT/f'scheduler_clock_trace_{mode}_run';folder=OUT/f'scheduler_clock_trace_{mode}_outputs'
    assert not folder.exists() and not prefix.with_suffix('.log').exists();folder.mkdir()
    if not monitored_run([str(driver),str(binary),str(folder)],prefix,env,600):raise RuntimeError('Invalid run; inspect before any continuation')
    configs=[json.loads(s) for s in prefix.with_suffix('.log').read_text().splitlines() if s.startswith('{')]
    assert len(configs)==26 and all(x['pass'] and len(x['digests'])==20 for x in configs)
    row=dict(mode=mode,driver_sha256=sha(driver.read_bytes()),cubin_sha256=v['sha256'],prefix=prefix.name,configs=configs)
    rows.append(row);record.write_text(json.dumps(rows,indent=2)+'\n');print('SCHEDULER_TRACE_COMPLETE',mode,flush=True)
print('SCHEDULER_TRACE_ALL_DONE',flush=True)
