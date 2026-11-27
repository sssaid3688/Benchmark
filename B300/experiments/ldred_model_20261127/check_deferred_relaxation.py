"""Prove model relaxation does not depend on an immediate named-barrier join."""
from pathlib import Path
import json
from pipeline_cycle_bound import build,evaluate
p=Path(__file__).resolve().parent
old=json.loads((p/'pipeline_cycle_operand_reads.json').read_text())
params=dict(old['parameters'],assume_immediate_named_join=False)
nodes,edges,current=evaluate(params)
legacy_nodes,legacy_edges,legacy=evaluate(dict(params,assume_immediate_named_join=True))
assert nodes==legacy_nodes and set(edges)<set(legacy_edges)
removed=set(legacy_edges)-set(edges)
assert len(removed)==4 and all(e.reason=='both_score_load_groups_join' for e in removed)
linear=json.loads((p/'controller_bound.json').read_text())
assert current['recurrence_cycles']==legacy['recurrence_cycles']==old['recurrence_cycles']==767
old_feasible=json.loads((p/'pipeline_modulo_1024_operand_reads.json').read_text())
got=old_feasible['timeline'];period=old_feasible['period']
assert all(got[e.dst]+e.lag*period>=got[e.src]+e.cycles for e in edges)
# Resource reservations and issue assignments were not changed by removing edges.
issue_phases=[got[n]%period for n,i in nodes.items() if i['role']!='tc']
assert len(set(issue_phases))==len(issue_phases)
(p/'pipeline_cycle_deferred_relaxed.json').write_text(json.dumps(current,indent=2),newline='\n')
result=dict(status='PASS',removed_edges=4,recurrence_before=767,recurrence_after=current['recurrence_cycles'],
    old_1024_timeline_remains_feasible=True,optimizer_rerun=False,
    phase_bound_776_status='Withdrawn from accepted bounds pending native BRA.U gating validation; historical JSON retained',
    caveat='This relaxation does not prove native BRA.U is exempt. It avoids requiring that unverified assumption.',
    strongest_established_conditional_bound_remains=786)
(p/'deferred_relaxation_check.json').write_text(json.dumps(result,indent=2),newline='\n')
print(json.dumps(result,indent=2))
