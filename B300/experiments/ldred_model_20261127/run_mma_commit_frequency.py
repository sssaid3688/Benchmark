#!/usr/bin/env python3
"""Independent MMA parameter calibration with the existing exclusivity guard."""
from collections import Counter,defaultdict
import hashlib,json,re,shutil,subprocess
from pathlib import Path
from run_ablation import OUT,BIN,monitored_run,next_attempt
from analyze_primitives import fit

src=OUT/'mma_commit_frequency'
sass=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(src)],text=True)
(OUT/'mma_commit_frequency.sass').write_text(sass)
audit=[]
for block in sass.split('Function : ')[1:]:
    name=block.splitlines()[0].strip()
    ins=[(int(pc,16),asm.strip()) for pc,asm in re.findall(r'/\*([0-9a-f]+)\*/\s+([^;]+);',block)]
    clocks=[pc for pc,asm in ins if 'SR_CLOCKLO' in asm]
    mmas=[(pc,asm) for pc,asm in ins if 'UTCQMMA' in asm]
    assert len(clocks)==2 and len(mmas)==4,(name,clocks,len(mmas))
    assert all(clocks[0]<pc<clocks[1] for pc,asm in mmas)
    audit.append({'kernel':name,'clocks':[hex(v) for v in clocks],'mmas':mmas,
                  'loop_opcode_counts':dict(Counter(re.sub(r'^@!?[A-Z0-9]+\s+','',a).split()[0] for pc,a in ins if clocks[0]<pc<clocks[1]))})
assert len(audit)==6
(OUT/'mma_commit_frequency_audit.json').write_text(json.dumps({'sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'kernels':audit},indent=2))
dest=BIN/'b300_fa_mma_commit_frequency';shutil.copy2(src,dest)
attempt=next_attempt(OUT/'mma_commit_frequency')
prefix=OUT/('mma_commit_frequency_try'+str(attempt))
if not monitored_run([str(dest)],prefix,timeout=150):raise RuntimeError('Interrupted; inspect before restart')
groups=defaultdict(list)
for line in prefix.with_suffix('.log').read_text().splitlines():
    if line.startswith('{'):
        d=json.loads(line);groups[(d['n'],d['ts'],d['commits_per_tile'],d['batch'])].append(d)
results=[]
for (n,ts,commits,batch),rows in sorted(groups.items()):
    rows.sort(key=lambda r:r['iterations'])
    assert [r['iterations'] for r in rows]==[8,32,128]
    result=fit([r['iterations'] for r in rows],[r['min_cycles'] for r in rows])
    result.update(n=n,ts=ts,commits_per_tile=commits,batch=batch,input_points=rows,cycles_per_k128_tile=result['slope']/batch,
        median_fit=fit([r['iterations'] for r in rows],[r['median_cycles'] for r in rows]),
        interpretation='batch MMA + commit/complete wait/control; throughput asymptote is batch-slope, not FA cycles')
    results.append(result)
assert len(results)==24
prefix.with_suffix('.fit.json').write_text(json.dumps(results,indent=2))
print('MMA_COMMIT_FREQUENCY_DONE',flush=True)
