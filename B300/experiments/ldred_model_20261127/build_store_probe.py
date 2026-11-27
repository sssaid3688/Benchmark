from pathlib import Path
from collections import Counter
import hashlib,json,re,subprocess
from sass_schedule import read
p=Path(__file__).resolve().parent
nvcc='/usr/local/cuda-13.0/bin/nvcc';ptxas='/usr/local/cuda-13.0/bin/ptxas'
cmd=[nvcc,'-std=c++17','-O3','--use_fast_math','-gencode','arch=compute_103a,code=sm_103a',
     '-I/workspace/oyhj/Bench/Benchmark_b300_ldred_model/cutlass/include']
src=p/'tmem_store_probe.cu'
subprocess.run(cmd+['--ptx',str(src),'-o',str(p/'tmem_store_probe.raw.ptx')],check=True)
s=(p/'tmem_store_probe.raw.ptx').read_text();assert s.count('.address_size 64')==1
(p/'tmem_store_probe.ptx').write_text(s.replace('.address_size 64','.address_size 64\n.pragma "nounroll";'))
subprocess.run([ptxas,'-arch=sm_103a','-O3',str(p/'tmem_store_probe.ptx'),'-o',str(p/'tmem_store_probe.cubin')],check=True)
subprocess.run(cmd+[str(src),'-lcuda','-o',str(p/'tmem_store_probe')],check=True)
sass=subprocess.check_output(['/usr/local/cuda-13.0/bin/cuobjdump','--dump-sass',str(p/'tmem_store_probe.cubin')],text=True)
(p/'tmem_store_probe.sass').write_text(sass);audit=[]
for block in sass.split('Function : ')[1:]:
    name=block.splitlines()[0].strip();temp=p/'store_audit_tmp.sass';temp.write_text(block);ins=read(temp);temp.unlink()
    clocks=[i['pc'] for i in ins if 'SR_CLOCKLO' in i['asm']];assert len(clocks)==2
    body=[i for i in ins if clocks[0]<i['pc']<clocks[1]]
    stores=[i for i in body if i['asm'].startswith('STTM')];assert len(stores)==1
    assert stores[0]['rdbar']<6
    waiting=[i for i in body if i['wait']&(1<<stores[0]['rdbar'])];assert waiting
    edges=[]
    for i in body:
        m=re.search(r'BRA(?:\.U)?\s+.*?0x([0-9a-f]+)$',i['asm'])
        if m and int(m[1],16)<i['pc']:edges.append((int(m[1],16),i['pc']))
    assert len(edges)==1
    audit.append({'name':name,'clocks':clocks,'store':stores,'waiters':waiting,'backedge':edges[0],
      'body':body})
assert len(audit)==3
(p/'tmem_store_probe_audit.json').write_text(json.dumps({'cubin_sha256':hashlib.sha256((p/'tmem_store_probe.cubin').read_bytes()).hexdigest(),'kernels':audit},indent=2))
print('STORE_BUILD_AUDITED')
