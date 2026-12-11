"""Check retained named-barrier event matching, not CUDA hardware correctness."""
import json
from pathlib import Path

def model(n,tiles):
    events=[(t,j) for t in range(tiles) for j in range(n)]
    p0_arr=[e for e in events if e!=(0,0)]
    p0_wait=list(p0_arr)  # QK1(t,j) consumes S0(t,j).
    p1_arr=list(events)
    p1_wait=list(events[:-1])  # QK0(next event) consumes S1(previous event).
    keep0=lambda e:e[1]==0
    keep1=lambda e:e[1]==0 or e[1]==n-1
    new0_arr=[e for e in p0_arr if keep0(e)]
    new0_wait=[e for e in p0_wait if e[1]==0]
    new1_arr=[e for e in p1_arr if keep1(e)]
    # Prologue always consumes prior tile's tail; steady i=0 consumes first S1.
    new1_wait=[]
    for idx,dest in enumerate(events[1:],1):
        if dest[1] in (0,1):new1_wait.append(events[idx-1])
    assert new0_arr==new0_wait
    assert new1_arr[:-1]==new1_wait and new1_arr[-1]==events[-1]
    # Every omitted p0 producer corresponds to a steady QK0 completed by the
    # MMA role's own full.wait before QK1 scale copy. Omitted p1 events are
    # internal: QK1 full.wait returns before next-loop QK0 scale copy.
    assert all(j>0 for t,j in p0_arr if not keep0((t,j)))
    assert all(0<j<n-1 for t,j in p1_arr if not keep1((t,j)))
    # Generation overrun is prevented by these retained dependency chains:
    # p0 first S0 -> prologue QK1 wait -> QK1 -> ... -> next tile first S0.
    # p1 first S1 -> first steady QK0 wait -> ... -> last S1 -> next prologue
    # QK0 wait -> next QK1 -> next first S1. N=1 merges first/last once.
    assert len(new0_arr)==tiles-1
    assert len(new1_arr)==tiles*(1 if n==1 else 2)
    return dict(N=n,tiles=tiles,p0_retained=len(new0_arr),p1_retained=len(new1_arr),
                p0_removed=len(p0_arr)-len(new0_arr),p1_removed=len(p1_arr)-len(new1_arr),
                unmatched_final_p1=1,matched=True)

if __name__=='__main__':
    rows=[model(n,t) for n in (1,2,3,4,64,65,1329,3987) for t in (1,2,3)]
    result=dict(status='PASS_NAMED_EVENT_SEQUENCE_MODEL',cases=rows,
        caveat='Checks explicit source event correspondence and boundary counts only; not a CUDA memory-model or hardware proof.')
    Path(__file__).with_name('event_model.json').write_text(json.dumps(result,indent=2)+'\n')
    print(result['status'],len(rows))
