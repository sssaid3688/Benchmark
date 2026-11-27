"""Infer isolated completion constraints, never whole-SM TMEM throughput."""
from pathlib import Path
import hashlib,json,re
p=Path(__file__).resolve().parent
patch=json.loads((p/'tmem_boundary_patch_audit.json').read_text())
loaded=json.loads((p/'tmem_boundary_loaded_audit.json').read_text())
assert loaded['cubin_sha256']==patch['wait_cubin_sha256']
assert hashlib.sha256((p/'ncu_tmem_boundary_try0.source.csv').read_bytes()).hexdigest()==loaded['source_sha256']
rows={arm:json.loads((p/f'tmem_boundary_{arm}_try0.summary.json').read_text()) for arm in ('wait','early','aggregate')}
lookup={arm:{(r['mode'],r['warps']):r for r in data} for arm,data in rows.items()}
results=[]
for c in sorted(patch['changed_functions'],key=lambda x:x['mode']):
    mode=c['mode'];a=lookup['wait'][mode,1];b=lookup['early'][mode,1]
    minimum=a['individual_span']['min'];early=b['individual_span']['min']
    assert early==(5 if mode>=4 else 3)
    # Start CS2R immediately precedes first LDTM with stall=1 in audited copy.
    part=next(x for x in (p/'tmem_boundary_wait.sass').read_text().split('Function : ')[1:] if f'ILi{mode}EE' in x.splitlines()[0])
    pattern=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
    instructions=[dict(pc=int(m[1],16),asm=m[2].strip(),hi=int(m[4],16)) for m in re.finditer(pattern,part)]
    start=next(x for x in instructions if x['pc']==int(c['new_start_pc'],16))
    assert 'SR_CLOCKLO' in start['asm'] and (start['hi']>>41)&15==1
    stop=next(x for x in instructions if x['pc']==int(c['end_clock_pc'],16))
    assert (stop['hi']>>52)&63==c['end_clock_wait_mask']
    results.append(dict(mode=mode,clock_span_min=minimum,early_control_span_min=early,
                        clock_to_first_load_cycles=1,conditional_load_to_completion_cycles=minimum-1,
                        sample_count=a['samples'],one_warp_distribution=a['individual_span']))
for w in (1,4,8):
    assert lookup['aggregate'][4,w]['individual_span']==lookup['wait'][4,w]['individual_span']
result=dict(status='independent isolated scoreboard-completion parameters; loaded native boundary and output checks passed',
            results=results,
            suggested_conditional_parameters=dict(stats_load_result=11,tmem_load_result=28,score_pair_result=46),
            aggregate_native_style_control='Mode4 first load has no write barrier; end clock waits only on last load. Individual spans remain exactly47 for 1/4/8 warps.',
            limits=['Same-SM clock offset cancellation and encoded start delay are assumed',
                    'Native score pair aggregates completion; independent matching control checked',
                    'Different warp starts are staggered by surrounding output/checkpoint work; all_warps_span is NOT TMEM bandwidth or initiation interval',
                    'Single-vs-double delta18/16 is a candidate serialization cost, not independently validated universal issue throughput',
                    'Other-warp or Tensor Core contention may add delays; optimistic isolated parameters only',
                    'Old multiwarp throughput model that failed holdout remains failed; these measurements do not validate it',
                    'No full FA measured cycles used'])
(p/'tmem_boundary_model.json').write_text(json.dumps(result,indent=2),newline='\n')
print(json.dumps(result,indent=2))
