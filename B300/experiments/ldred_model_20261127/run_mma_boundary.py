"""Monitored execution of the audited timestamp-boundary-only calibration copy."""
import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
src=OUT/'mma_ready_handoff_boundary'
audit=json.loads((OUT/'mma_boundary_patch_audit.json').read_text())
assert hashlib.sha256(src.read_bytes()).hexdigest()==audit['patched_sha256']
dest=BIN/'b300_fa_mma_boundary';shutil.copy2(src,dest)
prefix=OUT/f'mma_boundary_try{next_attempt(OUT/"mma_boundary")}'
if not monitored_run([str(dest)],prefix,timeout=90):raise RuntimeError('Invalid boundary attempt; inspect before restart')
rows=[json.loads(x) for x in prefix.with_suffix('.log').read_text().splitlines() if x.startswith('{')]
assert len(rows)==24 and all(r['samples']==354 for r in rows)
prefix.with_suffix('.summary.json').write_text(json.dumps(rows,indent=2))
print('MMA_BOUNDARY_DONE',flush=True)
