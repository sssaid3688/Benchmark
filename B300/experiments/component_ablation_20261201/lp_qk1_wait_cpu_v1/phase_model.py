"""Finite event-model audit of pending QK1 phase, count and crossed TMEM spans."""
from pathlib import Path
from collections import Counter
import json
from prepare import H,sha,save,validate
manifest=validate(H/'overlay_v1')
def trace(n,first,defer):
    phase=first;pending=None;events=[];waited=[]
    for i in range(n):
        events.append(('PV0',i,phase))
        if defer and i>0:
            assert pending==(i-1,phase^1)
            waited.append(pending);events.append(('WAIT_QK1',*pending));pending=None
        assert pending is None
        events.append(('QK0',i,phase));events.append(('PV1',i,phase));events.append(('WAIT_QK0',i,phase))
        events.append(('QK1',i,phase));pending=(i,phase)
        if not defer:
            waited.append(pending);events.append(('WAIT_QK1',*pending));pending=None
        events.append(('K_RELEASE_TC_COMMIT',i,phase));phase^=1
    if defer and n>0:
        assert pending==(n-1,phase^1)
        waited.append(pending);events.append(('WAIT_QK1',*pending));pending=None
    assert pending is None
    events.append(('Q_RELEASE_AND_FINAL_PV',n,phase))
    expected=[(i,first^(i&1)) for i in range(n)];assert waited==expected
    return events,phase
rows=[]
for first in (0,1):
    for counts in ((0,),(1,),(2,),(3,),(7,),(16,),(62,),(63,),(64,),(1328,),(3986,),(0,1,2,0,3,7,64,1)):
        phases=[first,first];total=0
        for n in counts:
            traces=[]
            for j,delay in enumerate((False,True)):
                t,end=trace(n,phases[j],delay);traces.append(t)
                # Each subsequent persistent work tile has one unchanged prologue commit per stage.
                phases[j]=end^1
            assert Counter(traces[0])==Counter(traces[1]) and phases[0]==phases[1]
            total+=n
        rows.append(dict(initial_phase=first,persistent_loop_counts=counts,steady_iterations=total,waits_each_stage=total,final_phase=phases[0]))
# From the prior host layout and audited UTCCP destinations; column intervals inclusive.
qk1=dict(reads=[(96,103)],writes=[(128,255)])
pv0=dict(reads=[(32,63)],writes=[(64,71),(256,383)])
overlap=lambda a,b:max(a[0],b[0])<=min(a[1],b[1])
for a in qk1['writes']:
    assert all(not overlap(a,b) for b in pv0['reads']+pv0['writes'])
for a in qk1['reads']:
    assert all(not overlap(a,b) for b in pv0['writes'])
assert overlap((128,255),(224,231)) # next QK0 SF copy must remain after deferred wait + P1-drain handshake
r=dict(status='PASS_QK1_PHASE_EVENT_MODEL_NOT_RUNTIME_PROOF',auditor_sha256=sha(__file__),source_manifest_sha256=sha(H/'overlay_v1/manifest.json'),
    cases=rows,case_count=len(rows),qk1=qk1,crossed_pv0=pv0,GPU_launches=0,
    invariant='One observer per steady QK, original phase consumed before subsequent QK1 commit; zero-iteration path emits no extra wait; final QK1 drained before Q release/final PV; K release remains TC commit.',
    limitations='Finite phase/event model and known column disjointness only. Not CUDA execution, not exhaustive GPU memory-model proof. Initial prologue, named softmax drain, TMA stage release and actual SASS must still be audited; small-shape and both full-shape runtime checks remain mandatory.')
save(H/'phase_model.json',r);print(json.dumps(dict(status=r['status'],cases=len(rows),GPU_launches=0)))
