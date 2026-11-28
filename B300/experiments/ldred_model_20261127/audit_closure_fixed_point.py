"""Independent dense-histogram check of every selected closure window.

No strongest_corner implementation is imported. Weighted 2D suffix sums
enumerate every release/completion threshold corner simultaneously.
"""
from pathlib import Path
from collections import Counter
from fractions import Fraction
import hashlib,json,random,time
import numpy as np
from pipeline_cycle_bound import Edge,build
from pipeline_modulo_solver import reservations
from pipeline_energetic_closure import expand_general
from pipeline_energetic_windows import forward,reverse
from extend_pipeline_energetic_closure import deduplicate

def dense_max(r,s,w):
    if not len(w):return None
    rs,ri=np.unique(r,return_inverse=True);ss,si=np.unique(s,return_inverse=True)
    h=np.zeros((len(rs),len(ss)),dtype=np.int64);np.add.at(h,(ri,si),w)
    total=h[::-1,::-1].cumsum(axis=0).cumsum(axis=1)[::-1,::-1]
    values=rs[:,None]+ss[None,:]+total;values[total==0]=np.iinfo(np.int64).min
    return int(values.max())

def run():
    rng=random.Random(94017)
    for trial in range(100):
        r=np.array([rng.randrange(12) for _ in range(1+trial%12)])
        s=np.array([rng.randrange(-4,15) for _ in r]);w=np.array([rng.randrange(1,5) for _ in r])
        brute=max(int(a+b+w[(r>=a)&(s>=b)].sum()) for a in set(r) for b in set(s) if np.any((r>=a)&(s>=b)))
        assert dense_max(r,s,w)==brute
    p=Path(__file__).resolve().parent;t0=time.monotonic();sha=lambda b:hashlib.sha256(b).hexdigest()
    summary=json.loads((p/'pipeline_closure_extension_summary.json').read_text());assert summary['selected_window_operator_fixed_point']
    assert len(summary['records'])==1 and summary['records'][0]['file']=='pipeline_energetic_closure_round3.json'
    f=p/summary['records'][0]['file'];last=json.loads(f.read_text());assert sha(f.read_bytes())==summary['records'][0]['sha256']
    assert last['new_cuts']==0 and not last['cuts'];ds=[]
    for r in last['parents']:
        b=(p/r['name']).read_bytes();assert sha(b)==r['sha256'];ds.append(json.loads(b))
    first=ds[0];nodes,edges=build(first['parameters'])
    for x in ds:edges.extend(Edge(**r['edge']) for r in x['cuts'])
    edges=deduplicate(edges);assert len(edges)==last['input_edges']
    names,index,out,incoming=expand_general(nodes,edges);m=len(names);widths={}
    for i,n in enumerate(names):
        req=[] if nodes[n]['role']=='tc' else [('issue',1)]+reservations(nodes[n]['asm'],True)
        for resource,width in req:
            if resource not in widths:widths[resource]=np.zeros(3*m,dtype=np.int64)
            widths[resource][i::m]=width
    ends=sorted(k*m+index[n] for k in range(3) for n in first['anchors'])
    rev={b:np.array(reverse(incoming,b),dtype=np.int64) for b in ends}
    counts=Counter();windows=0;maximum_excess=None;digest=hashlib.sha256()
    for ai,name in enumerate(first['anchors']):
        a=index[name];d=np.array(forward(out,a),dtype=np.int64)
        for b in ends:
            if a==b or d[b]<0:continue
            windows+=1;reachable=(d>=0)&(rev[b]>=0)
            for resource,w in widths.items():
                mask=reachable&(w>0);bound=dense_max(d[mask],rev[b][mask]-w[mask],w[mask])
                if bound is None:continue
                counts[resource]+=1;excess=bound-int(d[b]);assert excess<=0,(name,names[b%m],b//m,resource,bound,int(d[b]))
                maximum_excess=excess if maximum_excess is None else max(maximum_excess,excess)
                digest.update(f'{name}|{names[b%m]}|{b//m}|{resource}|{bound}|{int(d[b])}\n'.encode())
        if (ai+1)%10==0:print('INDEPENDENT_FIXED_POINT_ANCHORS',ai+1,'OF',len(first['anchors']),flush=True)
    assert windows==last['windows_considered']
    cert=last['certificate'];ratio=Fraction(cert['exact']);pot=cert['potential_scaled']
    assert cert['weight_scale']==ratio.denominator and set(pot)==set(nodes)
    assert all(pot[e.dst]+ratio.numerator*e.lag>=pot[e.src]+ratio.denominator*e.cycles for e in edges)
    cycle=[Edge(**e) for e in cert['lower_cycle']];es=set(edges)
    assert all(e in es for e in cycle) and all(e.dst==cycle[(i+1)%len(cycle)].src for i,e in enumerate(cycle))
    assert Fraction(sum(e.cycles for e in cycle),sum(e.lag for e in cycle))==ratio
    result=dict(status='PASS independent dense-threshold fixed-point and exact recurrence verification',
                source=dict(name=f.name,sha256=sha(f.read_bytes())),anchors=len(first['anchors']),layers=3,
                windows_verified=windows,resource_windows_verified=dict(counts),maximum_excess_cycles=maximum_excess,
                verification_sha256=digest.hexdigest(),selected_window_operator_fixed_point=True,
                conditional_recurrence_exact=str(ratio),conditional_recurrence_cycles=float(ratio),
                full_FA_timing_used=False,new_hardware_parameter=False,full_hardware_bottleneck_proven=False,
                self_tests='PASS 100 randomized exhaustive threshold comparisons',wall_seconds=time.monotonic()-t0)
    dest=p/'pipeline_closure_fixed_point_audit.json';assert not dest.exists();dest.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2),flush=True)

if __name__=='__main__':run()
