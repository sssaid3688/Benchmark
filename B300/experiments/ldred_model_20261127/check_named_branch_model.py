"""Compare verified-gating/forward-branch changes against the relaxed model."""
from pathlib import Path
import json
from pipeline_cycle_bound import evaluate
p=Path(__file__).resolve().parent
params=json.loads((p/'pipeline_cycle_deferred_relaxed.json').read_text())['parameters']
a,ea,ra=evaluate(dict(params,named_branch_gate=False))
b,eb,rb=evaluate(dict(params,named_branch_gate=True))
assert a==b and set(ea)<set(eb)
added=set(eb)-set(ea)
assert len(added)==4 and all(e.reason=='named_barrier_gates_post_uniform_branch' and e.cycles==0 and e.lag==0 for e in added)
assert {e.dst for e in added}=={'g0:9c40','g1:9ce0'}
assert ra['recurrence_cycles']==rb['recurrence_cycles']==767
c,ec,rc=evaluate(dict(params,named_branch_gate=True,forward_uniform_branch_issue=10))
assert b==c and len(eb)==len(ec)
changed=[(x,y) for x,y in zip(eb,ec) if x!=y]
assert len(changed)==6 and all(x.src==y.src and x.dst==y.dst and x.lag==y.lag and y.reason=='forward_uniform_taken_branch' and y.cycles>x.cycles for x,y in changed)
assert rc['recurrence_cycles']==772
result=dict(status='PASS',post_branch_gate_edges=4,gating_recurrence=767,
    forward_branch_changed_edges=[dict(src=x.src,dst=x.dst,old_cycles=x.cycles,new_cycles=y.cycles) for x,y in changed],
    forward_branch_recurrence=772,full_fa_time_used=False,
    caveat='Forward-branch target-distance transfer is explicit and conditional; no P/backward latency added')
(p/'named_branch_model_check.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
