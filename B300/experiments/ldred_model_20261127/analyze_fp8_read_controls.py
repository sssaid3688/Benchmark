"""Audit numeric identity and two-factor read-source/reuse interaction."""
from pathlib import Path
import hashlib,json,sys
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
read=lambda n:json.loads((p/n).read_text())
base=read('fp8_read_controls_static_audit.json');variants=base['variants']
extended=len(sys.argv)>1 and sys.argv[1]=='extended'
if extended:variants+=read('fp8_read_slot_controls_static_audit.json')['variants']
files=sorted(p.glob('fp8_read_controls_*_try*.results.json'))
assert len(files)==(21 if extended else 15)
assert sha((p/base['driver']).read_bytes())==base['driver_sha256']
reference={};records=[];byte_checks=[]
for f in files:
    d=json.loads(f.read_text());v=next(v for v in variants if (v['c_source'],v['fma_reuse'])==(d['c_source'],d['fma_reuse']))
    assert d['driver_sha256']==base['driver_sha256']
    assert sha((p/v['filename']).read_bytes())==v['sha256']==d['cubin_sha256']
    assert len(d['rows'])==18 and len(d['output_files'])==18 and d['launches']==360
    prefix=f.name.removesuffix('.results.json');rows={r['output_file']:r for r in d['rows']}
    for o in d['output_files']:
        q=p/o['name'];b=q.read_bytes();r=rows[q.name]
        assert len(b)==32768 and sha(b)==o['sha256']
        assert r['max_abs_error']<=1e-6 and len(r['samples'])==10
        assert min(r['samples'])==r['min_cycles'] and sorted(r['samples'])[5]==r['median_cycles']
        assert len(r['launch_output_digests'])==20 and len(set(r['launch_output_digests']))==1
        val=(b,r['launch_output_digests'][0])
        if q.name not in reference:reference[q.name]=val
        else:assert reference[q.name]==val
    telemetry=[json.loads(s) for s in (p/(prefix+'.telemetry.jsonl')).read_text().splitlines()]
    assert telemetry and all(not r['foreign'] for r in telemetry)
    byte_checks.append(dict(prefix=prefix,files=18,bytes_equal=True,no_foreign_process_observed=True,telemetry_samples=len(telemetry)))
    row=dict(prefix=prefix,c_source=d['c_source'],fma_reuse=d['fma_reuse'])
    for mask,label in [(1,'CVT_alone'),(2,'FMA_alone'),(3,'mixed')]:
        fs=[f for f in d['fits'] if f['mask']==mask];assert len(fs)==2
        vals=[f['cycles_per_loop'] for f in fs];row[label]=[min(vals),max(vals)]
        row[label+'_512_residuals']=[f['crosscheck_512_residual'] for f in fs]
    records.append(row)
def envelope(c,mode):
    vals=[v for r in records if r['c_source']==c and r['fma_reuse']==mode for v in r['mixed']]
    assert vals
    return min(vals),max(vals)
effects=[]
for c in ['rz','alias','rotate1','r4','r5','r24','r25']:
    a,b=envelope(c,'original'),envelope(c,'off')
    effects.append(dict(c_source=c,clear_both_reuse_extra_cycles_range=[b[0]-a[1],b[1]-a[0]]))
if extended:
    for c in ['rz','r4','r5']:
        a=envelope(c,'original')
        for mode in ['b_off','c_off']:
            b=envelope(c,mode);effects.append(dict(c_source=c,clear_mode=mode,extra_cycles_range=[b[0]-a[1],b[1]-a[0]]))
result=dict(status='PASS output bytes, goldens, individual samples, artifact hashes and telemetry',
    configurations=len(files)*18,launches_including_warmup=len(files)*360,final_output_files=len(files)*18,
    all_equivalent_outputs_bit_identical=True,summary=records,reuse_effects=effects,checks=byte_checks,
    full_fa_timing_used=False,bank_mapping_assumed=False,accepted_new_FA_cycle_parameter=False,
    limitations=['Measured interaction supports an operand-read/cache hypothesis but is not a universal per-CVT latency',
        'Native FA operands, interleaving, and result forwarding differ; no full-kernel transfer has been established',
        'Fully setting reuse was rejected statically at21 sites; that binary never ran',
        'All setup detours are identical and outside steady loops but within clock envelope once'])
out='fp8_read_controls_extended_audit.json' if extended else 'fp8_read_controls_audit.json'
(p/out).write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(dict(status=result['status'],summary=[{k:v for k,v in r.items() if not k.endswith('residuals')} for r in records],effects=effects),indent=2))
