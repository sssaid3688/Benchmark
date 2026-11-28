"""Continue only the freshly reconstructed ready=0 resource-window graph.

No full-FA observations, previous ready=61 cuts, or new hardware parameters.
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
summary_name = 'pipeline_ready_relaxed_summary.json'
source = json.loads((p / summary_name).read_text())
assert source['parameters']['ready_check'] == 0
assert not source['previous_resource_cuts_reused']
assert not source['full_FA_timing_used']
assert len(source['rounds']) == 2
nodes, edges = build(source['parameters'])
parents = []
for r in source['rounds']:
    raw = (p / r['file']).read_bytes()
    assert sha(raw) == r['sha256']
    d = json.loads(raw)
    assert d['parameters'] == source['parameters']
    assert not d['previous_resource_cuts_reused']
    assert d['all_new_threshold_work_witnesses_verified']
    edges = deduplicate(edges + [Edge(**c['edge']) for c in d['cuts']])
    parents.append(dict(name=r['file'], sha256=r['sha256']))
anchors = d['anchors']
seed = d['certificate']['lower_cycle']
records = []
t0 = time.monotonic()
for round_i in range(3, 7):
    dest = p / f'pipeline_ready_relaxed_round{round_i}.json'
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
    record = dict(status='FRESH READY-RELAXED conditional closure extension', round=round_i,
                  parents=list(parents), parameters=source['parameters'], anchors=anchors,
                  previous_resource_cuts_reused=False, input_edges=len(parent), new_cuts=len(cuts),
                  windows=windows, cuts=proofs, all_new_threshold_work_witnesses_verified=True,
                  certificate=cert, selected_operator_fixed_point=not cuts, full_FA_timing_used=False,
                  full_hardware_bottleneck_proven=False, wall_seconds=time.monotonic()-t0,
                  source_sha256={n:sha((p/n).read_bytes()) for n in
                                 ['extend_ready_relaxed_closure.py', 'pipeline_cycle_bound.py',
                                  'pipeline_energetic_closure.py', 'pipeline_modulo_solver.py']})
    dest.write_text(json.dumps(record, indent=2)+'\n', encoding='utf-8', newline='\n')
    parents.append(dict(name=dest.name, sha256=sha(dest.read_bytes())))
    records.append(dict(file=dest.name, sha256=sha(dest.read_bytes()), new_cuts=len(cuts), recurrence_exact=cert['exact']))
    print('READY_RELAXED_EXTENSION', round_i, 'CUTS', len(cuts), 'EXACT', cert['exact'], flush=True)
    if not cuts:
        break
result = dict(status='Selected resource-window fixed point' if not cuts else 'Bounded extension; fixed point not reached',
              parent_summary=dict(name=summary_name, sha256=sha((p/summary_name).read_bytes())),
              records=records, selected_operator_fixed_point=not cuts,
              selected_graph_exact=cert['exact'], selected_graph_cycles=cert['cycles'],
              full_FA_timing_used=False, new_hardware_parameter=False, full_hardware_bottleneck_proven=False,
              wall_seconds=time.monotonic()-t0)
f = p / 'pipeline_ready_relaxed_extension_summary.json'
assert not f.exists()
f.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8', newline='\n')
print(json.dumps(result, indent=2), flush=True)
