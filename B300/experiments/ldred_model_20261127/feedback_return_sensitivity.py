"""Prospective handoff sensitivity of the frozen graph, not latency inference.

All grid points are declared here before calculation. No measured FA file is
read; no parameter is selected to reproduce performance. Existing resource
cuts remain valid when zero-weight return edges are strengthened.
"""
from pathlib import Path
from dataclasses import asdict
from fractions import Fraction
import hashlib,json,time
from pipeline_cycle_bound import Edge,build
from extend_pipeline_energetic_closure import deduplicate,certify
p=Path(__file__).resolve().parent
last=json.loads((p/'pipeline_energetic_closure_round3.json').read_text())
nodes,edges=build(last['parameters']);original=list(edges)
for record in last['parents']:
    raw=(p/record['name']).read_bytes();assert hashlib.sha256(raw).hexdigest()==record['sha256']
    edges.extend(Edge(**r['edge']) for r in json.loads(raw)['cuts'])
edges=deduplicate(edges)
reason_p='P_k_ready_for_PV_k_in_mma_loop_k_plus_1';reason_o='single_O_buffer_returned'
targets=[e for e in original if e.reason in (reason_p,reason_o)]
assert sum(e.reason==reason_p for e in targets)==2 and sum(e.reason==reason_o for e in targets)==1
grid=[0,16,32,64,128,256,512,1024]
rows=[];t0=time.monotonic()
for mode in ['P_only','O_only','P_and_O']:
    previous=last['certificate']['lower_cycle']
    for assumed in grid:
        changed=list(edges)
        for e in targets:
            active=(e.reason==reason_p and mode!='O_only') or (e.reason==reason_o and mode!='P_only')
            if active:
                assert e.cycles==0
                changed.append(Edge(e.src,e.dst,e.lag,assumed,'hypothetical_return:'+e.reason))
        changed=deduplicate(changed)
        c=certify(nodes,changed,previous);previous=c['lower_cycle']
        ratio=Fraction(c['exact']);pot=c['potential_scaled'];assert c['weight_scale']==ratio.denominator
        assert all(pot[e.dst]+ratio.numerator*e.lag>=pot[e.src]+ratio.denominator*e.cycles for e in changed)
        cycle=[Edge(**e) for e in c['lower_cycle']];edge_set=set(changed)
        assert all(e in edge_set for e in cycle) and all(e.dst==cycle[(i+1)%len(cycle)].src for i,e in enumerate(cycle))
        assert Fraction(sum(e.cycles for e in cycle),sum(e.lag for e in cycle))==ratio
        if not assumed:assert c['exact']==last['certificate']['exact']
        rows.append(dict(mode=mode,assumed_return_cycles=assumed,conditional_cycles_exact=c['exact'],
                         conditional_cycles=c['cycles'],certificate=c))
        print('RETURN_SENSITIVITY',mode,assumed,c['exact'],flush=True)
result=dict(status='PASS exact graph sensitivity only; all hypothetical values remain unmeasured',
            assumed_grid_cycles=grid,rows=rows,full_FA_timing_used=False,new_FA_parameters=[],
            new_resource_closure_performed=False,GPU_launched=False,
            limitations=['These are hypothetical one-way return costs, not the measured roundtrip totals.',
                         'The graph includes previously proved resource cuts; no new closure is derived for changed parameters.',
                         'Each ratio is exact only for its specified relaxed graph, not the actual hardware optimum.',
                         'No value is chosen to match complete FA runtime or cycles.'],wall_seconds=time.monotonic()-t0)
f=p/'feedback_return_sensitivity.json';assert not f.exists()
f.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
