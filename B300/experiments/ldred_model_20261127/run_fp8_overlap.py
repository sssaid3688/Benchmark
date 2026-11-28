from pathlib import Path
import hashlib,json,shutil,sys
from collections import defaultdict
from run_ablation import OUT,BIN,monitored_run,next_attempt
mode=sys.argv[1] if len(sys.argv)>1 else 'base';assert mode in ('base','normal','c_register')
normal=mode=='normal';register=mode=='c_register'
stem='fp8_overlap_normal' if normal else 'fp8_overlap_c_register' if register else 'fp8_overlap'
binary_stem='fp8_overlap_normal' if normal or register else 'fp8_overlap'
audit=json.loads((OUT/(binary_stem+'_static_audit.json')).read_text())
src=OUT/('fp8_overlap_normal_driver' if normal else 'fp8_overlap_probe_driver');cubin=OUT/(binary_stem+'_pure.cubin')
driver_sha=audit['driver_sha256']
if register:
    causal=json.loads((OUT/'fp8_overlap_c_operand_audit.json').read_text())
    driver_sha=causal['common_driver_sha256'];assert audit['cubin_sha256']==causal['register_cubin_sha256']
assert hashlib.sha256(src.read_bytes()).hexdigest()==driver_sha
assert hashlib.sha256(cubin.read_bytes()).hexdigest()==audit['cubin_sha256']
dst=BIN/('b300_fa_'+stem);shutil.copy2(src,dst)
assert hashlib.sha256(dst.read_bytes()).hexdigest()==driver_sha
prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
assert monitored_run([str(dst),str(cubin)],prefix,timeout=120)
rows=[json.loads(s) for s in prefix.with_suffix('.log').read_text().splitlines() if s.startswith('{')]
assert len(rows)==54 and all(r['a']==3 and r['max_abs_error']<=1e-6 for r in rows)
groups=defaultdict(list)
for r in rows:groups[r['b'],r['sweep'],r['mask']].append(r)
fits=[]
for (other,sweep,mask),rs in sorted(groups.items()):
    rs.sort(key=lambda r:r['iterations']);assert [r['iterations'] for r in rs]==[128,512,2048]
    slope=(rs[2]['min_cycles']-rs[0]['min_cycles'])/(2048-128)
    intercept=rs[0]['min_cycles']-128*slope
    fits.append(dict(other=other,sweep=sweep,mask=mask,cycles_per_loop=slope,
        window_intercept=intercept,heldout_512_error=rs[1]['min_cycles']-(512*slope+intercept),points=rs))
record=dict(status='54 configurations numerical PASS; capacity interpretation pending',rows=rows,fits=fits,normal_inputs=normal,mode=mode,
    driver_sha256=driver_sha,cubin_sha256=audit['cubin_sha256'],warmups_per_config=10,
    samples_per_config=10,launches=1080,full_fa_timing_used=False,
    note='Independent probe loop includes 128 NOP issue slots and branch control. Do not call its single-warp slope pure CVT latency or service time.')
prefix.with_suffix('.results.json').write_text(json.dumps(record,indent=2)+'\n')
for r in fits:print(json.dumps({k:v for k,v in r.items() if k!='points'}),flush=True)
