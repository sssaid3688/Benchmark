"""Check loaded dynamic target counts, including the peeled FMA iteration."""
import csv,hashlib,json,re,subprocess
from collections import Counter
from run_ablation import OUT,BIN,monitored_run,next_attempt
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
prefix=OUT/f'ncu_port_overlap_try{next_attempt(OUT/"ncu_port_overlap")}'
# Five launches per iteration count x three counts x two masks precede mask=3.
cmd=[NCU,'--clock-control','none','--cache-control','none','--target-processes','all',
 '--kernel-name-base','mangled','--kernel-id','::regex:^_Z12port_overlap:31',
 '--launch-count','3','--section','SourceCounters','--export',str(prefix),
 str(BIN/'b300_fa_port_overlap'),str(OUT/'port_overlap_probe.cubin')]
if not monitored_run(cmd,prefix,timeout=180):raise RuntimeError('Dynamic audit failed; inspect before restart')
source=prefix.with_suffix('.source.csv')
with source.open('w') as f:subprocess.run([NCU,'--import',str(prefix.with_suffix('.ncu-rep')),'--page','source','--print-source','sass','--csv'],stdout=f,check=True)
loaded={};current=None;header=None
for row in csv.reader(source.open()):
 if row and row[0]=='Kernel Name':
  m=re.search(r'port_overlap<\(int\)([012]), \(int\)([012])>',row[1]);assert m,row[1]
  current=tuple(map(int,m.groups()));loaded.setdefault(current,{})
 elif row and row[0]=='Address':header=row
 elif current is not None and row and row[0].startswith('0x') and 'Instructions Executed' in header:
  address=int(row[0],16);asm=row[1].strip();count=int(row[header.index('Instructions Executed')].replace(',',''))
  if address in loaded[current]:assert loaded[current][address]==(asm,count)
  loaded[current][address]=(asm,count)
assert len(loaded)==3
results=[]
for (a,b),instructions in sorted(loaded.items()):
 c=Counter()
 for asm,count in instructions.values():c[asm.split()[0]]+=count
 got={0:c['MUFU.EX2'],1:c['FFMA2.FTZ'],2:c['FMNMX3.FTZ']}
 expected={o:4*128*(64 if o==0 else 128) if o in (a,b) else 0 for o in (0,1,2)}
 assert got==expected,((a,b),got,expected)
 results.append(dict(a=a,b=b,active_warps_per_group=4,iterations=128,dynamic_target_warp_instructions=got,expected=expected,pass_check=True))
audit=dict(status='all three loaded kernels retain exact requested target counts',results=results,
 source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),cubin_sha256=hashlib.sha256((OUT/'port_overlap_probe.cubin').read_bytes()).hexdigest(),
 performance_from_this_profile_used=False)
(OUT/'port_overlap_loaded_audit.json').write_text(json.dumps(audit,indent=2));print('PORT_OVERLAP_DYNAMIC_COUNTS_PASS',flush=True)
