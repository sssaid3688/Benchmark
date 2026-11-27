"""Build only architecture-specific native code; retain exact command/log."""
from pathlib import Path
import json,subprocess
p=Path(__file__).resolve().parent;root=p.parents[2]
cmd=['/usr/local/cuda-13.0/bin/nvcc','-O3','-gencode','arch=compute_103a,code=sm_103a',
     '-std=c++17','--expt-relaxed-constexpr','-lineinfo',f'-I{root}/cutlass/include',
     f'-I{root}/cutlass/tools/util/include',str(p/'copy_mma_probe.cu'),'-o',str(p/'copy_mma_probe')]
(p/'copy_mma_build_command.json').write_text(json.dumps(cmd,indent=2))
with (p/'copy_mma_build.log').open('w') as f:
    result=subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT)
if result.returncode:
    print((p/'copy_mma_build.log').read_text()[-5000:]);raise SystemExit(result.returncode)
print('COPY_MMA_BUILT',flush=True)

with (p/'copy_mma_probe.sass').open('w') as f:
    subprocess.run(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-sass',str(p/'copy_mma_probe')],stdout=f,check=True)
