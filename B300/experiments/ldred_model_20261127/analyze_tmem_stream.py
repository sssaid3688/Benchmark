"""Describe validated loop throughput without calling it pure TMEM bandwidth."""
from pathlib import Path
import hashlib,json,re
p=Path(__file__).resolve().parent
rows=json.loads((p/'tmem_stream_try0.results.json').read_text())
audit=json.loads((p/'tmem_stream_loaded_audit.json').read_text())
inputs=json.loads((p/'tmem_stream_try0.inputs.json').read_text())
assert inputs['tmem_stream_probe.cubin']==audit['cubin_sha256']
assert hashlib.sha256((p/'tmem_stream_probe.cubin').read_bytes()).hexdigest()==audit['cubin_sha256']
assert all(c['pass_check'] for c in audit['checks'])
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
loops={}
for part in (p/'tmem_stream_probe.sass').read_text().split('Function : ')[1:]:
    mode=int(re.search(r'ILi(\d)EE',part.splitlines()[0])[1])
    ins=[dict(pc=int(m[1],16),asm=m[2].strip(),hi=int(m[4],16)) for m in re.finditer(pat,part)]
    load=next(i for i,x in enumerate(ins) if x['asm'].startswith('LDTM'))
    end=next(i for i in range(load,len(ins)) if ' BRA ' in ' '+ins[i]['asm']+' ')
    target=int(re.findall(r'0x([0-9a-f]+)',ins[end]['asm'])[-1],16)
    loop=[x for x in ins if target<=x['pc']<=ins[end]['pc']]
    assert len([x for x in loop if x['asm'].startswith('FADD')])==2
    assert len([x for x in loop if x['asm'].startswith('LDTM')])==(1 if mode==2 else 2)
    assert not any('SHFL' in x['asm'] or 'STG' in x['asm'] for x in loop)
    loops[mode]=dict(instructions=len(loop),encoded_stall_sum=sum(max(1,(x['hi']>>41)&15) for x in loop),
                     loop_start=hex(target),loop_end=hex(ins[end]['pc']))
fits=[]
for mode in range(3):
    for stride in (64,128):
        for warps in (1,2,4,8):
            q={r['iterations']:r for r in rows if (r['mode'],r['stride'],r['warps'])==(mode,stride,warps)}
            slope=(q[1024]['global_min']-q[64]['global_min'])/960
            pred=q[64]['global_min']+192*slope
            error=q[256]['global_min']-pred
            fits.append(dict(mode=mode,stride=stride,warps=warps,endpoint_slope=slope,
                holdout256_prediction=pred,holdout256_observed=q[256]['global_min'],
                holdout_error_cycles=error,exact_holdout_pass=abs(error)<1e-9,
                delivered_bytes_per_sm_cycle=warps*32*64*4/slope))
native=[r for r in fits if r['mode']==0 and r['stride']==64]
assert [r['endpoint_slope'] for r in native]==[76,76,76,80]
assert all(r['exact_holdout_pass'] for r in native)
result=dict(status='native-layout composite stream holdout validated; not a pure hardware service parameter',
    source_of_cycles='Independent rolled loop, unprofiled clock64; full FA timings never used',
    configs=72,launches=1440,warmup_launches_per_config=10,measured_launches_per_config=10,
    complete_values_and_checksums_validated_all_launches=True,loops=loops,fits=fits,
    native_eight_warp_score_payload_bytes=65536,native_eight_warp_composite_cycles=80,
    achieved_payload_bytes_per_sm_cycle=819.2,
    interpretation='Demonstrates at least this delivery rate for isolated score reads. It does not establish a universal TMEM peak or a lower bound of80 cycles for native FA.',
    limitations=['WARPSYNC, R2UR, two FADD checksum operations and loop control remain in the slope',
        'The ordinary-load controls read their last elements, not software max; this is not a replacement for the completed FA ablation',
        'Stride128 eight-warp fits have nonzero holdout errors and are not exact universal relations',
        'No simultaneous Tensor Core, stats or output-TMEM traffic; native contention not excluded',
        'No new resource latency inserted into the FA recurrence model'])
(p/'tmem_stream_model.json').write_text(json.dumps(result,indent=2),newline='\n')
print(json.dumps({k:v for k,v in result.items() if k!='fits'},indent=2))
