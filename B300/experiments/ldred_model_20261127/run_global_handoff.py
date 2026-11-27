import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'global_handoff_patch_audit.json').read_text())
src=OUT/'global_handoff_boundary';assert hashlib.sha256(src.read_bytes()).hexdigest()==audit['patched_sha256']
dest=BIN/'b300_fa_global_handoff';shutil.copy2(src,dest)
prefix=OUT/f'global_handoff_try{next_attempt(OUT/"global_handoff")}'
if not monitored_run([str(dest)],prefix,timeout=180):raise RuntimeError('Invalid attempt; inspect before retry')
rows=[json.loads(l) for l in prefix.with_suffix('.log').read_text().splitlines() if l.startswith('{')]
assert len(rows)==27 and all(r['samples']==1180 and len(r['raw_ns'])==1180 for r in rows)
prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2))
print(json.dumps([{k:v for k,v in r.items() if k!='raw_ns'} for r in rows],indent=2))
