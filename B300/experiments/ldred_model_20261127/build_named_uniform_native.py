"""Make the tested branch explicitly warp-uniform in PTX; gate is a kernel argument."""
from pathlib import Path
import hashlib,json,re,subprocess
p=Path(__file__).resolve().parent;cuda=Path('/usr/local/cuda-13.0/bin')
common=[str(cuda/'nvcc'),'-O3','-std=c++17','-gencode','arch=compute_103a,code=sm_103a']
commands=[]
def run(cmd):
    commands.append(cmd)
    with (p/'named_uniform_native_build.log').open('a') as f:subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT,check=True)
(p/'named_uniform_native_build.log').write_text('')
run(common+['--ptx',str(p/'named_uniform_probe.cu'),'-o',str(p/'named_uniform.raw.ptx')])
s=(p/'named_uniform.raw.ptx').read_text()
pattern=r'(bar.sync 3,[^;]+;\s*// end inline asm\s*@%p\d+ )bra(\s+\$L__BB\d+_\d+;)'
new,n=re.subn(pattern,r'\1bra.uni\2',s);assert n==1
(p/'named_uniform.uni.ptx').write_text(new)
run([str(cuda/'ptxas'),'-O3','-arch=sm_103a',str(p/'named_uniform.uni.ptx'),'-o',str(p/'named_uniform.uni.cubin')])
run(common+['-DNAMED_UNIFORM_DRIVER',str(p/'named_uniform_probe.cu'),'-lcuda','-o',str(p/'named_uniform_driver')])
with (p/'named_uniform.uni.sass').open('w') as f:subprocess.run([str(cuda/'cuobjdump'),'--dump-sass',str(p/'named_uniform.uni.cubin')],stdout=f,check=True)
(p/'named_uniform_native_build_commands.json').write_text(json.dumps(commands,indent=2))
(p/'named_uniform_ptx_audit.json').write_text(json.dumps(dict(raw_sha256=hashlib.sha256(s.encode()).hexdigest(),
    uniform_sha256=hashlib.sha256(new.encode()).hexdigest(),changed_branches=1,
    semantic_basis='The branch depends only on the gate kernel argument, identical across all lanes',
    gpu_run=False),indent=2))
print('NAMED_UNIFORM_PTX_COMPILED_NOT_RUN',flush=True)
