"""Independent output reconstruction, matched-arm samples and artifact audit."""
from pathlib import Path
from collections import defaultdict
import hashlib,json,math,struct
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
a=json.loads((p/'fp8_dispatch_duty_static_audit.json').read_text());assert sha((p/a['driver']).read_bytes())==a['driver_sha256']

def encode(value):
    vals=[]
    for c in range(127):
        e,m=c>>3,c&7;v=math.ldexp(1+m/8,e-7) if e else math.ldexp(m,-9)
        vals.append((abs(value-v),c%2,c))
    return min(vals)[2]

def golden(c,f,mask,iterations):
    data=bytearray();digest=1469598103934665603
    for t in range(512):
        group=t//128
        for j in range(8):
            value=struct.pack('<ff',j+1,j+2)
            if group==0 and mask&1 and c:
                value=struct.pack('<I',encode(j+2))+struct.pack('<f',j+2)
            if group==1 and mask&2 and f:
                value=struct.pack('<ff',j+1+iterations*(f//8),j+2+iterations*(f//8))
            data.extend(value);digest=((digest^struct.unpack('<Q',value)[0])*1099511628211)&((1<<64)-1)
    return bytes(data),digest

paths=sorted(p.glob('fp8_dispatch_duty_c*_try*.results.json'));assert len(paths)==9
cache={};records=[];artifacts=[];references={}
for path in paths:
    d=json.loads(path.read_text());c,f,mode=d['cvt_kept'],d['fma_kept'],d['mode']
    v=next(v for v in a['variants'] if (v['cvt_kept'],v['fma_kept'],v['mode'])==(c,f,mode))
    assert sha((p/v['filename']).read_bytes())==v['sha256']==d['cubin_sha256']
    assert d['driver_sha256']==a['driver_sha256'] and d['launches']==360 and len(d['rows'])==len(d['output_files'])==18
    by_name={r['output_file']:r for r in d['rows']};outputs=[]
    for o in d['output_files']:
        of=p/o['name'];b=of.read_bytes();r=by_name[of.name];key=c,f,r['mask'],r['iterations']
        if key not in cache:cache[key]=golden(*key)
        expected,digest=cache[key];assert b==expected and len(b)==32768 and sha(b)==o['sha256']
        assert r['launch_output_digests']==[digest]*20 and r['max_abs_error']<=1e-6
        assert len(r['samples'])==10 and min(r['samples'])==r['min_cycles'] and sorted(r['samples'])[5]==r['median_cycles']
        for label,bit in [('a_samples',1),('b_samples',2)]:assert len(r[label])==(10 if r['mask']&bit else 0)
        crosskey=c,f,of.name
        if crosskey in references:assert references[crosskey]==b
        else:references[crosskey]=b
        outputs.append(dict(name=o['name'],bytes=len(b),sha256=sha(b)))
    prefix=path.name.removesuffix('.results.json');telemetry=[json.loads(s) for s in (p/(prefix+'.telemetry.jsonl')).read_text().splitlines()]
    assert telemetry and all(not r['foreign'] for r in telemetry)
    rec=dict(prefix=prefix,cvt_kept=c,fma_kept=f,mode=mode)
    for mask,label in [(1,'CVT_path'),(2,'FMA_path'),(3,'mixed')]:
        fits=[r for r in d['fits'] if r['mask']==mask];assert len(fits)==2
        vals=[r['cycles_per_loop'] for r in fits];rec[label]=[min(vals),max(vals)]
        rec[label+'_512_residuals']=[r['crosscheck_512_residual'] for r in fits]
    records.append(rec);files=[]
    for suffix in ['.results.json','.log','.telemetry.jsonl']:
        of=p/(prefix+suffix);b=of.read_bytes();files.append(dict(name=of.name,bytes=len(b),sha256=sha(b)))
    artifacts.append(dict(prefix=prefix,files=files,outputs=outputs,telemetry_samples=len(telemetry),no_foreign_observed=True))
effects=[]
for c,f in [(0,0),(128,0),(0,128),(128,128)]:
    item=dict(cvt_kept=c,fma_kept=f)
    for label in ['CVT_path','FMA_path','mixed']:
        env={mode:[x for r in records if (r['cvt_kept'],r['fma_kept'],r['mode'])==(c,f,mode) for x in r[label]] for mode in ['all_raw1','all_raw0']}
        assert all(env.values());ranges={mode:[min(x),max(x)] for mode,x in env.items()}
        item[label]=dict(**ranges,all_raw0_minus_all_raw1=[ranges['all_raw0'][0]-ranges['all_raw1'][1],ranges['all_raw0'][1]-ranges['all_raw1'][0]])
    effects.append(item)
result=dict(status='PASS independently reconstructed every output byte and every launch digest; all matched controls and sampled telemetry verified',
            configurations=162,ordinary_launches=3240,final_output_files=162,summary=records,effects=effects,artifacts=artifacts,
            prospective_predictions=a['prospective_predictions'],full_FA_timing_used=False,NCU_used=False,accepted_new_FA_cycle_parameter=False,
            statistical_confidence_interval_claimed=False)
out=p/'fp8_dispatch_duty_audit.json';assert not out.exists();out.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ('artifacts','summary')},indent=2))
