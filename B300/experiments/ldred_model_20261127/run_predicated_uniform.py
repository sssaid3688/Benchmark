"""Audit/run runtime-predicate control; no FA timing used."""
from collections import Counter,defaultdict
import hashlib,json,re,shutil,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
from analyze_primitives import fit
from sass_schedule import read

src=OUT/'predicated_uniform_probe'
sass=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-sass',str(src)],text=True)
(OUT/'predicated_uniform_probe.sass').write_text(sass)
ins=read(OUT/'predicated_uniform_probe.sass')
clocks=[i['pc'] for i in ins if 'SR_CLOCKLO' in i['asm']]
assert len(clocks)==2,clocks
body=[i for i in ins if clocks[0]<i['pc']<clocks[1]]
targets=[i for i in body if re.search(r'@!?UP\d+ UIADD3 ',i['asm'])]
assert len(targets)==64,len(targets)
backedges=[]
for i in body:
    m=re.search(r'BRA(?:\.U)? .*?0x([a-f0-9]+)',i['asm'])
    if m and int(m[1],16)<i['pc']:backedges.append((int(m[1],16),i['pc']))
assert len(backedges)==1,backedges
audit=dict(sha256=hashlib.sha256(src.read_bytes()).hexdigest(),clocks=clocks,
           target_count=64,backedges=backedges,encoded_target_stalls=dict(Counter(i['stall'] for i in targets)),
           loop=[i for i in body if backedges[0][0]<=i['pc']<=backedges[0][1]],
           limitation='Uniform UP predication only, 64 audited UIADD3 instructions; no FA time input')
(OUT/'predicated_uniform_audit.json').write_text(json.dumps(audit,indent=2))
dest=BIN/'b300_fa_predicated_uniform';shutil.copy2(src,dest)
prefix=OUT/f'predicated_uniform_try{next_attempt(OUT/"predicated_uniform")}'
if not monitored_run([str(dest)],prefix,timeout=60):raise RuntimeError('Invalid attempt; inspect before restart')
groups=defaultdict(list)
for line in prefix.with_suffix('.log').read_text().splitlines():
    if line.startswith('{'):
        row=json.loads(line);groups[row['warps'],row['flag']].append(row)
assert len(groups)==6
results=[]
for (warps,flag),rows in sorted(groups.items()):
    rows.sort(key=lambda r:r['iterations']);assert [r['iterations'] for r in rows]==[64,256,1024]
    f=fit([r['iterations'] for r in rows],[r['min_cycles'] for r in rows]);f.update(warps=warps,flag=flag,input_points=rows,cycles_per_target_including_loop=f['slope']/64)
    results.append(f)
prefix.with_suffix('.fit.json').write_text(json.dumps(results,indent=2))
print('PREDICATED_ISSUE_DONE',flush=True)
