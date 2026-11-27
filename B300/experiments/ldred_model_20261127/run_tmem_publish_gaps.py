import sys,json,hashlib,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
for stem in sys.argv[1:]:
 assert stem in ('tmem_publish_gap3','tmem_publish_gap11','tmem_publish_native_path_gap3','tmem_publish_native_path_gap11')
 src=OUT/stem
 audit=json.loads((OUT/'tmem_publish_gap_controls_audit.json').read_text())
 row=next(x for x in audit['variants'] if x['name']==stem)
 assert hashlib.sha256(src.read_bytes()).hexdigest()==row['sha256']
 dst=BIN/('b300_fa_'+stem);shutil.copy2(src,dst)
 prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
 assert monitored_run([str(dst)],prefix,timeout=180),'Invalid attempt; inspect before retry'
 rows=[json.loads(l) for l in prefix.with_suffix('.log').read_text().splitlines() if l.startswith('{')]
 assert len(rows)==9 and all(r['samples']==1180 for r in rows)
 prefix.with_suffix('.results.json').write_text(json.dumps(rows,indent=2))
 print(stem,[(r['producers'],r['delay'],r['min_last_start'],r['median_last_start']) for r in rows],flush=True)
