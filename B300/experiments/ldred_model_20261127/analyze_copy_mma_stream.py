"""Calibrate independent stream-window slope; never read full-FA timings."""
from pathlib import Path
from fractions import Fraction
import json,hashlib,sys
p=Path(__file__).resolve().parent
ordered=not (len(sys.argv)>1 and sys.argv[1]=='legacy')
name='copy_mma_stream'+('_ordered' if ordered else '')
aud=json.loads((p/(name+'_static_audit.json')).read_text())
hold_aud=json.loads((p/(name+'_holdout_audit.json')).read_text())
neg_aud=json.loads((p/(name+'_negative_audit.json')).read_text())
for stem,key,record in [(name,'executable_sha256',aud),
                        (name+'_holdout','executable_sha256',hold_aud),
                        (name+'_negative','negative_sha256',neg_aud)]:
    expected=record[key]
    assert hashlib.sha256((p/stem).read_bytes()).hexdigest()==expected
    runtime=Path('/tmp/b300_fa_ldred_model_build/b200_blackwell_fmha_mxfp8')/('b300_fa_'+stem)
    assert hashlib.sha256(runtime.read_bytes()).hexdigest()==expected
assert hold_aud['native_instructions_identical'] and aud['identical_mma_numeric_inputs_across_modes']
negative=json.loads((p/(name+'_negative_try0.results.json')).read_text())
assert negative['numerical_dependency_is_live'] and negative['host_exit']==4
base=json.loads((p/(name+'_try0.results.json')).read_text())
hold=json.loads((p/(name+'_holdout_try0.results.json')).read_text())
smoke_stem=name+('_smoke_try0' if ordered else '_smoke_try1')
smoke=json.loads((p/(smoke_stem+'.results.json')).read_text())
assert len(base)==30 and len(hold)==18 and len(smoke)==9
assert all(r['smoke']==0 and r['samples']==1180 and sum(r['counts'].values())==1180 for r in base+hold)
for stem in [name+'_try0',name+'_holdout_try0',smoke_stem,name+'_negative_try0']:
    states=[json.loads(s) for s in (p/(stem+'.telemetry.jsonl')).read_text().splitlines()]
    assert states and all(not x['foreign'] for x in states)
fits=[]
for sweep in (0,1):
    for mode in (0,1,2):
        points={r['tiles']:r for r in base if r['sweep']==sweep and r['mode']==mode}
        slope=Fraction(points[16]['min']-points[4]['min'],12)
        intercept=points[4]['min']-4*slope
        assert slope==512 and intercept==419
        residuals=[]
        for r in base+hold:
            if r['sweep']==sweep and r['mode']==mode:
                error=Fraction(r['min'])-(intercept+slope*r['tiles'])
                assert error==0
                residuals.append(dict(tiles=r['tiles'],min=r['min'],median=r['median'],max=r['max'],error=float(error)))
        fits.append(dict(sweep=sweep,mode=mode,fit_lengths=[4,16],cycles_per_pair=float(slope),
            window_intercept=float(intercept),prospective_heldout_lengths=[3,6,12],points=residuals))
comparisons=[]
for sweep in (0,1):
    for n in (1,2,3,4,6,8,12,16):
        data={r['mode']:r for r in base+hold if r['sweep']==sweep and r['tiles']==n}
        assert len(data)==3
        assert len({r['min'] for r in data.values()})==1
        comparisons.append(dict(sweep=sweep,tiles=n,min_cycles=data[0]['min'],
            copy_unused_minus_no_copy=data[1]['min']-data[0]['min'],
            consumed_minus_unused=data[2]['min']-data[1]['min']))
result=dict(status=('PASS: no additional minimum stream slope from two scale copies per QK/PV pair in this independent window test' if ordered else 'DIAGNOSTIC ONLY: superseded by explicit tcgen05 synchronization variant'),
    active_for_hardware_inference=ordered,explicit_tcgen05_sync_pairs=aud.get('before_after_pairs_in_source_and_ptx',0),
    conditional_cycles_per_pair=512,window_intercept_not_a_hardware_latency=419,
    added_per_pair_delay_accepted=0,full_fa_timing_used=False,
    full_configs=48,full_launches=960,timed_samples=56640,warmups_per_config=10,
    matched_smoke_launches=9,negative_control=negative,runtime_hashes_match=True,
    all_timing_samples_equal_affine=all(r['min']==r['max']==512*r['tiles']+419 for r in base+hold),
    fits=fits,comparisons=comparisons,
    limitations=['Zero added slope applies to this tested 1..16-pair window and scheduling, not all CP workloads',
        'The intercept includes setup/election/final completion and cannot be added per FA tile',
        'Native FA has different address preparation, two-stage reuse, other roles and TMEM contention',
        'Minima follow the affine model; not every timing sample is identical',
        'No GPU-memory SASS or dynamic instruction-counter claim; native code identity and live-data controls are checked',
        'The initial unmatched-value prototype is archived and excluded'])
(p/(name+'_result_model.json')).write_text(json.dumps(result,indent=2))
print('COPY_MMA_STREAM_MODEL_PASS',name,': six fits512, all heldout residuals0, 48 configs56640 samples')
