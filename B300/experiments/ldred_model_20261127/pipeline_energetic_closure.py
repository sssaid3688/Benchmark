"""Two bounded rounds of resource-window closure, with auditable induction.

Each round derives all new constraints from the fully frozen PREVIOUS round.
No same-round recursive membership, no dispatch policy, no measured FA input.
"""
from pathlib import Path
from collections import defaultdict
from dataclasses import asdict
from fractions import Fraction
import hashlib,json,time
import numpy as np
from pipeline_cycle_bound import Edge,build
from pipeline_modulo_solver import reservations
from pipeline_resource_window_cuts import original_expansion
from pipeline_energetic_windows import forward,reverse,strongest_corner,period_check

def expand_general(nodes,edges,layers=3):
    names,_,_=original_expansion(nodes,[e for e in edges if e.lag<=1])
    m=len(names);index={n:i for i,n in enumerate(names)}
    out=[[] for _ in range(m*layers)];incoming=[[] for _ in out]
    for k in range(layers):
        for e in edges:
            assert e.lag>=0 and e.cycles>=0
            if k+e.lag>=layers:continue
            a=k*m+index[e.src];b=(k+e.lag)*m+index[e.dst];assert a<b
            out[a].append((b,e.cycles));incoming[b].append((a,e.cycles))
    return names,index,out,incoming

def derive_round(nodes,edges,anchors):
    names,index,out,incoming=expand_general(nodes,edges);m=len(names)
    widths={}
    for i,n in enumerate(names):
        req=[] if nodes[n]['role']=='tc' else [('issue',1)]+reservations(nodes[n]['asm'],True)
        for resource,width in req:
            if resource not in widths:widths[resource]=np.zeros(m*3,dtype=np.int64)
            widths[resource][i::m]=width
    ends=sorted(k*m+index[n] for k in range(3) for n in anchors)
    rev={b:np.array(reverse(incoming,b),dtype=np.int64) for b in ends}
    cuts=[];proofs=[];windows=0
    for ai,name in enumerate(anchors):
        a=index[name];d=np.array(forward(out,a),dtype=np.int64)
        for b in ends:
            if d[b]<0 or a==b:continue
            windows+=1;candidates=[];reachable=(d>=0)&(rev[b]>=0)
            for resource,w in widths.items():
                js=np.flatnonzero(reachable&(w>0))
                jobs=[(int(d[j]),int(rev[b][j]-w[j]),int(w[j]),int(j)) for j in js]
                corner=strongest_corner(jobs)
                if corner:candidates.append(dict(corner,resource=resource))
            if not candidates:continue
            best=max(candidates,key=lambda x:(x['cycles'],x['resource']))
            if best['cycles']<=int(d[b]):continue
            e=Edge(name,names[b%m],b//m,best['cycles'],'energetic_closure:'+best['resource'])
            cuts.append(e);proofs.append(dict(edge=asdict(e),previous_graph_path_cycles=int(d[b]),**best))
        if (ai+1)%10==0:print('CLOSURE_ANCHORS',ai+1,'OF',len(anchors),'CUTS',len(cuts),flush=True)
    return cuts,proofs,windows

def exact_recurrence(nodes,edges):
    # Policy-free cycle-ratio improvement, exact rational arithmetic each step.
    ratio=Fraction(0);witness=None;checks=[]
    for attempt in range(100):
        scale=ratio.denominator
        scaled=[Edge(e.src,e.dst,e.lag,e.cycles*scale,e.reason) for e in edges]
        check=period_check(nodes,scaled,ratio.numerator)
        checks.append(dict(period=str(ratio),feasible_potential=check['feasible_potential']))
        if check['feasible_potential']:
            assert witness is not None
            return dict(exact=str(ratio),cycles=float(ratio),weight_scale=scale,
                        lower_cycle=witness,potential_scaled=check['potential'],checks=checks)
        witness=[dict(e,cycles=e['cycles']//scale) for e in check['cycle']]
        assert all(e['cycles']%scale==0 for e in check['cycle'])
        updated=Fraction(sum(e['cycles'] for e in witness),sum(e['lag'] for e in witness))
        assert updated>ratio;ratio=updated
    raise AssertionError('No exact certificate after bounded cycle-ratio steps')

def run():
    p=Path(__file__).resolve().parent;t0=time.monotonic()
    source=p/'pipeline_energetic_structural.json';d=json.loads(source.read_text())
    nodes,base=build(d['parameters']);edges=base+[Edge(**r['edge']) for r in d['cuts']]
    parents=[dict(name=source.name,sha256=hashlib.sha256(source.read_bytes()).hexdigest())]
    for round_i in range(1,3):
        f=p/f'pipeline_energetic_closure_round{round_i}.json';assert not f.exists()
        cuts,proofs,windows=derive_round(nodes,edges,d['anchors'])
        combined=edges+cuts;certificate=exact_recurrence(nodes,combined)
        result=dict(status='CONDITIONAL inductively valid resource-window recurrence; full hardware feasibility unproved',
                    round=round_i,parents=list(parents),parameters=d['parameters'],anchors=d['anchors'],
                    layers=3,input_edges=len(edges),new_cuts=len(cuts),windows_considered=windows,
                    cuts=proofs,certificate=certificate,full_FA_timing_used=False,dispatch_policy_assumed=False,
                    period_one_assumed=False,all_memberships_use_frozen_previous_graph=True,
                    wall_seconds=time.monotonic()-t0)
        f.write_text(json.dumps(result,indent=2)+'\n')
        print('CLOSURE_ROUND_COMPLETE',round_i,'EXACT',certificate['exact'],'CUTS',len(cuts),flush=True)
        parents.append(dict(name=f.name,sha256=hashlib.sha256(f.read_bytes()).hexdigest()))
        # Keep the strongest edge per directed pair/iteration distance for the
        # next round; removed weaker edges remain implied and in raw records.
        strongest={}
        for e in combined:
            key=e.src,e.dst,e.lag
            if key not in strongest or e.cycles>strongest[key].cycles:strongest[key]=e
        edges=list(strongest.values())

if __name__=='__main__':run()
