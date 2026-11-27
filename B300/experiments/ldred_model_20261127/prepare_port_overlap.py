"""Force a rolled outer loop at PTX-module scope, load audited cubin explicitly."""
from pathlib import Path
import subprocess
p=Path(__file__).resolve().parent;nv='/usr/local/cuda-13.0/bin/nvcc'
source=p/'port_overlap_probe.cu';raw=p/'port_overlap_probe.raw.ptx';ptx=p/'port_overlap_probe.ptx'
subprocess.run([nv,'-O3','-arch=sm_103a','-lineinfo','--ptx',str(source),'-o',str(raw)],check=True)
s=raw.read_text();assert s.count('.address_size 64')==1
s=s.replace('.address_size 64','.address_size 64\n.pragma "nounroll";')
ptx.write_text(s)
subprocess.run(['/usr/local/cuda-13.0/bin/ptxas','-O3','-arch=sm_103a',str(ptx),'-o',str(p/'port_overlap_probe.cubin')],check=True)
subprocess.run([nv,'-O3','-arch=sm_103a','-DPORT_DRIVER=1',str(source),'-lcuda','-o',str(p/'port_overlap_probe_driver')],check=True)
print('PORT_OVERLAP_BUILT',flush=True)
