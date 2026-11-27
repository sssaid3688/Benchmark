"""Audit retry structure and predicate-materialization clock boundary."""
import hashlib,json,re,shutil,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
from sass_schedule import read
src=OUT/'gate_retry_probe'
sass=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-sass',str(src)],text=True)
(OUT/'gate_retry_probe.sass').write_text(sass)
ins=read(OUT/'gate_retry_probe.sass')
clocks=[i for i in ins if 'SR_CLOCKLO' in i['asm']]
checks=[i for i in ins if 'SYNCS.PHASECHK' in i['asm']]
assert len(clocks)==6 and len(checks)==4,(len(clocks),len(checks))
audit=dict(sha256=hashlib.sha256(src.read_bytes()).hexdigest(),clock_reads=clocks,phasechecks=checks,
    limitation='First span includes flag materialization and a global store. Blocking wait compiles its own extra fast check; full path is NOT native FA instruction-identical. Use first-result semantics, not total duration as native handoff cost.')
(OUT/'gate_retry_audit.json').write_text(json.dumps(audit,indent=2))
# Manual audit of predicate -> SEL -> STG -> middle clock is required BEFORE run.
if not (OUT/'gate_retry_manual_audit.json').exists():
    print('AUDIT_READY_REVIEW_SASS_BEFORE_GPU',flush=True)
    raise SystemExit(0)
manual=json.loads((OUT/'gate_retry_manual_audit.json').read_text())
assert manual['sha256']==audit['sha256'] and manual['predicate_dependency_verified'] is True
dest=BIN/'b300_fa_gate_retry';shutil.copy2(src,dest)
prefix=OUT/f'gate_retry_try{next_attempt(OUT/"gate_retry")}'
if not monitored_run([str(dest)],prefix,timeout=60):raise RuntimeError('Invalid attempt; inspect before restart')
rows=[json.loads(x) for x in prefix.with_suffix('.log').read_text().splitlines() if x.startswith('{')]
assert len(rows)==15 and all(r['first_true']+r['first_false']==r['warp_samples'] for r in rows)
prefix.with_suffix('.summary.json').write_text(json.dumps(rows,indent=2))
print('GATE_RETRY_DONE',flush=True)
