"""Same binary, runtime active-warp mask; no FA timing input."""
from collections import Counter,defaultdict
import hashlib,json,re,shutil,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
from analyze_primitives import fit
from sass_schedule import read
src=OUT/'warp_partition_probe'
sass=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-sass',str(src)],text=True)
(OUT/'warp_partition_probe.sass').write_text(sass)
ins=read(OUT/'warp_partition_probe.sass')
clocks=[i['pc'] for i in ins if 'SR_CLOCKLO' in i['asm']]
assert len(clocks)==2,clocks
body=[i for i in ins if clocks[0]<i['pc']<clocks[1]]
targets=[i for i in body if i['asm'].startswith('FFMA ')]
backedges=[]
for i in body:
    m=re.search(r'BRA(?:\.U)? .*?0x([a-f0-9]+)',i['asm'])
    if m and int(m[1],16)<i['pc']:backedges.append((int(m[1],16),i['pc']))
assert len(targets)==64 and len(backedges)==1,(len(targets),backedges)
loop=[i for i in body if backedges[0][0]<=i['pc']<=backedges[0][1]]
assert not any(i['asm'].startswith(('LDL','STL')) for i in loop)
audit=dict(sha256=hashlib.sha256(src.read_bytes()).hexdigest(),clocks=clocks,
    target_count=64,backedges=backedges,loop=loop,
    encoded_target_stalls=dict(Counter(i['stall'] for i in targets)),
    interpretation='Measures independent arithmetic streams sharing execution/issue resources; does not separately identify issue and FP32 ports')
(OUT/'warp_partition_audit.json').write_text(json.dumps(audit,indent=2))
dest=BIN/'b300_fa_warp_partition';shutil.copy2(src,dest)
prefix=OUT/f'warp_partition_try{next_attempt(OUT/"warp_partition")}'
if not monitored_run([str(dest)],prefix,timeout=90):raise RuntimeError('Invalid attempt; inspect before restart')
groups=defaultdict(list)
for line in prefix.with_suffix('.log').read_text().splitlines():
    if line.startswith('{'):
        row=json.loads(line);groups[row['sweep'],row['mask']].append(row)
assert len(groups)==44,len(groups)
results=[]
for (sweep,mask),rows in sorted(groups.items()):
    rows.sort(key=lambda r:r['iterations']);assert [r['iterations'] for r in rows]==[128,512,2048]
    f=fit([r['iterations'] for r in rows],[r['min_cycles'] for r in rows])
    f.update(sweep=sweep,mask=mask,active_warps=[w for w in range(16) if mask&(1<<w)],input_points=rows)
    results.append(f)
prefix.with_suffix('.fit.json').write_text(json.dumps(results,indent=2))
print('WARP_PARTITION_DONE',flush=True)
