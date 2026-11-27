import hashlib,json,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
p=json.loads((OUT/'cp_operand_wait_patch_audit.json').read_text())
for arm,source in [('early','cp_operand_boundary'),('wait','cp_operand_wait')]:
 src=OUT/source
 assert hashlib.sha256(src.read_bytes()).hexdigest()==p[arm+'_sha256']
 dest=BIN/('b300_fa_cp_operand_'+arm);shutil.copy2(src,dest)
 prefix=OUT/f'cp_operand_{arm}_try{next_attempt(OUT/("cp_operand_"+arm))}'
 if not monitored_run([str(dest)],prefix,timeout=90):raise RuntimeError('Invalid operand run; inspect')
 rows=[json.loads(x) for x in prefix.with_suffix('.log').read_text().splitlines() if x.startswith('{')]
 assert len(rows)==1 and all(x['samples']==472 and x['consumers']==1 and x['mode']==2 for x in rows)
 prefix.with_suffix('.summary.json').write_text(json.dumps(rows,indent=2))
 print('OPERAND_RUN_DONE',arm,flush=True)
