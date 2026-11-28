"""Reproduce CUDA13 sm103a probe builds; inspect/patch before GPU execution."""
from pathlib import Path
import json,subprocess,sys
p=Path(__file__).resolve().parent;nv='/usr/local/cuda-13.0/bin/nvcc'
kind=sys.argv[1] if len(sys.argv)>1 else 'counter';assert kind in ('counter','overlap','normal')
stem={'counter':'fp8_conversion_counter','overlap':'fp8_overlap_probe','normal':'fp8_overlap_normal'}[kind]
source=p/(stem+'.cu')
if kind=='counter':
    cmds=[[nv,'-O3','-gencode','arch=compute_103a,code=sm_103a','-lineinfo',str(source),'-o',str(p/stem)]]
else:
    cmds=[[nv,'-O3','-arch=sm_103a','-lineinfo','--ptx',str(source),'-o',str(p/(stem+'.raw.ptx'))],
          ['/usr/local/cuda-13.0/bin/ptxas','-O3','-arch=sm_103a',str(p/(stem+'.ptx')),'-o',str(p/(stem+'.cubin'))],
          [nv,'-O3','-gencode','arch=compute_103a,code=sm_103a','-DPORT_DRIVER=1',str(source),'-lcuda','-o',str(p/(stem+'_driver'))]]
prefix={'counter':stem,'overlap':'fp8_overlap','normal':stem}[kind]
(p/(prefix+'_rebuild_commands.json')).write_text(json.dumps(cmds,indent=2)+'\n')
log=[]
for j,cmd in enumerate(cmds):
    r=subprocess.run(cmd,capture_output=True,text=True);log.append(r.stdout+r.stderr)
    (p/(prefix+'_rebuild.log')).write_text('\n'.join(log));r.check_returncode()
    if kind!='counter' and j==0:
        s=(p/(stem+'.raw.ptx')).read_text();assert s.count('.address_size 64')==1
        (p/(stem+'.ptx')).write_text(s.replace('.address_size 64','.address_size 64\n.pragma "nounroll";'))
target=p/stem if kind=='counter' else p/(stem+'.cubin')
sass=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-sass',str(target)],text=True)
(p/(stem+'.sass')).write_text(sass)
print('BUILT',kind,'; explicit static audit required before launch')
