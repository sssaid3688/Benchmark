"""Close the graph with scoped uniform36 and vector/mixed38 ready results.

No full-FA observations or previous ready=61 cuts. Independent parameters only.
Every nonempty round verifies threshold membership against its frozen parent.
"""
from pathlib import Path
from dataclasses import asdict
from fractions import Fraction
from collections import defaultdict
import hashlib
import json
import time
import numpy as np
from pipeline_cycle_bound import build, Edge
from pipeline_energetic_closure import derive_round, expand_general
from pipeline_energetic_windows import forward, reverse
from pipeline_modulo_solver import reservations
from extend_pipeline_energetic_closure import deduplicate, certify

p = Path(__file__).resolve().parent
sha = lambda b: hashlib.sha256(b).hexdigest()
from ready_address_graph import graph
nodes,edges,metadata,seed=graph()
parents=[]
anchors=metadata['anchors']
initial=certify(nodes,edges,seed)
seed=initial['lower_cycle']
records = []
t0 = time.monotonic()
for round_i in range(1, 7):
    dest = p / f'pipeline_address_ready_round{round_i}.json'
    assert not dest.exists()
    parent = list(edges)
    cuts, proofs, windows = derive_round(nodes, parent, anchors)
    if proofs:
        names, index, out, incoming = expand_general(nodes, parent)
        m = len(names)
        resources = defaultdict(list)
        for j, n in enumerate(names):
            req = [] if nodes[n]['role'] == 'tc' else [('issue', 1)] + reservations(nodes[n]['asm'], True)
            for resource, width in req:
                for k in range(3):
                    resources[resource].append((j + k*m, width))
        prepared = {r:(np.array([j for j,w in xs]), np.array([w for j,w in xs])) for r,xs in resources.items()}
        fcache, rcache = {}, {}
        for proof in proofs:
            e = proof['edge']
            a, b = index[e['src']], index[e['dst']] + m*e['lag']
            if a not in fcache:
                fcache[a] = np.array(forward(out, a))
            if b not in rcache:
                rcache[b] = np.array(reverse(incoming, b))
            fd, rd = fcache[a], rcache[b]
            js, ws = prepared[proof['resource']]
            selected = ((fd[js] >= proof['release_threshold']) &
                        (rd[js]-ws >= proof['completion_margin_threshold']) &
                        (fd[js] >= 0) & (rd[js] >= 0))
            assert int(ws[selected].sum()) == proof['work']
            assert int(selected.sum()) == proof['jobs']
            assert proof['work'] + proof['release_threshold'] + proof['completion_margin_threshold'] == e['cycles']
            assert int(fd[b]) == proof['previous_graph_path_cycles']
    edges = deduplicate(parent + cuts)
    cert = certify(nodes, edges, seed)
    seed = cert['lower_cycle']
    ratio, pot = Fraction(cert['exact']), cert['potential_scaled']
    assert all(pot[e.dst] + ratio.numerator*e.lag >= pot[e.src] + ratio.denominator*e.cycles for e in edges)
    cycle = [Edge(**e) for e in seed]
    edge_set = set(edges)
    assert all(e in edge_set for e in cycle)
    assert all(e.dst == cycle[(i+1) % len(cycle)].src for i,e in enumerate(cycle))
    assert Fraction(sum(e.cycles for e in cycle), sum(e.lag for e in cycle)) == ratio
    record = dict(status='FRESH ADDRESS-READY conditional closure', round=round_i,
                  parents=list(parents), metadata=metadata, anchors=anchors,
                  old_zero_cuts_retained_by_monotonicity=True, old61_cuts_reused=False, input_edges=len(parent), new_cuts=len(cuts),
                  windows=windows, cuts=proofs, all_new_threshold_work_witnesses_verified=True,
                  certificate=cert, selected_operator_fixed_point=not cuts, full_FA_timing_used=False,
                  full_hardware_bottleneck_proven=False, wall_seconds=time.monotonic()-t0,
                  source_sha256={n:sha((p/n).read_bytes()) for n in
                                 ['extend_address_ready_closure.py', 'pipeline_cycle_bound.py',
                                  'pipeline_energetic_closure.py', 'pipeline_modulo_solver.py']})
    dest.write_text(json.dumps(record, indent=2)+'\n', encoding='utf-8', newline='\n')
    parents.append(dict(name=dest.name, sha256=sha(dest.read_bytes())))
    records.append(dict(file=dest.name, sha256=sha(dest.read_bytes()), new_cuts=len(cuts), recurrence_exact=cert['exact']))
    print('ADDRESS_READY_EXTENSION', round_i, 'CUTS', len(cuts), 'EXACT', cert['exact'], flush=True)
    if not cuts:
        break
result = dict(status='Selected resource-window fixed point' if not cuts else 'Bounded extension; fixed point not reached',
              base_graph=metadata,initial_certificate=initial,
              records=records, selected_operator_fixed_point=not cuts,
              selected_graph_exact=cert['exact'], selected_graph_cycles=cert['cycles'],
              full_FA_timing_used=False, parameter_adoption=dict(uniform=36,vector_mixed=38), full_hardware_bottleneck_proven=False,
              wall_seconds=time.monotonic()-t0)
f = p / 'pipeline_address_ready_closure_summary.json'
assert not f.exists()
f.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8', newline='\n')
print(json.dumps(result, indent=2), flush=True)
