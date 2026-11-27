#!/usr/bin/env python3
"""Build with module-scope nounroll, then load audited cubin through CUDA Driver.

PTX statement-scope nounroll alone did not prevent ptxas 13.0 from unrolling
only LD.RED loops fourfold. The module pragma preserves a single iteration
in all five modes without disabling normal instruction optimization.
"""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import subprocess

P=Path(__file__).resolve().parent
CUDA=Path('/usr/local/cuda/bin')
INC='/workspace/oyhj/Bench/Benchmark_b300_accuracy/cutlass/include'
common=[str(CUDA/'nvcc'),'-std=c++17','-O3','--use_fast_math','-arch=sm_103a','-I'+INC]
src=str(P/'tmem_microbench.cu')
subprocess.run(common+['--ptx',src,'-o',str(P/'tmem_microbench.raw.ptx')],check=True)
ptx=(P/'tmem_microbench.raw.ptx').read_text()
assert ptx.count('.address_size 64')==1
ptx=ptx.replace('.address_size 64','.address_size 64\n.pragma "nounroll";')
(P/'tmem_microbench.ptx').write_text(ptx)
subprocess.run([str(CUDA/'ptxas'),'-arch=sm_103a','-O3',str(P/'tmem_microbench.ptx'),'-o',str(P/'tmem_microbench.cubin')],check=True)
subprocess.run(common+['-DTMEM_DRIVER_MODULE',src,'-lcuda','-o',str(P/'tmem_microbench')],check=True)
sass=subprocess.check_output([str(CUDA/'cuobjdump'),'--dump-sass',str(P/'tmem_microbench.cubin')],text=True)
(P/'tmem_microbench.sass').write_text(sass)
result=[]
for block in sass.split('Function : ')[1:]:
    name=block.splitlines()[0].strip()
    mode=int(re.search(r'tmem_chainILi(\d)',name)[1])
    ins=[(int(pc,16),asm.strip()) for pc,asm in re.findall(r'/\*([0-9a-f]+)\*/\s+([^;]+);',block)]
    clocks=[pc for pc,asm in ins if 'SR_CLOCKLO' in asm]
    loads=[(pc,asm) for pc,asm in ins if 'LDTM' in asm]
    assert len(clocks)==2 and len(loads)==(2 if mode in [0,1] else 1),(mode,clocks,loads)
    assert all(clocks[0]<pc<clocks[1] for pc,asm in loads)
    assert all(('STAT' in asm)==(mode in [0,3]) for pc,asm in loads)
    body=[(pc,asm) for pc,asm in ins if clocks[0]<pc<clocks[1]]
    backedges=[]
    for pc,asm in body:
        m=re.search(r'BRA(?:\.U)?\s+.*?0x([0-9a-f]+)$',asm)
        if m and int(m[1],16)<pc:backedges.append((pc,int(m[1],16)))
    assert len(backedges)==1,(mode,backedges)
    end,start=backedges[0]
    assert all(start<=pc<=end for pc,asm in loads)
    counts=Counter(re.sub(r'^@!?[A-Z0-9]+\s+','',asm).split()[0] for pc,asm in body if start<=pc<=end)
    result.append({'mode':mode,'kernel':name,'load_instructions':[asm for pc,asm in loads],
                   'loop_range':[hex(start),hex(end)],'loop_counts':dict(counts),
                   'two_clocks':True,'single_rolled_loop':True})
assert len(result)==5
audit={'cubin_sha256':hashlib.sha256((P/'tmem_microbench.cubin').read_bytes()).hexdigest(),
       'host_sha256':hashlib.sha256((P/'tmem_microbench').read_bytes()).hexdigest(),'kernels':result}
(P/'tmem_sass_audit.json').write_text(json.dumps(audit,indent=2))
print(json.dumps(audit,indent=2))
