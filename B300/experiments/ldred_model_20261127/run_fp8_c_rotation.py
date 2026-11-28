"""Same-value, byte-audited source-register rotation controls."""
from pathlib import Path
from collections import defaultdict
import hashlib,json,os,shutil,sys
from run_ablation import OUT,BIN,monitored_run,next_attempt
audit=json.loads((OUT/'fp8_c_rotation_static_audit.json').read_text())
host=json.loads((OUT/'fp8_c_rotation_driver_audit.json').read_text())
src=OUT/'fp8_c_rotation_driver';assert hashlib.sha256(src.read_bytes()).hexdigest()==host['driver_sha256']
dst=BIN/'b300_fa_fp8_c_rotation';shutil.copy2(src,dst)
assert hashlib.sha256(dst.read_bytes()).hexdigest()==host['driver_sha256']
order=list(map(int,sys.argv[1:])) if len(sys.argv)>1 else [-1,1,0,4,2,-1]
for rotation in order:
    variant=next(r for r in audit['variants'] if r['rotation']==rotation)
    cubin=OUT/variant['filename'];assert hashlib.sha256(cubin.read_bytes()).hexdigest()==variant['sha256']
    stem='fp8_c_rotation_'+('rz' if rotation<0 else str(rotation))
    prefix=OUT/f'{stem}_try{next_attempt(OUT/stem)}';outputs=OUT/(prefix.name+'_outputs');outputs.mkdir(exist_ok=False)
    env=dict(os.environ,FP8_ROTATION_OUTPUT_DIR=str(outputs))
    assert monitored_run([str(dst),str(cubin)],prefix,env,timeout=120),'Inspect invalid attempt before continuing'
    rows=[json.loads(s) for s in prefix.with_suffix('.log').read_text().splitlines() if s.startswith('{')]
    assert len(rows)==54
    groups=defaultdict(list);dumps=[]
    for r in rows:
        assert r['a']==3 and r['max_abs_error']<=1e-6 and len(r['samples'])==10
        assert len(r['launch_output_digests'])==20 and len(set(r['launch_output_digests']))==1
        assert min(r['samples'])==r['min_cycles'] and sorted(r['samples'])[5]==r['median_cycles']
        assert len(r['a_samples'])==(10 if r['mask']&1 else 0)
        assert len(r['b_samples'])==(10 if r['mask']&2 else 0)
        assert Path(r['output_file']).name==r['output_file']
        f=outputs/r['output_file'];b=f.read_bytes();assert len(b)==512*8*8
        dumps.append(dict(name=str(f.relative_to(OUT)),bytes=len(b),sha256=hashlib.sha256(b).hexdigest()))
        groups[r['b'],r['sweep'],r['mask']].append(r)
    fits=[]
    for (other,sweep,mask),rs in sorted(groups.items()):
        rs.sort(key=lambda r:r['iterations']);assert [r['iterations'] for r in rs]==[128,512,2048]
        slope=(rs[2]['min_cycles']-rs[0]['min_cycles'])/(2048-128);intercept=rs[0]['min_cycles']-128*slope
        fits.append(dict(other=other,sweep=sweep,mask=mask,cycles_per_loop=slope,intercept=intercept,
            crosscheck_512_residual=rs[1]['min_cycles']-(512*slope+intercept)))
    result=dict(status='54 configurations all goldens PASS; all individual samples and final output bytes saved',
        rotation=rotation,driver_sha256=host['driver_sha256'],cubin_sha256=variant['sha256'],
        rows=rows,fits=fits,output_files=dumps,warmups_per_config=10,samples_per_config=10,
        launches=1080,full_fa_timing_used=False,bank_mapping_assumed=False)
    prefix.with_suffix('.results.json').write_text(json.dumps(result,indent=2)+'\n')
    summary={}
    for op in [0,1,2]:
        vals=[r['cycles_per_loop'] for r in fits if r['other']==op and r['mask']==3]
        summary[op]=[min(vals),max(vals)]
    print(json.dumps(dict(prefix=prefix.name,rotation=rotation,combined_cycles_per_loop=summary)),flush=True)
