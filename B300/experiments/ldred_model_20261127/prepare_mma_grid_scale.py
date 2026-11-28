"""Same binary, different resident cluster counts; no full-FA timing inputs."""
from pathlib import Path
import hashlib,json,re,subprocess
p=Path(__file__).resolve().parent
sha=lambda b:hashlib.sha256(b).hexdigest()
name='mma_grid_scale'
f=p/(name+'.cu')
assert f.exists() and not (p/name).exists()
base=json.loads((p/'copy_mma_stream_ordered_build_command.json').read_text())
cmd=[str(f) if x==str(p/'copy_mma_stream_ordered.cu') else str(p/name) if x==str(p/'copy_mma_stream_ordered') else x for x in base]
plan=dict(status='FROZEN BEFORE GPU DATA',vary=['resident cluster count','MMA stream length for slope and held-out prediction'],
          clusters=[1,8,37,74],tiles=[64,128,256,512],rounds=32,warmups=10,samples=10,sweeps=2,
          cooperative_grid_sync_outside_timestamps=True,full_output_check_every_launch=True,
          hypotheses=['Existing 512 cycles/QK-PV-pair service slope transfers from one cluster to full-device residency.',
                      'Fixed per-window overhead may change with grid size; do not add it per KV.',
                      'Use lengths64/256 to estimate an independent probe slope; lengths128/512 are held out.',
                      'If any grid has larger slopes, report it before interpreting hardware throttling or bandwidth.',
                      'Clock-domain policy and all-GPU collective overhead are not identified solely from this probe.',
                      'No FA elapsed-time or elapsed-cycle observation is an input.'],
          evaluation=dict(preregistered_slope_relative_tolerance=.01,
                          holdout_absolute_cycles_tolerance=256,
                          reason='1% service-slope and 256-cycle window tolerances fixed prospectively; report all residuals even if rejected'),
          references=['https://docs.nvidia.com/cuda/cuda-runtime-api/cuda_runtime_api/unioncudaLaunchAttributeValue.html',
                      'https://docs.nvidia.com/cuda/cuda-runtime-api/cuda_runtime_api/group__CUDART__OCCUPANCY.html'],
          source_sha256=sha(f.read_bytes()),build_command=cmd)
(p/(name+'_plan.json')).write_text(json.dumps(plan,indent=2)+'\n')
r=subprocess.run(cmd,capture_output=True,text=True)
(p/(name+'_build.log')).write_text(r.stdout+r.stderr)
assert r.returncode==0,r.stderr
dump='/usr/local/cuda-13.0/bin/cuobjdump'
b=p/name
sass=subprocess.check_output([dump,'--dump-sass',str(b)],text=True)
(p/(name+'.sass')).write_text(sass)
ptx=subprocess.check_output([dump,'--dump-ptx',str(b)],text=True)
assert '.entry' not in ptx and '.version' not in ptx
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
xs=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,sass)]
assert sass.count('Function :')==1
mmas=[x for x in xs if 'UTCQMMA' in x['asm']]
assert len(mmas)==8 and all('gdesc' in x['asm'] for x in mmas[:4]) and all('tmem' in x['asm'] for x in mmas[4:])
clocks=[x for x in xs if 'SR_CLOCKLO' in x['asm']]
assert len(clocks)==2 and clocks[0]['pc']<mmas[0]['pc']<mmas[-1]['pc']<clocks[1]['pc']
region=[x for x in xs if clocks[0]['pc']<=x['pc']<=clocks[1]['pc']]
assert not any(x['asm'].startswith(('LDL','STL','CALL')) for x in region)
assert not any('MEMBAR' in x['asm'] or 'CCTL' in x['asm'] for x in region)
ptcmd=cmd[:-2]+['--ptx','-o',str(p/(name+'.audit.ptx'))]
at=ptcmd.index('-gencode');ptcmd[at:at+2]=['-arch=compute_103a']
subprocess.run(ptcmd,check=True,capture_output=True,text=True)
pt=(p/(name+'.audit.ptx')).read_text()
assert pt.count('tcgen05.mma.cta_group::2.kind::mxf8f6f4.block_scale')==8
assert pt.count('tcgen05.fence::before_thread_sync;')==4 and pt.count('tcgen05.fence::after_thread_sync;')==4
assert 'globaltimer' not in pt
resource=subprocess.check_output([dump,'--dump-resource-usage',str(b)],text=True)
(p/(name+'_resources.txt')).write_text(resource)
audit=dict(status='STATIC PASS; runtime pending',executable_sha256=sha(b.read_bytes()),source_sha256=sha(f.read_bytes()),
           no_PTX_fallback=True,device_functions=1,clock_pcs=[hex(x['pc']) for x in clocks],
           mma_pcs=[hex(x['pc']) for x in mmas],timed_region_instructions=len(region),
           no_local_memory_or_calls_in_timed_region=True,grid_sync_outside_timing=True,
           full_machine_words=xs,resource_usage=resource,plan_sha256=sha((p/(name+'_plan.json')).read_bytes()))
(p/(name+'_static_audit.json')).write_text(json.dumps(audit,indent=2)+'\n')
print('MMA_GRID_SCALE_STATIC_PASS',len(xs),'INSTRUCTIONS',resource,flush=True)
