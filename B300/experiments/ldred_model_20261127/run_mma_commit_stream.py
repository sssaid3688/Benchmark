import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
src=OUT/'mma_commit_stream_matched';a=json.loads((OUT/'mma_commit_stream_patch_audit.json').read_text())
assert hashlib.sha256(src.read_bytes()).hexdigest()==a['matched_sha256']
dst=BIN/'b300_fa_mma_commit_stream';shutil.copy2(src,dst)
stem='mma_commit_stream';prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
assert monitored_run([str(dst)],prefix,timeout=240),'Invalid run; inspect before retry'
rows=[json.loads(l) for l in prefix.with_suffix('.log').read_text().splitlines() if l.startswith('{')]
assert len(rows)==96 and all(len(r['samples'])==10 for r in rows)
prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2));print('COMMIT_STREAM_RUNTIME_PASS',len(rows))
