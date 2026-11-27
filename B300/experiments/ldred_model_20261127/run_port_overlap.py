"""Audit preserved mixed-pipe workloads before monitored GPU execution."""
from collections import Counter,defaultdict
import hashlib,json,re,shutil,subprocess
from run_ablation import OUT,BIN,monitored_run,next_attempt
from analyze_primitives import fit
src=OUT/'port_overlap_probe_driver';cubin=OUT/'port_overlap_probe.cubin'
sass=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-sass',str(cubin)],text=True)
(OUT/'port_overlap_probe.sass').write_text(sass)
audit=[]
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
for part in sass.split('Function : ')[1:]:
 name=part.splitlines()[0].strip();m=re.search(r'ILi([012])ELi([012])EE',name);assert m,name
 a,b=map(int,m.groups());ins=[dict(pc=int(x[1],16),asm=x[2].strip()) for x in re.finditer(pat,part)]
 counts=Counter(i['asm'].split()[0] for i in ins)
 targets={0:counts['MUFU.EX2'],1:counts['FFMA2.FTZ'],2:counts['FMNMX3.FTZ']}
 expected={o:(64 if o==0 else 128) if o in (a,b) else 0 for o in (0,1,2)}
 # ptxas peels the first FMA iteration for EX2/FMA, then loops N-1 times.
 # This is not an unroll factor change; audit the actual backedge body below.
 peeled={o:targets[o]-expected[o] for o in (0,1,2)}
 assert peeled==({0:0,1:128,2:0} if (a,b)==(0,1) else {0:0,1:0,2:0}),(name,targets,counts)
 assert not any(i['asm'].startswith(('LDL','STL')) for i in ins),name
 backedges=[]
 for i in ins:
  j=re.search(r'BRA(?:\.U)? .*?0x([a-f0-9]+)',i['asm'])
  if j and int(j[1],16)<i['pc']:backedges.append((int(j[1],16),i['pc']))
 assert len(backedges)==2,(name,backedges)
 loop_counts=[]
 for lo,hi in backedges:
  c=Counter(i['asm'].split()[0] for i in ins if lo<=i['pc']<=hi)
  loop_counts.append({0:c['MUFU.EX2'],1:c['FFMA2.FTZ'],2:c['FMNMX3.FTZ']})
 assert {tuple(c.values()) for c in loop_counts}=={tuple((64 if o==0 else 128) if o==active else 0 for o in (0,1,2)) for active in (a,b)},(name,loop_counts)
 audit.append(dict(function=name,a=a,b=b,target_counts=targets,backedges=backedges,loop_target_counts=loop_counts,peeled_first_iteration_targets=peeled))
assert len(audit)==3
(OUT/'port_overlap_audit.json').write_text(json.dumps(dict(sha256=hashlib.sha256(src.read_bytes()).hexdigest(),cubin_sha256=hashlib.sha256(cubin.read_bytes()).hexdigest(),kernels=audit,
 interpretation='Runtime mask only changes participating group; equal-service workloads, outputs checked',
 limitation='Tests XU/packedFP32/ALU-max overlap with independent chains, not full native RF or instruction mix. EX2/FMA has one peeled FMA iteration; loaded dynamic counts must validate total N*128.'),indent=2))
dest=BIN/'b300_fa_port_overlap';shutil.copy2(src,dest)
prefix=OUT/f'port_overlap_try{next_attempt(OUT/"port_overlap")}'
if not monitored_run([str(dest),str(cubin)],prefix,timeout=90):raise RuntimeError('Invalid overlap attempt; inspect before restart')
groups=defaultdict(list)
for line in prefix.with_suffix('.log').read_text().splitlines():
 if line.startswith('{'):
  r=json.loads(line);groups[r['a'],r['b'],r['sweep'],r['mask']].append(r)
assert len(groups)==18,len(groups)
result=[]
for (a,b,sweep,mask),rows in sorted(groups.items()):
 rows.sort(key=lambda x:x['iterations']);assert [r['iterations'] for r in rows]==[128,512,2048]
 f=fit([r['iterations'] for r in rows],[r['min_cycles'] for r in rows]);f.update(a=a,b=b,sweep=sweep,mask=mask,input_points=rows)
 result.append(f)
prefix.with_suffix('.fit.json').write_text(json.dumps(result,indent=2));print('PORT_OVERLAP_DONE',flush=True)
