from pathlib import Path
import json,subprocess
p=Path(__file__).resolve().parent
root=p.parents[2]
cmd=['/usr/local/cuda-13.0/bin/nvcc','-O3','-gencode','arch=compute_103a,code=sm_103a','-std=c++17','--expt-relaxed-constexpr','-lineinfo','-I'+str(root/'cutlass/include'),str(p/'mma_operand_probe.cu'),'-o',str(p/'mma_operand_probe')]
(p/'mma_operand_build_command.json').write_text(json.dumps(cmd,indent=2))
with (p/'mma_operand_build.log').open('w') as f:subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT,check=True)
subprocess.run(['python3',str(p/'prepare_mma_operand_start.py')],check=True)
