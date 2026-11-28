"""One finite run per audited control; wait for exclusive GPU, stop on conflict."""
import hashlib, json, os, shutil
from collections import defaultdict
from run_ablation import OUT, BIN, monitored_run, next_attempt
a = json.loads((OUT/'fp8_fma_source_swap_static_audit.json').read_text())
src = OUT/a['driver']; assert hashlib.sha256(src.read_bytes()).hexdigest() == a['driver_sha256']
dst = BIN/'b300_fa_fp8_fma_source_swap'; shutil.copy2(src,dst)
assert hashlib.sha256(dst.read_bytes()).hexdigest() == a['driver_sha256']
order = [('rz','original',False),('r4','original',False),('r5','original',False)]
for i,mode in enumerate(['original','off','b_off','c_off']):
    order += [(c,mode,True) for c in (['rz','r4','r5'] if i%2==0 else ['r5','r4','rz'])]
order += [('rz','original',False)]
for c,mode,swapped in order:
    v = next(v for v in a['variants'] if (v['c_source'],v['fma_reuse'],v['swapped']) == (c,mode,swapped))
    cubin = OUT/v['filename']; assert hashlib.sha256(cubin.read_bytes()).hexdigest() == v['sha256']
    stem = f'fp8_fma_source_swap_{c}_{mode}' + ('' if swapped else '_reference')
    prefix = OUT/f'{stem}_try{next_attempt(OUT/stem)}'
    outputs = OUT/(prefix.name+'_outputs'); outputs.mkdir(exist_ok=False)
    env = dict(os.environ,FP8_ROTATION_OUTPUT_DIR=str(outputs),FP8_FMA_KEPT='128')
    assert monitored_run([str(dst),str(cubin)],prefix,env,timeout=120)
    rows = [json.loads(s) for s in prefix.with_suffix('.log').read_text().splitlines() if s.startswith('{')]
    assert len(rows) == 18
    groups = defaultdict(list); dumps = []
    for r in rows:
        assert r['a']==3 and r['b']==1 and r['max_abs_error']<=1e-6
        assert len(r['samples'])==10 and len(r['launch_output_digests'])==20 and len(set(r['launch_output_digests']))==1
        assert min(r['samples'])==r['min_cycles'] and sorted(r['samples'])[5]==r['median_cycles']
        f=outputs/r['output_file'];b=f.read_bytes();assert len(b)==32768
        dumps.append(dict(name=f.relative_to(OUT).as_posix(),bytes=len(b),sha256=hashlib.sha256(b).hexdigest()))
        groups[r['sweep'],r['mask']].append(r)
    fits=[]
    for (sweep,mask),rs in sorted(groups.items()):
        rs.sort(key=lambda r:r['iterations']);assert [r['iterations'] for r in rs]==[128,512,2048]
        slope=(rs[2]['min_cycles']-rs[0]['min_cycles'])/1920;intercept=rs[0]['min_cycles']-128*slope
        fits.append(dict(sweep=sweep,mask=mask,cycles_per_loop=slope,intercept=intercept,
                         crosscheck_512_residual=rs[1]['min_cycles']-512*slope-intercept))
    result=dict(status='18 configurations golden PASS',c_source=c,fma_reuse=mode,swapped=swapped,
                driver_sha256=a['driver_sha256'],cubin_sha256=v['sha256'],rows=rows,fits=fits,output_files=dumps,
                launches=360,warmups_per_config=10,samples_per_config=10,full_FA_timing_used=False)
    prefix.with_suffix('.results.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(prefix=prefix.name,c_source=c,fma_reuse=mode,swapped=swapped,
                         mixed=[r['cycles_per_loop'] for r in fits if r['mask']==3])),flush=True)
