"""Audit C-source rotations without using any full-FA time or cycle value."""
from pathlib import Path
import hashlib,json

p=Path(__file__).resolve().parent
read=lambda n:json.loads((p/n).read_text())
sha=lambda b:hashlib.sha256(b).hexdigest()
static=read('fp8_c_rotation_static_audit.json')
host=read('fp8_c_rotation_driver_audit.json')
assert sha((p/'fp8_c_rotation_driver').read_bytes())==host['driver_sha256']
prefixes=['fp8_c_rotation_rz_try0','fp8_c_rotation_1_try0',
          'fp8_c_rotation_0_try0','fp8_c_rotation_4_try0',
          'fp8_c_rotation_2_try0','fp8_c_rotation_rz_try1']
data=[read(s+'.results.json') for s in prefixes]
baseline={}
checks=[]
summary=[]
for prefix,d in zip(prefixes,data):
    variant=next(x for x in static['variants'] if x['rotation']==d['rotation'])
    assert sha((p/variant['filename']).read_bytes())==variant['sha256']==d['cubin_sha256']
    assert d['driver_sha256']==host['driver_sha256']
    assert d['launches']==1080 and len(d['rows'])==54 and len(d['output_files'])==54
    rows={r['output_file']:r for r in d['rows']}
    assert len(rows)==54
    for f in d['output_files']:
        path=p/f['name'];blob=path.read_bytes();key=path.name;r=rows[key]
        assert len(blob)==32768==f['bytes'] and sha(blob)==f['sha256']
        assert r['max_abs_error']<=1e-6
        assert len(r['samples'])==10 and len(r['launch_output_digests'])==20
        assert len(set(r['launch_output_digests']))==1
        assert min(r['samples'])==r['min_cycles'] and sorted(r['samples'])[5]==r['median_cycles']
        if prefix==prefixes[0]:baseline[key]=(blob,r['launch_output_digests'][0])
        else:
            assert baseline[key][0]==blob,'Full output mismatch '+prefix+' '+key
            assert baseline[key][1]==r['launch_output_digests'][0]
    telemetry=[json.loads(s) for s in (p/(prefix+'.telemetry.jsonl')).read_text().splitlines()]
    assert telemetry and all(not t['foreign'] for t in telemetry)
    checks.append(dict(prefix=prefix,all_output_bytes_identical_to_baseline=True,
        output_bytes_compared=54*32768,all_20_launch_digests_identical=True,
        telemetry_samples=len(telemetry),no_foreign_process_observed=True))
    for op,name in [(0,'EX2'),(1,'packed_FMA'),(2,'MAX3')]:
        row=dict(prefix=prefix,rotation=d['rotation'],other=name)
        for mask,label in [(1,'CVT_alone'),(2,'other_alone'),(3,'together')]:
            fs=[r for r in d['fits'] if r['other']==op and r['mask']==mask]
            values=[r['cycles_per_loop'] for r in fs];assert len(values)==2
            row[label]=[min(values),max(values)]
            row[label+'_512_residuals']=[r['crosscheck_512_residual'] for r in fs]
        summary.append(row)
rz=[f['cycles_per_loop'] for d in (data[0],data[-1]) for f in d['fits'] if f['other']==1 and f['mask']==3]
effects=[]
for d in data[1:-1]:
    vals=[f['cycles_per_loop'] for f in d['fits'] if f['other']==1 and f['mask']==3]
    effects.append(dict(rotation=d['rotation'],extra_cycles_per_loop_range=[min(vals)-max(rz),max(vals)-min(rz)],
        slowdown_fraction_range=[min(vals)/max(rz)-1,max(vals)/min(rz)-1]))
result=dict(status='PASS all byte comparisons, launch checks, hashes and telemetry',
    configurations=324,launches_including_warmup=6480,warmups=10,samples=10,
    unique_final_output_files=324,bytes_per_final_output=32768,
    original_values_unchanged=True,only_c_source_byte_changed=True,
    driver_sha256=host['driver_sha256'],checks=checks,summary=summary,effects=effects,
    readonly_registers={k:v['ordered_readonly_y_registers'] for k,v in static['kernels'].items()},
    physical_bank_map_assumed=False,full_FA_timing_used=False,
    accepted_new_FA_cycle_parameter=False,
    limits=['All selected readonly y registers may occupy the same physical bank class; no bank numbering assumed',
        'Loop still contains 128 NOPs, so measured slope is not pure conversion service or latency',
        'Only the last complete output per configuration is saved; all 20 launches are golden checked and digested',
        'A per-conversion penalty cannot be inferred from one mixed instruction ratio'])
(p/'fp8_c_rotation_audit.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(dict(status=result['status'],summary=summary,effects=effects,readonly_registers=result['readonly_registers']),indent=2))
