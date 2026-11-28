"""Rebuild from original SASS with uncalibrated ready-check delay relaxed to0.

No previous resource CUT is reused: those cuts depended on61 and are invalid
under relaxed parameters. Only the previously selected anchor NAMES are reused.
All new memberships, weights, exact cycles, and potentials are recomputed.
"""
from pathlib import Path
from dataclasses import asdict
from fractions import Fraction
from collections import defaultdict
import hashlib,json,time
import numpy as np
from pipeline_cycle_bound import build,Edge
from pipeline_energetic_closure import derive_round,expand_general
from pipeline_energetic_windows import forward,reverse
from pipeline_modulo_solver import reservations
from extend_pipeline_energetic_closure import deduplicate,certify
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
old=json.loads((p/'pipeline_energetic_structural.json').read_text());params=dict(old['parameters']);assert params['ready_check']==61
params['ready_check']=0;nodes,edges=build(params);initial_edges=list(edges)
seed=[asdict(e) for e in edges if e.src.startswith('mma:') and e.dst.startswith('mma:') and e.reason in ('encoded_issue_delay','forward_uniform_taken_branch')]
assert all(e['dst']==seed[(i+1)%len(seed)]['src'] for i,e in enumerate(seed))
anchors=old['anchors'];assert set(anchors)<=set(nodes);rounds=[];t0=time.monotonic()
for round_i in [1,2]:
    dest=p/f'pipeline_ready_relaxed_round{round_i}.json';assert not dest.exists()
    parent=list(edges);cuts,proofs,windows=derive_round(nodes,parent,anchors)
    names,index,out,incoming=expand_general(nodes,parent);m=len(names)
    resource_indices=defaultdict(list)
    for j,n in enumerate(names):
        req=[] if nodes[n]['role']=='tc' else [('issue',1)]+reservations(nodes[n]['asm'],True)
        for resource,width in req:
            for k in range(3):resource_indices[resource].append((j+k*m,width))
    prepared={r:(np.array([j for j,w in xs]),np.array([w for j,w in xs])) for r,xs in resource_indices.items()}
    fcache={};rcache={}
    for proof in proofs:
        e=proof['edge'];a=index[e['src']];b=index[e['dst']]+m*e['lag']
        if a not in fcache:fcache[a]=np.array(forward(out,a))
        if b not in rcache:rcache[b]=np.array(reverse(incoming,b))
        fd=fcache[a];rd=rcache[b];js,ws=prepared[proof['resource']]
        selected=(fd[js]>=proof['release_threshold'])&(rd[js]-ws>=proof['completion_margin_threshold'])&(fd[js]>=0)&(rd[js]>=0)
        assert int(ws[selected].sum())==proof['work'] and int(selected.sum())==proof['jobs']
        assert proof['work']+proof['release_threshold']+proof['completion_margin_threshold']==e['cycles']
        assert int(fd[b])==proof['previous_graph_path_cycles']
    edges=deduplicate(parent+cuts);cert=certify(nodes,edges,seed);seed=cert['lower_cycle']
    ratio=Fraction(cert['exact']);pot=cert['potential_scaled']
    assert all(pot[e.dst]+ratio.numerator*e.lag>=pot[e.src]+ratio.denominator*e.cycles for e in edges)
    cycle=[Edge(**e) for e in cert['lower_cycle']];assert all(e in set(edges) for e in cycle)
    assert Fraction(sum(e.cycles for e in cycle),sum(e.lag for e in cycle))==ratio
    record=dict(status='FRESH READY-RELAXED conditional proof',round=round_i,parameters=params,anchors=anchors,
                previous_resource_cuts_reused=False,input_edges=len(parent),new_cuts=len(cuts),windows=windows,cuts=proofs,
                all_new_threshold_work_witnesses_verified=True,certificate=cert,
                selected_operator_fixed_point=not cuts,full_FA_timing_used=False,
                source_sha256={'pipeline_cycle_bound.py':sha((p/'pipeline_cycle_bound.py').read_bytes()),
                               'anchor_names_only_from':sha((p/'pipeline_energetic_structural.json').read_bytes())})
    dest.write_text(json.dumps(record,indent=2)+'\n',encoding='utf-8',newline='\n')
    rounds.append(dict(file=dest.name,sha256=sha(dest.read_bytes()),cuts=len(cuts),recurrence_exact=cert['exact']))
    print('READY_RELAXED_ROUND',round_i,len(cuts),cert['exact'],flush=True)
    if not cuts:break
issue=json.loads((p/'issue_resource_bound.json').read_text());bound=max(cert['cycles'],issue['conditional_mod4_mapping_issue_cycles_at_least'],512)
summary=dict(status='CURRENT conditional bound with unknown ready-check delay relaxed to0; complete bottleneck unproved',
             parameters=params,rounds=rounds,original_edges=len(initial_edges),ready_check_parameter_accepted=False,
             withdrawn_ready_check_cycles=61,prospective38_model_accepted=False,
             selected_graph_exact=cert['exact'],selected_graph_cycles=cert['cycles'],
             selected_operator_fixed_point=not cuts,issue_work_cycles=issue['conditional_mod4_mapping_issue_cycles_at_least'],
             combined_bound_cycles=bound,tensor_service_cycles=512,full_FA_timing_used=False,
             previous_resource_cuts_reused=False,wall_seconds=time.monotonic()-t0,
             limitations=['Ready-check0 is an optimistic relaxation, not a measured zero-latency instruction.',
                          'No results whose proof requires61 are included in the combined bound.',
                          'Unknown arbitration/RF/queue/TMA completion costs remain omitted.',
                          'Selected recurrence potential is not a fully schedulable hardware timeline.'])
(p/'pipeline_ready_relaxed_summary.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps(summary,indent=2),flush=True)
