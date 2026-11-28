from pathlib import Path
import sys,json,hashlib,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
arg=sys.argv[1] if len(sys.argv)>1 else 'ordered'
smoke='smoke' in arg;holdout='holdout' in arg;ordered='ordered' in arg
name='copy_mma_stream'+('_ordered' if ordered else '')+('_holdout' if holdout else '')
audit=json.loads((OUT/(name+('_audit.json' if holdout else '_static_audit.json'))).read_text());src=OUT/name
assert hashlib.sha256(src.read_bytes()).hexdigest()==audit['executable_sha256']
dst=BIN/('b300_fa_'+name);shutil.copy2(src,dst)
assert hashlib.sha256(dst.read_bytes()).hexdigest()==audit['executable_sha256']
stem=name+('_smoke' if smoke else '')
prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
assert monitored_run([str(dst)]+(['smoke'] if smoke else []),prefix,timeout=90),'Invalid run; inspect before retry'
rows=[json.loads(l) for l in prefix.with_suffix('.log').read_text().splitlines() if l.startswith('{')]
assert len(rows)==(9 if smoke else 18 if holdout else 30) and all(r['samples']==(4 if smoke else 1180) and r['smoke']==int(smoke) for r in rows)
prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2))
print('COPY_MMA_STREAM_RUNTIME_PASS',len(rows),'rows; smoke',smoke)
