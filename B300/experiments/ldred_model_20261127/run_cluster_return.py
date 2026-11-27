"""Audit then monitor the same-binary cluster return control."""
import hashlib,json,re,shutil,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
from sass_schedule import read
src=OUT/'cluster_return_probe'
sass=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-sass',str(src)],text=True)
(OUT/'cluster_return_probe.sass').write_text(sass)
ins=read(OUT/'cluster_return_probe.sass')
clocks=[i for i in ins if 'SR_CLOCKLO' in i['asm']]
def opcode(i):
  return re.sub(r'^@!?[UP]*\d+\s+', '', i['asm']).split()[0]
returns=[i for i in ins if opcode(i)=='SYNCS.ARRIVE.TRANS64.RED.A1T0']
waits=[i for i in ins if opcode(i).startswith('SYNCS.PHASECHK')]
# Two elected go arrivals and one all-producer return, predicated at runtime.
assert len(clocks)==4 and len(returns)==3 and len(waits)==4,(len(clocks),len(returns),len(waits))
audit=dict(sha256=hashlib.sha256(src.read_bytes()).hexdigest(),clock_reads=clocks,
  return_arrivals=returns,waits=waits,
  interpretation='Full same-SM timed roundtrip; local vs remote producer origin is runtime-only',
  limitation='Do not divide by two or treat as pure one-way hardware latency')
(OUT/'cluster_return_audit.json').write_text(json.dumps(audit,indent=2))
dest=BIN/'b300_fa_cluster_return';shutil.copy2(src,dest)
prefix=OUT/f'cluster_return_try{next_attempt(OUT/"cluster_return")}'
if not monitored_run([str(dest)],prefix,timeout=60):raise RuntimeError('Invalid cluster return attempt; inspect before restart')
rows=[json.loads(x) for x in prefix.with_suffix('.log').read_text().splitlines() if x.startswith('{')]
assert len(rows)==27 and all(r['samples']==354 for r in rows)
prefix.with_suffix('.summary.json').write_text(json.dumps(rows,indent=2))
print('CLUSTER_RETURN_DONE',flush=True)
