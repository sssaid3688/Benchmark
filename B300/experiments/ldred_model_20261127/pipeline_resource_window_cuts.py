"""Causal resource-work cuts; no dispatch policy and no measured FA input.

If A precedes each selected job j, and a dependency path guarantees
t(B)>=t(j)+width(j), each job's resource interval lies in [t(A),t(B)].
Non-overlap on one unit-capacity resource therefore proves
t(B)-t(A)>=sum(width(j)). Different resources are never added together.
All membership witnesses use the ORIGINAL graph, not newly inferred cuts.
"""
from pathlib import Path
from collections import defaultdict,deque
from dataclasses import asdict
import hashlib,json,time
from pipeline_cycle_bound import Edge,build,collapse_zero_lag,maximum_cycle_mean
from pipeline_modulo_solver import reservations

def original_expansion(nodes,edges):
    outgoing=defaultdict(list);degree={n:0 for n in nodes}
    for e in edges:
        assert e.lag in (0,1) and e.cycles>=0
        if e.lag==0:outgoing[e.src].append(e.dst);degree[e.dst]+=1
    q=deque(n for n in nodes if degree[n]==0);names=[]
    while q:
        n=q.popleft();names.append(n)
        for b in outgoing[n]:
            degree[b]-=1
            if degree[b]==0:q.append(b)
    assert len(names)==len(nodes)
    m=len(names);index={n:i for i,n in enumerate(names)}
    out=[[] for _ in range(2*m)];incoming=[[] for _ in range(2*m)]
    for k in range(2):
        for e in edges:
            if k+e.lag>1:continue
            a=k*m+index[e.src];b=(k+e.lag)*m+index[e.dst]
            assert a<b,(e,a,b)
            out[a].append((b,e.cycles));incoming[b].append((a,e.cycles))
    return names,out,incoming

def derive(nodes,edges,req_fn):
    names,out_orig,incoming=original_expansion(nodes,edges)
    m=len(names);size=2*m;index={n:i for i,n in enumerate(names)}
    req={i:req_fn(nodes[n]) for i,n in enumerate(names)}
    masks=defaultdict(int)
    for i,rs in req.items():
        assert len({r for r,w in rs})==len(rs)
        for resource,width in rs:
            assert isinstance(width,int) and width>=1
            masks[resource,width]|=(1<<i)|(1<<(i+m))
    max_width=max((w for r,w in masks),default=1)
    anc=[[0]*size for _ in range(max_width+1)]
    for b in range(size):
        anc[0][b]=1<<b
        for a,weight in incoming[b]:
            for depth in range(max_width+1):
                anc[depth][b]|=anc[max(0,depth-weight)][a]
    desc=[0]*size
    for a in range(size-1,-1,-1):
        desc[a]=1<<a
        for b,weight in out_orig[a]:desc[a]|=desc[b]
    boundaries={index[e.dst] for e in edges if e.lag==1}
    # For pruning only, retain all already proven cuts as extra dependencies.
    # Their addition cannot change the original causal reachability relation.
    out=[list(rs) for rs in out_orig];new_edges=[];proofs=[];windows=0
    for a in range(m):
        dist=[-1]*size;dist[a]=0
        for b in range(a,size):
            if dist[b]<0:continue
            eligible=(b<m or b%m in boundaries) and b!=a
            if eligible:
                assert (desc[a]>>b)&1
                windows+=1;totals=defaultdict(int);counts=defaultdict(list)
                for (resource,width),mask in masks.items():
                    count=(desc[a]&anc[width][b]&mask).bit_count()
                    totals[resource]+=width*count
                    counts[resource].append(dict(width=width,count=count))
                resource,work=max(totals.items(),key=lambda x:(x[1],x[0])) if totals else ('none',0)
                if work>dist[b]:
                    lag=b//m;edge=Edge(names[a],names[b%m],lag,work,'causal_resource_window:'+resource)
                    new_edges.append(edge)
                    proofs.append(dict(edge=asdict(edge),resource=resource,work=work,
                                       selected_counts=counts[resource],previous_implied_distance=dist[b],
                                       start_index=a,end_index=b))
                    dist[b]=work
                    # Translation-invariant constraint: also add the layer1
                    # copy of every lag0 cut before that layer is processed.
                    out[a].append((b,work))
                    if lag==0:out[a+m].append((b+m,work))
            for v,weight in out[b]:dist[v]=max(dist[v],dist[b]+weight)
    return new_edges,proofs,dict(names=names,out_orig=out_orig,incoming=incoming,
                                  masks=dict(masks),anc=anc,desc=desc,windows=windows)

def verify_proof(nodes,edges,proof,req_fn):
    """Independent numeric longest-path witness, without threshold bitsets."""
    names,out,incoming=original_expansion(nodes,edges);m=len(names)
    a=names.index(proof['edge']['src']);b=names.index(proof['edge']['dst'])+m*proof['edge']['lag']
    forward=[-1]*(2*m);forward[a]=0;pred={}
    for u in range(a,2*m):
        if forward[u]<0:continue
        for v,w in out[u]:
            if forward[u]+w>forward[v]:forward[v]=forward[u]+w;pred[v]=(u,w)
    reverse=[-1]*(2*m);reverse[b]=0;succ={}
    for v in range(b,-1,-1):
        if reverse[v]<0:continue
        for u,w in incoming[v]:
            if reverse[v]+w>reverse[u]:reverse[u]=reverse[v]+w;succ[u]=(v,w)
    selected=[];total=0
    for j in range(a,b+1):
        if forward[j]<0:continue
        for resource,width in req_fn(nodes[names[j%m]]):
            if resource==proof['resource'] and reverse[j]>=width:
                selected.append(dict(node=names[j%m],iteration=j//m,width=width,
                                     earliest_after_start=forward[j],latest_before_end=reverse[j]))
                total+=width
    assert total==proof['work']==proof['edge']['cycles']
    return selected

def self_test():
    req=lambda x:[('issue',x.get('width',1))] if x.get('work') else []
    ns={'a':{},'x':{'work':True},'y':{'work':True},'b':{}}
    es=[Edge('a','x',0,0,'fork'),Edge('a','y',0,0,'fork'),
        Edge('x','b',0,1,'join'),Edge('y','b',0,1,'join'),Edge('b','a',1,0,'repeat')]
    cs,ps,_=derive(ns,es,req)
    assert any(e.src=='a' and e.dst=='b' and e.cycles==2 for e in cs)
    for proof in ps:verify_proof(ns,es,proof,req)
    bs,compressed=collapse_zero_lag(ns,es+cs)
    assert maximum_cycle_mean(bs,compressed)[0]==2
    # Different resources can overlap: their capacities must not be summed.
    split=lambda x:[(x['resource'],1)] if 'resource' in x else []
    separate={'a':{},'x':{'resource':'p'},'y':{'resource':'q'},'b':{}}
    cs,ps,_=derive(separate,es,split)
    bs,compressed=collapse_zero_lag(separate,es+cs)
    assert maximum_cycle_mean(bs,compressed)[0]==1
    # A job with width4 need not complete before a join only1 cycle later.
    wide={'a':{},'x':{'work':True,'width':4},'b':{}}
    short=[Edge('a','x',0,0,'start'),Edge('x','b',0,1,'early'),Edge('b','a',1,0,'repeat')]
    cs,ps,_=derive(wide,short,req)
    assert not any(e.lag==0 and e.cycles>1 for e in cs)
    for proof in ps:verify_proof(wide,short,proof,req)
    # The two-layer expansion may select distinct iterations, never count a
    # single instruction twice as two resources on the same capacity.
    assert all(p['work']==sum(r['width']*r['count'] for r in p['selected_counts']) for p in ps)

def run():
    self_test();p=Path(__file__).resolve().parent;t0=time.monotonic()
    params=json.loads((p/'pipeline_cycle_ex2_result.json').read_text())['parameters']
    nodes,edges=build(params)
    req=lambda x:[] if x['role']=='tc' else [('issue',1)]+reservations(x['asm'],True)
    cuts,proofs,aux=derive(nodes,edges,req)
    print('CAUSAL_WINDOWS_DERIVED',aux['windows'],'CUTS',len(cuts),flush=True)
    boundaries,compressed=collapse_zero_lag(nodes,edges+cuts)
    period,certificate=maximum_cycle_mean(boundaries,compressed)
    full=[e for c in certificate for e in c['path']]
    lookup={(r['edge']['src'],r['edge']['dst'],r['edge']['lag'],r['edge']['cycles']):r for r in proofs}
    critical=[]
    for e in full:
        if e.reason.startswith('causal_resource_window:'):
            proof=lookup[e.src,e.dst,e.lag,e.cycles]
            critical.append(dict(proof=proof,selected_jobs=verify_proof(nodes,edges,proof,req)))
    result=dict(status='CONDITIONAL causal resource-work recurrence bound; model completeness unproved',
                parameters=params,nodes=len(nodes),original_edges=len(edges),new_cuts=len(cuts),
                windows_considered=aux['windows'],boundaries=len(boundaries),
                recurrence_cycles=float(period),recurrence_exact=str(period),
                certificate_total_cycles=sum(e.cycles for e in full),
                certificate_iteration_distance=sum(e.lag for e in full),
                certificate_path=[asdict(e) for e in full],critical_resource_cut_witnesses=critical,
                cuts=proofs,self_tests='PASS fork capacity, independent resources, insufficient endpoint slack, iteration labels',
                full_FA_timing_used=False,dispatch_policy_assumed=False,period_one_assumed=False,
                memberships_derived_from_original_graph=True,wall_seconds=time.monotonic()-t0,
                limits=['Conditional native steady path, mod4 SMSP mapping and independent latency/resource assumptions remain',
                        'Two-layer causal windows; cross-iteration endpoints restricted to existing feedback destinations',
                        'Different resource demands are maximized, never summed',
                        'Unknown RF/cache/forwarding/queue/peer effects remain optimistic',
                        'A lower bound does not prove the actual greatest bottleneck or tightness'])
    f=p/'pipeline_resource_window_cuts.json';assert not f.exists()
    f.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ('certificate_path','critical_resource_cut_witnesses','cuts')},indent=2),flush=True)

if __name__=='__main__':run()
