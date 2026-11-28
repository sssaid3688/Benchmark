"""Reject an incorrect polarity using prior independent single-warp data.

This derives a conditional serial lower bound before reading measurements.
It does not tune a branch delay, fit FA timing, or prove a scheduler policy.
"""
from pathlib import Path
from collections import Counter
import hashlib,json
from sass_schedule import read
p=Path(__file__).resolve().parent
source=p/'warp_partition_probe.sass'
loop=[x for x in read(source) if 0x340<=x['pc']<=0x760]
assert len(loop)==67 and sum('FFMA' in x['asm'] for x in loop)==64
assert loop[-1]['asm']=='BRA.U UP0, 0x340'
predictions=[]
for bit in [0,1]:
    # A one-cycle exclusion raises the next same-warp issue gap to at least2.
    # Keep only the encoded backedge delay; do not fit or import a branch tail.
    bound=sum(max(1,x['stall'],2 if x['yield']==bit else 1) for x in loop)
    predictions.append(dict(yield_raw_bit=bit,conditional_cycles_per_loop_at_least=bound))
# Measured data are from an independent arithmetic calibration, never full FA.
f=p/'warp_partition_try0.fit.json';observed=json.loads(f.read_text())
rows=[r for r in observed if r['mask']==1]
assert len(rows)==2 and all(r['active_warps']==[0] for r in rows)
lo=min(r['slope'] for r in rows);hi=max(r['slope'] for r in rows)
assert lo==hi==76
for r in predictions:
    r['inconsistent_with_observed_slope']=r['conditional_cycles_per_loop_at_least']>hi
assert not predictions[0]['inconsistent_with_observed_slope']
assert predictions[1]['inconsistent_with_observed_slope']
result=dict(status='RAW1 one-cycle yield hypothesis rejected by independent single-warp holdout',
            predictions=predictions,observed_cycles_per_loop_range=[lo,hi],
            encoded_loop_cycles=sum(max(1,x['stall']) for x in loop),
            instruction_classes=[dict(raw=raw,stall=stall,count=count) for (raw,stall),count in
                                 sorted(Counter((x['yield'],x['stall']) for x in loop).items())],
            source=dict(name=source.name,sha256=hashlib.sha256(source.read_bytes()).hexdigest()),
            independent_observed_source=dict(name=f.name,sha256=hashlib.sha256(f.read_bytes()).hexdigest()),
            full_FA_timing_used=False,new_GPU_run=False,accepted_new_FA_cycle_parameter=False,
            interpretation='Compatibility of raw0 is not proof of its exact semantics; the prepared NOP-only control tests polarity and additive exclusion directly',
            limits=['Uses two prior single-warp minimum-slope sweeps, not a statistical confidence interval',
                    'No inference of youngest-ready or round-robin arbitration',
                    'Formal FA bound unchanged; native raw0-marked instructions already have encoded delay>=2'])
(p/'yield_polarity_holdout_audit.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
