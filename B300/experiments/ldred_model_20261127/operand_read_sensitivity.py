"""Uncalibrated sensitivity audit, not an accepted theoretical parameter set."""
from pathlib import Path
import json,re
from sass_schedule import read
r=Path(__file__).resolve().parent
ins=[i for i in read(r/'ldred32.sass') if 0x2820<=i['pc']<0x3530 and not 0x2fd0<=i['pc']<0x3000]
def run(mma_read,cp_read):
 t=0;bars={};gaps=[]
 for i in ins:
  issue=max([t]+[bars.get(b,(0,None))[0] for b in range(6) if i['wait']&(1<<b)])
  if issue>t:
   origin=max((bars.get(b,(0,None)) for b in range(6) if i['wait']&(1<<b)),key=lambda v:v[0])[1]
   gaps.append(dict(wait_pc=hex(i['pc']),origin=origin,extra=issue-t))
  t=issue
  if i['wrbar']<6:bars[i['wrbar']]=(t+(61 if 'SYNCS.PHASECHK' in i['asm'] else 0),dict(pc=hex(i['pc']),kind='write',asm=i['asm']))
  if i['rdbar']<6:
   latency=mma_read if 'UTCQMMA' in i['asm'] else cp_read if 'UTCCP' in i['asm'] else 0
   bars[i['rdbar']]=(t+latency,dict(pc=hex(i['pc']),kind='read',asm=i['asm']))
  t+=max(1,i['stall'])
 return dict(mma_read_hypothesis=mma_read,cp_read_hypothesis=cp_read,controller_cycles=t,gaps=gaps)
assert run(0,0)['controller_cycles']==704
rows=[run(m,c) for m in [0,4,8,16,32,64] for c in [0,8,16,32]]
result=dict(status='UNVALIDATED sensitivity; read latencies are hypotheses, not measurements',rows=rows,
 limitations=['No FA timing is used to select a parameter','MMA operand-read release may depend on backend queue state; a fixed issue-relative latency may be inadequate','UTCCP throughput does not identify its operand-read completion latency','Original model sets these read scoreboards to zero; this audit identifies which missing mechanism to calibrate next'])
(r/'operand_read_sensitivity.json').write_text(json.dumps(result,indent=2),newline='\n')
for x in rows:
 if x['cp_read_hypothesis'] in [0,32]:print(x['mma_read_hypothesis'],x['cp_read_hypothesis'],x['controller_cycles'])
