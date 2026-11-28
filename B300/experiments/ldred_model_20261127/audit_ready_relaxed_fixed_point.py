"""Independent suffix-histogram verification of ready=0 closure exhaustion.

Does not call the closure's strongest_corner algorithm. All release/completion
threshold pairs are evaluated by weighted two-dimensional suffix sums.
"""
from pathlib import Path
from collections import Counter
from fractions import Fraction
import hashlib
import json
import random
import time
import numpy as np
from pipeline_cycle_bound import Edge, build
from pipeline_modulo_solver import reservations
from pipeline_energetic_closure import expand_general
from pipeline_energetic_windows import forward, reverse
from extend_pipeline_energetic_closure import deduplicate
from audit_closure_fixed_point import dense_max

rng = random.Random(94018)
for trial in range(100):
    r = np.array([rng.randrange(12) for _ in range(1+trial%12)])
    s = np.array([rng.randrange(-4,15) for _ in r])
    w = np.array([rng.randrange(1,5) for _ in r])
    brute = max(int(a+b+w[(r>=a)&(s>=b)].sum())
                for a in set(r) for b in set(s) if np.any((r>=a)&(s>=b)))
    assert dense_max(r,s,w) == brute
p = Path(__file__).resolve().parent
t0 = time.monotonic()
sha = lambda b: hashlib.sha256(b).hexdigest()
summary = json.loads((p/'pipeline_ready_relaxed_extension_summary.json').read_text())
assert summary['selected_operator_fixed_point']
ref = summary['records'][-1]
raw = (p/ref['file']).read_bytes()
assert sha(raw) == ref['sha256']
last = json.loads(raw)
assert last['new_cuts'] == 0 and not last['cuts']
assert last['parameters']['ready_check'] == 0
assert not last['previous_resource_cuts_reused']
nodes, edges = build(last['parameters'])
for r in last['parents']:
    raw = (p/r['name']).read_bytes()
    assert sha(raw) == r['sha256']
    d = json.loads(raw)
    assert d['parameters'] == last['parameters']
    assert not d['previous_resource_cuts_reused']
    edges.extend(Edge(**c['edge']) for c in d['cuts'])
edges = deduplicate(edges)
assert len(edges) == last['input_edges']
names, index, out, incoming = expand_general(nodes, edges)
m = len(names)
widths = {}
for i,n in enumerate(names):
    req = [] if nodes[n]['role'] == 'tc' else [('issue',1)] + reservations(nodes[n]['asm'],True)
    for resource,width in req:
        if resource not in widths:
            widths[resource] = np.zeros(3*m, dtype=np.int64)
        widths[resource][i::m] = width
ends = sorted(k*m+index[n] for k in range(3) for n in last['anchors'])
rev = {b:np.array(reverse(incoming,b), dtype=np.int64) for b in ends}
counts, windows, maximum_excess = Counter(), 0, None
digest = hashlib.sha256()
for ai,name in enumerate(last['anchors']):
    a = index[name]
    d = np.array(forward(out,a), dtype=np.int64)
    for b in ends:
        if a == b or d[b] < 0:
            continue
        windows += 1
        reachable = (d>=0) & (rev[b]>=0)
        for resource,w in widths.items():
            mask = reachable & (w>0)
            bound = dense_max(d[mask], rev[b][mask]-w[mask], w[mask])
            if bound is None:
                continue
            counts[resource] += 1
            excess = bound-int(d[b])
            assert excess <= 0, (name,names[b%m],b//m,resource,bound,int(d[b]))
            maximum_excess = excess if maximum_excess is None else max(maximum_excess,excess)
            digest.update(f'{name}|{names[b%m]}|{b//m}|{resource}|{bound}|{int(d[b])}\n'.encode())
    if (ai+1)%10 == 0:
        print('READY_RELAXED_INDEPENDENT_ANCHORS',ai+1,'OF',len(last['anchors']),flush=True)
assert windows == last['windows']
cert = last['certificate']
ratio, pot = Fraction(cert['exact']), cert['potential_scaled']
assert cert['weight_scale'] == ratio.denominator and set(pot) == set(nodes)
assert all(pot[e.dst]+ratio.numerator*e.lag >= pot[e.src]+ratio.denominator*e.cycles for e in edges)
cycle = [Edge(**e) for e in cert['lower_cycle']]
es = set(edges)
assert all(e in es for e in cycle)
assert all(e.dst == cycle[(i+1)%len(cycle)].src for i,e in enumerate(cycle))
assert Fraction(sum(e.cycles for e in cycle),sum(e.lag for e in cycle)) == ratio
result = dict(status='PASS independent ready-relaxed dense-threshold fixed-point and exact recurrence verification',
              source=dict(name=ref['file'], sha256=ref['sha256']), parameters=last['parameters'],
              anchors=len(last['anchors']), layers=3, windows_verified=windows,
              resource_windows_verified=dict(counts), maximum_excess_cycles=maximum_excess,
              verification_sha256=digest.hexdigest(), selected_operator_fixed_point=True,
              conditional_recurrence_exact=str(ratio), conditional_recurrence_cycles=float(ratio),
              full_FA_timing_used=False, new_hardware_parameter=False, full_hardware_bottleneck_proven=False,
              self_tests='PASS 100 randomized exhaustive threshold comparisons',
              wall_seconds=time.monotonic()-t0,
              source_sha256={n:sha((p/n).read_bytes()) for n in
                             ['audit_ready_relaxed_fixed_point.py','audit_closure_fixed_point.py']})
dest = p/'pipeline_ready_relaxed_fixed_point_audit.json'
assert not dest.exists()
dest.write_text(json.dumps(result, indent=2)+'\n', encoding='utf-8', newline='\n')
print(json.dumps(result, indent=2), flush=True)
