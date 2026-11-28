"""Inspect work-ratio holdouts; do not fit full-FA timing or accept a latency."""
from pathlib import Path
import hashlib,json
p=Path(__file__).resolve().parent
read=lambda n:json.loads((p/n).read_text())
sha=lambda b:hashlib.sha256(b).hexdigest()
static=read('fp8_fma_duty_static_audit.json')
assert sha((p/'fp8_fma_duty_driver').read_bytes())==static['driver_sha256']
files=sorted(p.glob('fp8_fma_duty_*_k*_try*.results.json'))
assert len(files)==16
data=[json.loads(f.read_text()) for f in files]
baseline={};table=[];byte_checks=[]
for f,d in zip(files,data):
    v=next(v for v in static['variants'] if v['rotation']==d['rotation'] and v['fma_per_loop']==d['fma_per_loop'])
    assert sha((p/v['filename']).read_bytes())==v['sha256']==d['cubin_sha256']
    assert d['driver_sha256']==static['driver_sha256'] and len(d['rows'])==18 and d['launches']==360
    prefix=f.name.removesuffix('.results.json')
    rows={r['output_file']:r for r in d['rows']};assert len(rows)==18
    for output in d['output_files']:
        path=p/output['name'];blob=path.read_bytes();r=rows[path.name]
        assert len(blob)==32768==output['bytes'] and sha(blob)==output['sha256']
        assert r['max_abs_error']<=1e-6 and len(r['samples'])==10 and len(r['launch_output_digests'])==20
        assert len(set(r['launch_output_digests']))==1
        assert min(r['samples'])==r['min_cycles'] and sorted(r['samples'])[5]==r['median_cycles']
        key=(d['fma_per_loop'],path.name)
        if key not in baseline:baseline[key]=(blob,r['launch_output_digests'][0])
        else:assert baseline[key]==(blob,r['launch_output_digests'][0])
    telemetry=[json.loads(s) for s in (p/(prefix+'.telemetry.jsonl')).read_text().splitlines()]
    assert telemetry and all(not t['foreign'] for t in telemetry)
    byte_checks.append(dict(prefix=prefix,files=18,all_output_bytes_equal_across_C_sources=True,
        no_foreign_process_observed=True,telemetry_samples=len(telemetry)))
    row=dict(prefix=prefix,rotation=d['rotation'],fma_per_loop=d['fma_per_loop'])
    for mask,label in [(1,'conversion_alone'),(2,'FMA_or_NOP_alone'),(3,'together')]:
        fits=[r for r in d['fits'] if r['mask']==mask];assert len(fits)==2
        vals=[r['cycles_per_loop'] for r in fits]
        row[label]=[min(vals),max(vals)]
        row[label+'_512_residuals']=[r['crosscheck_512_residual'] for r in fits]
    table.append(row)

def envelope(rotation,kept):
    vals=[v for r in table if r['rotation']==rotation and r['fma_per_loop']==kept for v in r['together']]
    assert vals
    return [min(vals),max(vals)]

effects=[]
for kept in [0,32,64,96,128]:
    rz=envelope(-1,kept)
    for rot in [0,1]:
        values=envelope(rot,kept)
        effects.append(dict(rotation=rot,fma_per_loop=kept,
            extra_cycles_range=[values[0]-rz[1],values[1]-rz[0]],
            slowdown_fraction_range=[values[0]/rz[1]-1,values[1]/rz[0]-1]))
# An intentionally simple falsifiable hypothesis: difference scales with FMA
# count, anchored only by independently measured count128 (never full FA).
holdouts=[]
for rot in [0,1]:
    full=next(e['extra_cycles_range'] for e in effects if e['rotation']==rot and e['fma_per_loop']==128)
    for kept in [0,32,64,96]:
        actual=next(e['extra_cycles_range'] for e in effects if e['rotation']==rot and e['fma_per_loop']==kept)
        prediction=[v*kept/128 for v in full]
        holdouts.append(dict(rotation=rot,fma_per_loop=kept,actual_extra_range=actual,
            proportional_prediction_range=prediction,
            ranges_overlap=actual[0]<=prediction[1] and prediction[0]<=actual[1],
            not_a_statistical_confidence_interval=True))
result=dict(status='PASS goldens, paired byte comparisons and telemetry; empirical duty response only',
    configurations=288,launches_including_warmup=5760,final_output_files=288,
    driver_sha256=static['driver_sha256'],checks=byte_checks,summary=table,effects=effects,
    proportional_to_FMA_count_holdouts=holdouts,full_FA_timing_used=False,
    accepted_new_FA_cycle_parameter=False,
    limitations=['Removed FMA source reads and reuse hints are part of the changed work; fixed instruction issue and encoded delays remain',
        'Retained FMA opcodes and all converter opcodes are byte-identical across duty except separately controlled C source',
        'No measured loop slope is a pure hardware service time or full-FA tile time',
        'No register bank numbering or operand collector mechanism is established'])
(p/'fp8_fma_duty_audit.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(dict(status=result['status'],table=[{k:v for k,v in r.items() if not k.endswith('residuals')} for r in table],effects=effects,holdouts=holdouts),indent=2))
