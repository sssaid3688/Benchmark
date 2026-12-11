"""CPU-only NVCC build and disassembly. No benchmark execution."""
import hashlib
import json
from pathlib import Path
import subprocess

H=Path(__file__).resolve().parent
CUTLASS=Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model/cutlass')
cmd=['/usr/local/cuda/bin/nvcc','-O3','-std=c++17','--expt-relaxed-constexpr','-lineinfo',
     '-gencode','arch=compute_103a,code=sm_103a','-I'+str(CUTLASS/'include'),str(H/'tma_supply.cu'),'-lcuda','-o',str(H/'tma_supply')]
with (H/'build.log').open('w') as f:subprocess.run(cmd,check=True,stdout=f,stderr=subprocess.STDOUT)
for flag,name in [('--dump-sass','sass.txt'),('--dump-resource-usage','resources.txt')]:
    (H/name).write_text(subprocess.check_output(['/usr/local/cuda/bin/cuobjdump',flag,str(H/'tma_supply')],text=True))
(H/'layout.txt').write_text(subprocess.check_output([str(H/'tma_supply'),'--describe'],text=True))
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
record=dict(status='CPU_BUILD_SUCCESS_GPU_UNTESTED',command=cmd,files={n:sha(H/n) for n in ('tma_supply.cu','tma_supply','build.py','sass.txt','resources.txt','layout.txt')},
            cutlass_head=subprocess.check_output(['git','-C',str(CUTLASS),'rev-parse','HEAD'],text=True).strip(),
            cuda_version=subprocess.check_output(['/usr/local/cuda/bin/nvcc','--version'],text=True))
(H/'build_manifest.json').write_text(json.dumps(record,indent=2)+'\n');print(json.dumps(record,indent=2))
