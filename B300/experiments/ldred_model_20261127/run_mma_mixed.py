"""Audit before launch; estimate mixed SS/TS service using endpoint/holdout fits."""
from collections import Counter,defaultdict
import hashlib,json,re,shutil,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
src=OUT/'mma_mixed_probe'
sass=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-sass',str(src)],text=True)
(OUT/'mma_mixed_probe.sass').write_text(sass)
blocks=sass.split('Function : ')[1:]
assert len(blocks)==1,len(blocks)
block=blocks[0];name=block.splitlines()[0].strip()
ins=[(int(pc,16),asm.strip()) for pc,asm in re.findall(r'/\*([0-9a-f]+)\*/\s+([^;]+);',block)]
clocks=[pc for pc,asm in ins if 'SR_CLOCKLO' in asm]
mmas=[(pc,asm) for pc,asm in ins if 'UTCQMMA' in asm]
assert len(clocks)==2 and len(mmas)==8,(clocks,len(mmas))
assert all(clocks[0]<pc<clocks[1] for pc,a in mmas)
timed=[(pc,a) for pc,a in ins if clocks[0]<pc<clocks[1]]
assert not any(re.search(r'\b(?:LDL|STL)\b',a) for pc,a in timed),'timed local spill'
backs=[]
for pc,a in timed:
    m=re.search(r'\bBRA(?:\.U)?\s+(?:!?UP\d+,\s*)?(0x[0-9a-f]+)',a)
    if m and int(m[1],16)<pc:
        backs.append({'from':hex(pc),'to':m[1],'body_mmas':sum(int(m[1],16)<=p<=pc for p,_ in mmas)})
assert sum(b['body_mmas']==4 for b in backs)==2,backs
audit={'sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'kernel':name,'clocks':[hex(x) for x in clocks],
       'mmas':[(hex(p),a) for p,a in mmas],'backedges':backs,
       'timed_opcode_counts':dict(Counter(re.sub(r'^@!?[A-Z0-9]+\s+','',a).split()[0] for pc,a in timed)),
       'interpretation':'Same binary; grouping changes runtime SS/TS order and loop-control frequency. Disjoint outputs/immutable TS source. Not an alias or full-FA experiment.'}
(OUT/'mma_mixed_audit.json').write_text(json.dumps(audit,indent=2))
dest=BIN/'b300_fa_mma_mixed';shutil.copy2(src,dest)
prefix=OUT/f'mma_mixed_try{next_attempt(OUT/"mma_mixed")}'
if not monitored_run([str(dest)],prefix,timeout=180):raise RuntimeError('Invalid attempt; inspect before retry')
rows=[json.loads(x) for x in prefix.with_suffix('.log').read_text().splitlines() if x.startswith('{')]
assert len(rows)==32 and all(len(r['samples'])==10 for r in rows)
groups=defaultdict(list)
for r in rows:groups[r['sweep'],r['grouping']].append(r)
fits=[]
for (sweep,grouping),pts in sorted(groups.items()):
    pts.sort(key=lambda x:x['tiles']);assert [p['tiles'] for p in pts]==[64,128,256,512]
    a,b=pts[0],pts[-1]
    slope=(b['min_cycles']-a['min_cycles'])/(b['tiles']-a['tiles'])/a['rounds']
    intercept=a['min_cycles']/a['rounds']-slope*a['tiles']
    fits.append({'sweep':sweep,'grouping':grouping,'cycles_per_ss_ts_pair':slope,'composite_intercept_per_round':intercept,
                 'holdout_residual_cycles_per_round':[(p['min_cycles']/p['rounds']-(slope*p['tiles']+intercept)) for p in pts[1:-1]],
                 'input_points':pts})
prefix.with_suffix('.fit.json').write_text(json.dumps(fits,indent=2))
print(json.dumps([{k:v for k,v in r.items() if k!='input_points'} for r in fits],indent=2),flush=True)
