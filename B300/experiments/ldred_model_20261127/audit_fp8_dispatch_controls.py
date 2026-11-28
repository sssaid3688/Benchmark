"""Audit completed source-position or NOP-yield experiments, never launch GPU."""
from pathlib import Path
import argparse,hashlib,json
p=Path(__file__).resolve().parent
sha=lambda b:hashlib.sha256(b).hexdigest()

def audit(kind):
    assert kind in ('swap','yield','f2fp_delay2')
    stem={'swap':'fp8_fma_source_swap','yield':'fp8_nop_yield','f2fp_delay2':'fp8_f2fp_yield'}[kind]
    a=json.loads((p/(stem+'_static_audit.json')).read_text())
    assert sha((p/a['driver']).read_bytes())==a['driver_sha256']
    paths=sorted(p.glob(stem+'_*_try*.results.json'))
    assert len(paths)=={'swap':16,'yield':5,'f2fp_delay2':4}[kind],(kind,len(paths))
    reference={};records=[];artifacts=[]
    keys=['c_source','fma_reuse','swapped'] if kind=='swap' else ['mode']
    for path in paths:
        d=json.loads(path.read_text());v=next(v for v in a['variants'] if all(v[k]==d[k] for k in keys))
        assert sha((p/v['filename']).read_bytes())==v['sha256']==d['cubin_sha256']
        assert d['driver_sha256']==a['driver_sha256'] and d['launches']==360
        assert len(d['rows'])==18 and len(d['output_files'])==18
        rows={r['output_file']:r for r in d['rows']};output_records=[]
        for o in d['output_files']:
            f=p/o['name'];b=f.read_bytes();r=rows[f.name]
            assert len(b)==32768 and sha(b)==o['sha256']
            assert r['a']==3 and r['b']==1 and r['max_abs_error']<=1e-6
            assert len(r['samples'])==10 and min(r['samples'])==r['min_cycles'] and sorted(r['samples'])[5]==r['median_cycles']
            assert len(r['launch_output_digests'])==20 and len(set(r['launch_output_digests']))==1
            value=(b,r['launch_output_digests'][0])
            if f.name in reference:assert reference[f.name]==value
            else:reference[f.name]=value
            output_records.append(dict(name=o['name'],sha256=sha(b),bytes=len(b)))
        prefix=path.name.removesuffix('.results.json')
        telemetry=[json.loads(s) for s in (p/(prefix+'.telemetry.jsonl')).read_text().splitlines()]
        assert telemetry and all(not r['foreign'] for r in telemetry)
        record={k:d[k] for k in keys};record['prefix']=prefix
        for mask,label in [(1,'CVT_alone'),(2,'FMA_alone'),(3,'mixed')]:
            fits=[x for x in d['fits'] if x['mask']==mask];assert len(fits)==2
            vals=[x['cycles_per_loop'] for x in fits]
            record[label]=[min(vals),max(vals)]
            record[label+'_512_residuals']=[x['crosscheck_512_residual'] for x in fits]
        records.append(record)
        files=[]
        for suffix in ['.results.json','.log','.telemetry.jsonl']:
            f=p/(prefix+suffix);b=f.read_bytes();files.append(dict(name=f.name,sha256=sha(b),bytes=len(b)))
        artifacts.append(dict(prefix=prefix,files=files,outputs=output_records,telemetry_samples=len(telemetry),no_foreign_observed=True))
    def envelope(label,**fields):
        vals=[v for r in records if all(r[k]==value for k,value in fields.items()) for v in r[label]]
        assert vals;return [min(vals),max(vals)]
    diff=lambda a,b:[a[0]-b[1],a[1]-b[0]]
    if kind=='swap':
        before=diff(envelope('mixed',c_source='r5',fma_reuse='original',swapped=False),
                    envelope('mixed',c_source='r4',fma_reuse='original',swapped=False))
        after=diff(envelope('mixed',c_source='r5',fma_reuse='original',swapped=True),
                   envelope('mixed',c_source='r4',fma_reuse='original',swapped=True))
        assessment=dict(r5_minus_r4_before=before,r5_minus_r4_after=after,
                        sign_reversal_observed=before[0]>0 and after[1]<0,
                        positive_sign_retained=before[0]>0 and after[0]>0)
    elif kind=='yield':
        base=envelope('CVT_alone',mode='all_raw1');effects=[]
        for mode,count in [('original',21),('quarter_raw0',32),('all_raw0',128)]:
            delta=diff(envelope('CVT_alone',mode=mode),base)
            effects.append(dict(mode=mode,raw0_nops=count,measured_delta_range=delta,
                                prospective_raw0_prediction=count,residual_range=[v-count for v in delta]))
        assessment=dict(relative_to_all_raw1=effects,
                        statistical_confidence_interval_claimed=False,
                        acceptance_note='Report residuals and controls; do not automatically turn this into universal arbitration semantics')
    else:
        base=envelope('CVT_alone',mode='all_raw1')
        assessment=dict(relative_to_all_raw1=[dict(mode=mode,measured_delta_range=diff(envelope('CVT_alone',mode=mode),base),
                                                   prospective_prediction=0) for mode in ['original','all_raw0']],
                        scope='Encoded delay2 F2FP, one eligible warp per SMSP; no complete arbitration policy established')
    result=dict(status='PASS complete goldens, individual samples, full output bytes, hashes and sampled telemetry',
                kind=kind,configurations=len(paths)*18,ordinary_launches_including_warmup=len(paths)*360,
                final_output_files=len(paths)*18,all_equivalent_output_bytes_identical=True,
                summary=records,prospective_assessment=assessment,artifacts=artifacts,
                full_FA_timing_used=False,NCU_used=False,accepted_new_FA_cycle_parameter=False)
    (p/(stem+'_audit.json')).write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(dict(kind=kind,status=result['status'],configurations=result['configurations'],
                         summary=[{k:v for k,v in r.items() if not k.endswith('residuals')} for r in records],
                         prospective_assessment=assessment),indent=2),flush=True)
    return result

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('kind',choices=['swap','yield','f2fp_delay2']);args=ap.parse_args();audit(args.kind)
