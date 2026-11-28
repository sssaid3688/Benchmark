"""Compile-only initial inspection. This script never launches a GPU kernel."""
from pathlib import Path
import hashlib,json,subprocess
p=Path(__file__).resolve().parent
nv='/usr/local/cuda-13.0/bin/'
exe=p/'ready_mixed_heldout_source';assert not exe.exists()
cmd=[nv+'nvcc','-std=c++17','-O3','-gencode=arch=compute_103a,code=sm_103a',str(p/'ready_mixed_heldout_probe.cu'),'-o',str(exe)]
r=subprocess.run(cmd,capture_output=True,text=True)
(p/'ready_mixed_heldout_build.log').write_text(r.stdout+r.stderr)
assert r.returncode==0,r.stderr
for flag,suffix in [('--dump-sass','.sass'),('--dump-elf','.elf'),('--dump-resource-usage','.resources'),('--dump-ptx','.ptx')]:
    (p/('ready_mixed_heldout_source'+suffix)).write_text(subprocess.check_output([nv+'cuobjdump',flag,str(exe)],text=True))
assert '.entry' not in (p/'ready_mixed_heldout_source.ptx').read_text()
result=dict(status='COMPILED ONLY; no GPU launches',command=cmd,
            executable_sha256=hashlib.sha256(exe.read_bytes()).hexdigest())
(p/'ready_mixed_heldout_build.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
