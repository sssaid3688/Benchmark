"""Add only independently calibrated uniform-address checks to the valid graph.

Existing ready=0 cuts remain valid under stronger constraints, by monotonicity.
No old ready=61 cut or untested vector-address latency is imported.
"""
from pathlib import Path
from dataclasses import asdict
from fractions import Fraction
import hashlib,json
from pipeline_cycle_bound import Edge,build
from extend_pipeline_energetic_closure import deduplicate,certify
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
probe=json.loads((p/'ready_result_summary.json').read_text())
assert probe['conditional_result_model_supported'] and probe['all_raw_bytes_and_timestamps_verified']
assert probe['all_holdouts_passed'] and not probe['full_FA_timing_used']
L=probe['candidate_result_cycles'];assert int(L)==L and L>0;L=int(L)
native=json.loads((p/'native_ready_spacing_audit.json').read_text())
uniform={r['node'] for r in native['modeled_checks'] if r['address_class']=='uniform'}
assert len(uniform)==5 and native['all_first_waits_at_least2']
zero=json.loads((p/'pipeline_ready_relaxed_summary.json').read_text())
extension=json.loads((p/'pipeline_ready_relaxed_extension_summary.json').read_text())
assert zero['parameters']['ready_check']==0 and extension['selected_operator_fixed_point']
nodes,base=build(zero['parameters']);same,nonzero=build(dict(zero['parameters'],ready_check=L));assert nodes==same
assert set(base)<=set(nonzero)
new=[e for e in nonzero if e not in set(base)]
assert all(e.reason.startswith('scoreboard_result:SYNCS.PHASECHK') and e.cycles==L for e in new)
added=[e for e in new if e.src in uniform]
assert {e.src for e in added}==uniform
parents=[];edges=list(base)
for ref in zero['rounds']+extension['records']:
    raw=(p/ref['file']).read_bytes();assert sha(raw)==ref['sha256']
    d=json.loads(raw);assert d['parameters']['ready_check']==0 and not d['previous_resource_cuts_reused']
    edges.extend(Edge(**c['edge']) for c in d['cuts'])
    parents.append(dict(name=ref['file'],sha256=ref['sha256']))
edges=deduplicate(edges);oldedges=list(edges)
# The old proof's base graph is a subset of this one. Every former resource
# cut is therefore still implied, regardless of whether memberships expand.
assert set(base)<=set(base+added)
edges=deduplicate(edges+added);cert=certify(nodes,edges,d['certificate']['lower_cycle'])
ratio=Fraction(cert['exact']);pot=cert['potential_scaled'];cycle=[Edge(**e) for e in cert['lower_cycle']]
assert all(pot[e.dst]+ratio.numerator*e.lag>=pot[e.src]+ratio.denominator*e.cycles for e in edges)
assert all(e in set(edges) for e in cycle) and all(e.dst==cycle[(i+1)%len(cycle)].src for i,e in enumerate(cycle))
assert Fraction(sum(e.cycles for e in cycle),sum(e.lag for e in cycle))==ratio
issue=json.loads((p/'issue_resource_bound.json').read_text())
bound=max(cert['cycles'],issue['conditional_mod4_mapping_issue_cycles_at_least'],512)
result=dict(status='Conditional uniform-address ready-result extension; complete bottleneck unproved',
            uniform_ready_cycles=L,uniform_nodes=sorted(uniform),unknown_vector_nodes=sorted(set(r['node'] for r in native['modeled_checks'])-uniform),
            unknown_vector_latency_relaxation=0,added_native_edges=[asdict(e) for e in added],
            base_parameters=zero['parameters'],old_ready_zero_resource_cuts_reused_by_monotonicity=True,
            old_ready61_constraints_reused=False,parents=parents,certificate=cert,
            fresh_resource_closure_under_uniform_latency_performed=False,
            combined_bound_cycles=bound,full_FA_timing_used=False,
            source_sha256={n:sha((p/n).read_bytes()) for n in ['ready_result_summary.json','native_ready_spacing_audit.json','pipeline_cycle_bound.py','extend_uniform_ready_model.py']},
            limitations=['Ready-state uniform-address calibration only; vector/mixed addresses remain uncalibrated.',
                         'Native resource contention and different operating conditions are not proven equivalent.',
                         'Zero-parameter closure fixed point does not imply the strengthened graph is at a fixed point.',
                         'No full FA measurements enter this model.'])
dest=p/'pipeline_uniform_ready_extension.json';assert not dest.exists();dest.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps({k:v for k,v in result.items() if k not in ['parents','certificate','source_sha256']},indent=2))
print('EXACT',cert['exact'],'BOUND',bound,flush=True)
