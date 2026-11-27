import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
src=OUT/'barrier_handoff_boundary'
assert hashlib.sha256(src.read_bytes()).hexdigest()==json.loads((OUT/'handoff_boundary_patch_audit.json').read_text())['patched_sha256']
dest=BIN/'b300_fa_handoff_boundary';shutil.copy2(src,dest)
prefix=OUT/f'handoff_boundary_try{next_attempt(OUT/"handoff_boundary")}'
if not monitored_run([str(dest)],prefix,timeout=90):raise RuntimeError('Invalid handoff attempt; inspect before retry')
rows=[json.loads(x) for x in prefix.with_suffix('.log').read_text().splitlines() if x.startswith('{')]
assert len(rows)==12 and all(r['samples']==738 for r in rows)
prefix.with_suffix('.summary.json').write_text(json.dumps(rows,indent=2))
print(json.dumps(rows),flush=True)
