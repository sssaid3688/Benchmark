import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'tmem_publish_native_path_audit.json').read_text())
src=OUT/'tmem_publish_native_path';assert hashlib.sha256(src.read_bytes()).hexdigest()==audit['patched_sha256']
dst=BIN/'b300_fa_tmem_publish_native_path';shutil.copy2(src,dst)
stem='tmem_publish_native_path';prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
if not monitored_run([str(dst)],prefix,timeout=180):raise RuntimeError('Invalid attempt; inspect before retry')
rows=[json.loads(l) for l in prefix.with_suffix('.log').read_text().splitlines() if l.startswith('{')]
assert len(rows)==9 and all(r['samples']==1180 for r in rows)
prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2))
print(json.dumps([{k:v for k,v in r.items() if not k.startswith('raw_')} for r in rows]),flush=True)
