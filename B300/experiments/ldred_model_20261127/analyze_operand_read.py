"""Check loaded native code/counts before accepting isolated read-release bounds."""
from pathlib import Path
import csv,json,re,hashlib
r=Path(__file__).resolve().parent
out={}
for family,count,target in [('mma',8,'UTCQMMA.'),('cp',1,'UTCCP.')]:
 prefix=family+'_operand'
 patch=json.loads((r/(prefix+'_wait_patch_audit.json')).read_text())
 start=json.loads((r/(prefix+'_start_audit.json')).read_text())
 source=r/('ncu_'+prefix+'_try0.source.csv')
 loaded={};key=None;header=None
 for row in csv.reader(source.open()):
  if row and row[0]=='Kernel Name':
   m=re.search(family+r'_operand_probe<\(int\)128, \(bool\)([01]), \(int\)([1248])>',row[1]);assert m
   key=(int(m[1]),int(m[2]));loaded.setdefault(key,{})
  elif row and row[0]=='Address':header=row
  elif row and row[0].startswith('0x') and header:loaded[key][int(row[0],16)]=dict(zip(header,row))
 assert len(loaded)==count
 def norm(s):return ' '.join(re.sub(r'\b(tmem|gdesc|idesc),\s*\[',r'\1[',s).replace('.reuse','').strip().rstrip(';').split())
 checks=[]
 for part in (r/(prefix+'_wait.sass')).read_text().split('Function : ')[1:]:
  name=part.splitlines()[0].strip();m=re.search(r'ELb([01])ELi([1248])EE',name);key=(int(m[1]),int(m[2]))
  ins=[dict(pc=int(m[1],16),asm=m[2].strip(),hi=int(m[4],16)) for m in re.finditer(r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/',part)]
  c=next(x for x in start['changed_functions'] if x['function']==name)
  w=next(x for x in patch['changes'] if x['function']==name)
  base=min(loaded[key]);actual={a-base:d for a,d in loaded[key].items()}
  for i in ins:
   if int(c['old_clock_pc'],16)<=i['pc']<=int(w['clock_pc'],16):
    assert norm(i['asm'])==norm(actual[i['pc']]['Source']),(name,i,actual.get(i['pc']))
  ops=[i for i in ins if i['asm'].startswith(target)]
  assert len(ops)==(key[1] if family=='mma' else 1)
  assert all(int(actual[i['pc']]['Instructions Executed'])==128 for i in ops)
  end=next(i for i in ins if i['pc']==int(w['clock_pc'],16))
  assert ((end['hi']>>52)&63)==w['wait_mask_after']
  checks.append(dict(ts=key[0],commands=key[1],loaded_region_matches=True,each_target_executions=128,first_clock_to_target_encoded=w['first_clock_to_mma_encoded']))
 early=json.loads((r/(prefix+'_early_try0.summary.json')).read_text())
 waited=json.loads((r/(prefix+'_wait_try0.summary.json')).read_text())
 vals=[]
 for x in waited:
  y=next(y for y in early if (y['ts'],y['commands'])==(x['ts'],x['commands']))
  assert x['samples']==y['samples']==472
  vals.append(dict(ts=x['ts'],commands=x['commands'],early_span=y['min'],wait_span=x['min'],wait_median=x['median'],wait_p90=x['p90']))
 one=[v for v in vals if v['commands']==1]
 expected=16 if family=='mma' else 13
 assert all(v['early_span']==3 and v['wait_span']==v['wait_median']==v['wait_p90']==expected for v in one)
 assert all(c['first_clock_to_target_encoded']==1 for c in checks)
 out[family]=dict(status='isolated single-command read-scoreboard completion verified',
   conditional_single_command_read_release_cycles=expected-1,
   source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),patched_binary_sha256=patch['wait_sha256'],loaded_kernels=checks,values=vals,
   limits=['Same-SM timestamp offset cancellation and start-to-command encoded1 are assumed',
     'Only the single-command value is transferred as an optimistic latency',
     'Burst commands exhibit queueing; fixed15/12 is not a complete burst model',
     'For MMA: n2/n4 TS suggests a7-cycle frontend interval, but n8 has extra4 cycles; do not promote a universal7-cycle model',
     'The full TC completion and return wait lies after the measured second timestamp',
     'No profiling time and no FA elapsed cycles were used'])
(r/'operand_read_model.json').write_text(json.dumps(out,indent=2))
print(json.dumps({k:dict(cycles=v['conditional_single_command_read_release_cycles'],loaded_kernels=len(v['loaded_kernels']),values=v['values']) for k,v in out.items()},indent=2))
