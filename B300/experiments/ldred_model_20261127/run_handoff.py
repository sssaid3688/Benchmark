#!/usr/bin/env python3
import subprocess,re,json,hashlib
from pathlib import Path
from run_ablation import OUT,BIN,monitored_run,next_attempt
exe=BIN/'b300_fa_barrier_handoff'
subprocess.run(['/usr/local/cuda/bin/nvcc','-std=c++17','-gencode','arch=compute_103a,code=sm_103a','-O3','-lineinfo',str(OUT/'barrier_handoff.cu'),'-o',str(exe)],check=True)
sass=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(exe)],text=True)
(OUT/'barrier_handoff.sass').write_text(sass)
ins=[(int(pc,16),a.strip()) for pc,a in re.findall(r'/\*([0-9a-f]+)\*/\s+([^;]+);',sass)]
audit={'sha256':hashlib.sha256(exe.read_bytes()).hexdigest(),
 'clocks':[(pc,a) for pc,a in ins if 'SR_CLOCKLO' in a],
 'arrive':[(pc,a) for pc,a in ins if 'SYNCS.ARRIVE' in a],
 'wait':[(pc,a) for pc,a in ins if 'SYNCS.PHASECHK' in a]}
assert len(audit['arrive'])==1 and len(audit['clocks'])==5 and audit['wait']
(OUT/'barrier_handoff_audit.json').write_text(json.dumps(audit,indent=2))
attempt=next_attempt(OUT/'barrier_handoff')
prefix=OUT/('barrier_handoff_try'+str(attempt))
if not monitored_run([str(exe)],prefix,timeout=60):raise RuntimeError('Interrupted; inspect and restart deliberately')
print('HANDOFF_DONE',flush=True)
