import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
src=OUT/'local_load_widths';audit=json.loads((OUT/'local_load_widths_static_audit.json').read_text())
assert hashlib.sha256(src.read_bytes()).hexdigest()==audit['executable_sha256']
dst=BIN/'b300_fa_local_load_widths';shutil.copy2(src,dst)
stem='local_load_widths';prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
assert monitored_run([str(dst)],prefix,timeout=240),'Invalid run; inspect before retry'
rows=[json.loads(l) for l in prefix.with_suffix('.log').read_text().splitlines() if l.startswith('{')]
assert len(rows)==54 and all(r['cache']==0 and r['mask']==8192 and len(r['samples'])==10 for r in rows)
prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2))
print('LOCAL_WIDTHS_RUNTIME_PASS',len(rows))
