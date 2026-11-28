"""Balanced FMA-duty/source controls, full goldens and individual samples."""
from collections import defaultdict
import hashlib,json,os,shutil
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'fp8_fma_duty_static_audit.json').read_text())
src=OUT/'fp8_fma_duty_driver';assert hashlib.sha256(src.read_bytes()).hexdigest()==audit['driver_sha256']
dst=BIN/'b300_fa_fp8_fma_duty';shutil.copy2(src,dst)
assert hashlib.sha256(dst.read_bytes()).hexdigest()==audit['driver_sha256']
order=[(r,k) for i,k in enumerate([128,32,96,0,64]) for r in ([-1,1,0] if i%2==0 else [0,1,-1])]+[(-1,128)]
for rotation,kept in order:
    v=next(v for v in audit['variants'] if v['rotation']==rotation and v['fma_per_loop']==kept)
    cubin=OUT/v['filename'];assert hashlib.sha256(cubin.read_bytes()).hexdigest()==v['sha256']
    stem=cubin.stem;prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}'
    outputs=OUT/(prefix.name+'_outputs');outputs.mkdir(exist_ok=False)
    env=dict(os.environ,FP8_ROTATION_OUTPUT_DIR=str(outputs),FP8_FMA_KEPT=str(kept))
    assert monitored_run([str(dst),str(cubin)],prefix,env,timeout=120)
    rows=[json.loads(s) for s in prefix.with_suffix('.log').read_text().splitlines() if s.startswith('{')]
    assert len(rows)==18
    groups=defaultdict(list);dumps=[]
    for r in rows:
        assert r['a']==3 and r['b']==1 and r['max_abs_error']<=1e-6
        assert len(r['samples'])==10 and len(r['launch_output_digests'])==20 and len(set(r['launch_output_digests']))==1
        assert min(r['samples'])==r['min_cycles'] and sorted(r['samples'])[5]==r['median_cycles']
        f=outputs/r['output_file'];blob=f.read_bytes();assert len(blob)==32768
        dumps.append(dict(name=str(f.relative_to(OUT)),bytes=len(blob),sha256=hashlib.sha256(blob).hexdigest()))
        groups[r['sweep'],r['mask']].append(r)
    fits=[]
    for (sweep,mask),rs in sorted(groups.items()):
        rs.sort(key=lambda r:r['iterations']);assert [r['iterations'] for r in rs]==[128,512,2048]
        slope=(rs[2]['min_cycles']-rs[0]['min_cycles'])/1920;intercept=rs[0]['min_cycles']-128*slope
        fits.append(dict(sweep=sweep,mask=mask,cycles_per_loop=slope,intercept=intercept,
            crosscheck_512_residual=rs[1]['min_cycles']-512*slope-intercept))
    result=dict(status='18 configurations all goldens PASS',rotation=rotation,fma_per_loop=kept,
        driver_sha256=audit['driver_sha256'],cubin_sha256=v['sha256'],rows=rows,fits=fits,output_files=dumps,
        launches=360,warmups_per_config=10,samples_per_config=10,full_fa_timing_used=False)
    prefix.with_suffix('.results.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(prefix=prefix.name,rotation=rotation,fma_per_loop=kept,
        mixed=[f['cycles_per_loop'] for f in fits if f['mask']==3])),flush=True)
