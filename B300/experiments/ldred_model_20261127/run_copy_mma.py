"""Run legal, fully completed CP->MMA chains under exclusive GPU use."""
import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'copy_mma_patch_audit.json').read_text())
host=OUT/'copy_mma_boundary'
assert hashlib.sha256(host.read_bytes()).hexdigest()==audit['patched_sha256']
dest=BIN/'b300_fa_copy_mma';shutil.copy2(host,dest)
prefix=OUT/f'copy_mma_try{next_attempt(OUT/"copy_mma")}'
if not monitored_run([str(dest)],prefix,timeout=240):raise RuntimeError('Invalid attempt; inspect before retry')
rows=[json.loads(x) for x in prefix.with_suffix('.log').read_text().splitlines() if x.startswith('{')]
assert len(rows)==24 and all(r['samples']==1180 for r in rows)
prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2))
for ts in (0,1):
    for count in (1,2,4,8):
        selected=sorted((r for r in rows if r['ts']==ts and r['commands']==count),key=lambda r:r['cp_mode'])
        print(json.dumps(dict(ts=ts,commands=count,min=[r['min'] for r in selected],median=[r['median'] for r in selected])),flush=True)
