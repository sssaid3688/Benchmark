from pathlib import Path
import hashlib,json,shutil,subprocess,sys
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'fp8_conversion_counter_static_audit.json').read_text())
src=OUT/'fp8_conversion_counter_predicated';dst=BIN/'b300_fa_fp8_conversion_counter'
assert hashlib.sha256(src.read_bytes()).hexdigest()==audit['predicated_sha256']
if len(sys.argv)>1 and sys.argv[1]=='payload':
    for n in [1,16,64]:
        for enabled in [0,1]:subprocess.run([str(dst),str(n),str(enabled)],check=True)
    sys.exit(0)
shutil.copy2(src,dst);assert hashlib.sha256(dst.read_bytes()).hexdigest()==audit['predicated_sha256']
prefix=OUT/f'fp8_conversion_counter_smoke_try{next_attempt(OUT/"fp8_conversion_counter_smoke")}'
assert monitored_run([sys.executable,__file__,'payload'],prefix,timeout=90)
rows=[json.loads(s) for s in prefix.with_suffix('.log').read_text().splitlines() if s.startswith('{')]
assert len(rows)==6 and all(r['pass'] and r['checked']==4096 for r in rows)
assert all(rows[i]['digest']!=rows[i+1]['digest'] for i in range(0,6,2))
record=dict(status='PASS six full-array numerical controls',rows=rows,
    executable_sha256=audit['predicated_sha256'],profile_timing_used=False)
prefix.with_suffix('.results.json').write_text(json.dumps(record,indent=2)+'\n')
print('FP8_CONVERSION_COUNTER_GOLDENS_PASS',flush=True)
