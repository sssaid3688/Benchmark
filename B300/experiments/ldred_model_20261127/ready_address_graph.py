"""Rebuild conditionally calibrated graph, independently of all FA timings."""
from pathlib import Path
from dataclasses import asdict
import hashlib,json
from pipeline_cycle_bound import Edge,build
from extend_pipeline_energetic_closure import deduplicate
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()

def graph():
    validation=json.loads((p/'ready_address38_validation.json').read_text())
    assert validation['conditional_address38_supported'] and validation['all_raw_bytes_verified']
    assert validation['address_result_cycles']==38 and not validation['full_FA_timing_used']
    for n,h in validation['source_sha256'].items():assert sha((p/n).read_bytes())==h
    uniform=json.loads((p/'pipeline_uniform_ready_extension.json').read_text())
    for n,h in uniform['source_sha256'].items():assert sha((p/n).read_bytes())==h
    native=json.loads((p/'native_ready_spacing_audit.json').read_text())
    vector={r['node'] for r in native['modeled_checks'] if r['address_class']=='vector_or_mixed'}
    assert len(vector)==6 and native['all_first_waits_at_least2']
    nodes,base=build(uniform['base_parameters'])
    same,nonzero=build(dict(uniform['base_parameters'],ready_check=38));assert same==nodes
    new=[e for e in nonzero if e not in set(base)]
    assert all(e.reason.startswith('scoreboard_result:SYNCS.PHASECHK') and e.cycles==38 for e in new)
    added=[e for e in new if e.src in vector];assert {e.src for e in added}==vector
    edges=list(base);parents=[]
    for ref in uniform['parents']:
        raw=(p/ref['name']).read_bytes();assert sha(raw)==ref['sha256']
        d=json.loads(raw);assert d['parameters']['ready_check']==0 and not d['previous_resource_cuts_reused']
        edges.extend(Edge(**c['edge']) for c in d['cuts']);parents.append(ref)
    edges=deduplicate(edges+[Edge(**e) for e in uniform['added_native_edges']]+added)
    metadata=dict(base_parameters=uniform['base_parameters'],uniform_nodes=uniform['uniform_nodes'],vector_mixed_nodes=sorted(vector),
                  uniform_ready_cycles=36,vector_mixed_ready_cycles=38,uniform_edges=uniform['added_native_edges'],
                  added_vector_edges=[asdict(e) for e in added],parents=parents,anchors=d['anchors'],
                  old_ready_zero_cuts_retained_by_monotonicity=True,old_ready61_constraints_reused=False,
                  full_FA_timing_used=False,full_hardware_bottleneck_proven=False,
                  source_sha256={n:sha((p/n).read_bytes()) for n in ['ready_address38_validation.json','pipeline_uniform_ready_extension.json',
                                      'native_ready_spacing_audit.json','ready_address_graph.py','pipeline_cycle_bound.py']})
    return nodes,edges,metadata,uniform['certificate']['lower_cycle']
