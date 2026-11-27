"""Compile rolled PTX/cubin for direct completion-boundary inspection."""
from pathlib import Path
import json,subprocess
p=Path(__file__).resolve().parent;root=p.parents[2];cuda=Path('/usr/local/cuda-13.0/bin')
common=[str(cuda/'nvcc'),'-std=c++17','-O3','--expt-relaxed-constexpr','-gencode','arch=compute_103a,code=sm_103a','-I'+str(root/'cutlass/include')]
src=str(p/'tmem_boundary_probe.cu');commands=[]
def run(cmd):
    commands.append(cmd)
    with (p/'tmem_boundary_build.log').open('a') as f:
        result=subprocess.run(cmd,stdout=f,stderr=subprocess.STDOUT)
    if result.returncode:
        print((p/'tmem_boundary_build.log').read_text()[-4000:]);raise SystemExit(result.returncode)
(p/'tmem_boundary_build.log').write_text('')
run(common+['--ptx',src,'-o',str(p/'tmem_boundary_probe.raw.ptx')])
s=(p/'tmem_boundary_probe.raw.ptx').read_text();assert s.count('.address_size 64')==1
s=s.replace('.address_size 64','.address_size 64\n.pragma "nounroll";')
(p/'tmem_boundary_probe.ptx').write_text(s)
run([str(cuda/'ptxas'),'-O3','-arch=sm_103a',str(p/'tmem_boundary_probe.ptx'),'-o',str(p/'tmem_boundary_probe.cubin')])
run(common+['-DBOUNDARY_DRIVER',src,'-lcuda','-o',str(p/'tmem_boundary_driver')])
(p/'tmem_boundary_build_commands.json').write_text(json.dumps(commands,indent=2))
with (p/'tmem_boundary_probe.sass').open('w') as f:subprocess.run([str(cuda/'cuobjdump'),'--dump-sass',str(p/'tmem_boundary_probe.cubin')],stdout=f,check=True)
print('TMEM_BOUNDARY_BUILT_NOT_YET_RUN',flush=True)
