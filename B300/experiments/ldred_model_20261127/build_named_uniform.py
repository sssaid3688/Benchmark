from pathlib import Path
import json,subprocess
p=Path(__file__).resolve().parent;cuda=Path('/usr/local/cuda-13.0/bin')
cmd=[str(cuda/'nvcc'),'-std=c++17','-O3','-gencode','arch=compute_103a,code=sm_103a',str(p/'named_uniform_probe.cu'),'-o',str(p/'named_uniform_probe')]
(p/'named_uniform_build_commands.json').write_text(json.dumps(cmd,indent=2))
with (p/'named_uniform_build.log').open('w') as f:subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT,check=True)
with (p/'named_uniform_probe.sass').open('w') as f:subprocess.run([str(cuda/'cuobjdump'),'--dump-sass',str(p/'named_uniform_probe')],stdout=f,check=True)
print('BUILT_NOT_YET_RUN',flush=True)
