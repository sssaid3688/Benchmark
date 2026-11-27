#!/usr/bin/env python3
"""Assert the intended independent calibration instructions survived ptxas."""
from collections import Counter
import json
from pathlib import Path
import re
import subprocess

here=Path(__file__).resolve().parent
opcodes=['MUFU.EX2','FMNMX3.FTZ','FFMA.FTZ','FFMA2.FTZ','FADD2.FTZ','F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C']
result=[]
for sec in (here/'primitive_microbench.sass').read_text().split('Function :')[1:]:
    name=sec.splitlines()[0].strip()
    op,ilp=map(int,re.search(r'IL2Op(\d+)ELi(\d+)EE',name).groups())
    ins=re.findall(r'/\*[0-9a-f]+\*/\s+([^;]+);',sec)
    counts=Counter(re.sub(r'^@!?\w+\s+','',i).split()[0] for i in ins)
    count=counts[opcodes[op]]
    assert count==64*ilp,(name,count,64*ilp)
    clocks=[j for j,i in enumerate(ins) if 'SR_CLOCKLO' in i]
    assert len(clocks)==2,(name,clocks)
    positions=[j for j,i in enumerate(ins) if i.split()[0]==opcodes[op]]
    assert clocks[0]<min(positions)<=max(positions)<clocks[1],name
    if op==0:
        assert sum('MUFU.EX2' in i and ', -R' in i for i in ins)==count
    result.append({'kernel':name,'intended_instructions':count,'counts':dict(counts)})
(here/'primitive_sass_audit.json').write_text(json.dumps(result,indent=2))
print('PASS: all 12 calibration kernels retain exactly 64 * ILP target instructions between clocks; EX2 sign is folded.')
