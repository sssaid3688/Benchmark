"""Causal interval-work bounds with mandatory release and completion margins.

For one resource, select jobs with t(j)>=t(A)+r and
t(j)+w(j)<=t(B)-s. Capacity1 proves t(B)-t(A)>=r+s+sum(w).
Negative completion margin s is allowed and explicitly retained. All releases
and margins are derived from the original dependency graph, never FA timing.
"""
from pathlib import Path
from collections import defaultdict,Counter
from dataclasses import asdict
from fractions import Fraction
import argparse,json,random,time
import numpy as np
from pipeline_cycle_bound import Edge,build,collapse_zero_lag
from pipeline_modulo_solver import reservations
from pipeline_resource_window_cuts import original_expansion

def strongest_corner(jobs):
    # jobs: (release, completion_margin, width, expanded_node_index).
    if not jobs:return None
    ss=sorted({s for r,s,w,j in jobs});where={s:i for i,s in enumerate(ss)}
    values=np.array(ss,dtype=np.int64);hi=-1;best=None
    groups=defaultdict(list)
    for r,s,w,j in jobs:groups[r].append((s,w,j))
    for r in sorted(groups,reverse=True):
        for s,w,j in groups[r]:
            i=where[s];values[:i+1]+=w;hi=max(hi,i)
        at=int(np.argmax(values[:hi+1]));bound=r+int(values[at])
        if best is None or bound>best['cycles']:
            best=dict(cycles=bound,release_threshold=r,completion_margin_threshold=ss[at])
    selected=[j for j in jobs if j[0]>=best['release_threshold'] and j[1]>=best['completion_margin_threshold']]
    best['work']=sum(j[2] for j in selected);best['jobs']=len(selected)
    assert best['jobs'] and best['cycles']==best['release_threshold']+best['completion_margin_threshold']+best['work']
    return best

def expand(nodes,edges,layers):
    names,_,_=original_expansion(nodes,edges);m=len(names);index={n:i for i,n in enumerate(names)}
    out=[[] for _ in range(m*layers)];incoming=[[] for _ in out]
    for k in range(layers):
        for e in edges:
            if k+e.lag>=layers:continue
            a=k*m+index[e.src];b=(k+e.lag)*m+index[e.dst];assert a<b
            out[a].append((b,e.cycles));incoming[b].append((a,e.cycles))
    return names,index,out,incoming

def forward(out,a):
    d=[-1]*len(out);d[a]=0
    for u in range(a,len(out)):
        if d[u]<0:continue
        for v,w in out[u]:d[v]=max(d[v],d[u]+w)
    return d

def reverse(incoming,b):
    d=[-1]*len(incoming);d[b]=0
    for v in range(b,-1,-1):
        if d[v]<0:continue
        for u,w in incoming[v]:d[u]=max(d[u],d[v]+w)
    return d

def derive(nodes,edges,anchors,layers=3,progress=False):
    names,index,out,incoming=expand(nodes,edges,layers);m=len(names)
    req={i:([] if nodes[n]['role']=='tc' else [('issue',1)]+reservations(nodes[n]['asm'],True)) for i,n in enumerate(names)}
    ends=sorted(k*m+index[n] for k in range(layers) for n in anchors)
    rev={b:reverse(incoming,b) for b in ends};cuts=[];proofs=[];windows=0
    for anchor_i,name in enumerate(anchors):
        a=index[name];d=forward(out,a)
        for b in ends:
            if d[b]<0 or a==b:continue
            windows+=1;groups=defaultdict(list)
            for j in range(a,b+1):
                if d[j]<0 or rev[b][j]<0:continue
                for resource,width in req[j%m]:groups[resource].append((d[j],rev[b][j]-width,width,j))
            candidates=[]
            for resource,jobs in groups.items():
                corner=strongest_corner(jobs)
                if corner is not None:candidates.append(dict(corner,resource=resource))
            if not candidates:continue
            best=max(candidates,key=lambda x:(x['cycles'],x['resource']))
            if best['cycles']<=d[b]:continue
            e=Edge(name,names[b%m],b//m,best['cycles'],'energetic_window:'+best['resource'])
            cuts.append(e);proofs.append(dict(edge=asdict(e),original_path_cycles=d[b],**best))
        if progress and (anchor_i+1)%10==0:
            print('ENERGETIC_ANCHORS_DONE',anchor_i+1,'OF',len(anchors),'WINDOWS',windows,flush=True)
    return cuts,proofs,windows

def period_check(nodes,edges,period):
    """Positive-cycle witness or feasible difference-constraint potential."""
    names=list(nodes);ix={n:i for i,n in enumerate(names)};n=len(names)
    es=[(ix[e.src],ix[e.dst],e.cycles-period*e.lag,e) for e in edges]
    d=[0]*n;pred={};last=None
    for iteration in range(n):
        last=None
        for a,b,w,e in es:
            if d[a]+w>d[b]:d[b]=d[a]+w;pred[b]=e;last=b
        if last is None:
            assert all(d[b]>=d[a]+w for a,b,w,e in es)
            return dict(period=period,feasible_potential=True,potential={name:d[ix[name]] for name in names},passes=iteration+1)
    v=last
    for _ in range(n):v=ix[pred[v].src]
    start=v;cycle=[]
    while True:
        e=pred[v];cycle.append(e);v=ix[e.src]
        if v==start:break
        assert len(cycle)<=n
    cycle.reverse();lag=sum(e.lag for e in cycle);weight=sum(e.cycles for e in cycle)
    assert lag>0 and weight-period*lag>0
    return dict(period=period,feasible_potential=False,cycle=[asdict(e) for e in cycle],
                cycles=weight,iteration_distance=lag,cycle_ratio_exact=str(Fraction(weight,lag)),passes=n)

def self_test():
    rng=random.Random(28931)
    for trial in range(100):
        jobs=[(rng.randrange(10),rng.randrange(-4,10),rng.randrange(1,5),j) for j in range(1+trial%9)]
        r=strongest_corner(jobs)
        brute=max(a+b+sum(w for x,y,w,j in jobs if x>=a and y>=b)
                  for a in {x for x,y,w,j in jobs} for b in {y for x,y,w,j in jobs}
                  if any(x>=a and y>=b for x,y,w,j in jobs))
        assert r['cycles']==brute
    # Same-capacity releases/completion margins are mandatory, not additive
    # independent resources. A common window needs5+2*2+7=16.
    assert strongest_corner([(5,7,2,0),(5,7,2,1)])['cycles']==16
    assert strongest_corner([(0,-4,4,0)])['cycles']==0
    ns={'a':{},'b':{}};es=[Edge('a','b',0,3,'x'),Edge('b','a',2,5,'y')]
    assert not period_check(ns,es,3)['feasible_potential']
    assert period_check(ns,es,4)['feasible_potential']

def run(structural=False):
    self_test();p=Path(__file__).resolve().parent;t0=time.monotonic()
    params=json.loads((p/'pipeline_cycle_ex2_result.json').read_text())['parameters'];nodes,edges=build(params)
    anchors=collapse_zero_lag(nodes,edges)[0]
    if structural:
        outgoing=Counter(e.src for e in edges);incoming=Counter(e.dst for e in edges)
        anchors=sorted(set(anchors)|{n for n in nodes if outgoing[n]>1 or incoming[n]>1})
    cuts,proofs,windows=derive(nodes,edges,anchors,progress=structural)
    print('ENERGETIC_WINDOWS',windows,'CUTS',len(cuts),flush=True)
    combined=edges+cuts;lo=0;hi=786;checks={}
    def check(t):
        if t not in checks:checks[t]=period_check(nodes,combined,t)
        return checks[t]
    while not check(hi)['feasible_potential']:lo=hi;hi*=2
    while hi-lo>1:
        mid=(hi+lo)//2
        if check(mid)['feasible_potential']:hi=mid
        else:lo=mid
    lower=check(lo);upper=check(hi);assert not lower['feasible_potential'] and upper['feasible_potential']
    ratio=Fraction(lower['cycles'],lower['iteration_distance'])
    result=dict(status='CONDITIONAL resource-window recurrence certificate; actual bottleneck/tightness unproved',
                parameters=params,anchors=anchors,anchor_rule='feedback destinations plus every graph fork/join' if structural else 'feedback destinations',
                layers=3,windows_considered=windows,new_cuts=len(cuts),cuts=proofs,
                proven_cycle_lower_bound=float(ratio),proven_cycle_lower_bound_exact=str(ratio),
                selected_graph_recurrence_at_most=hi,selected_graph_exact=ratio==hi,
                lower_certificate=lower,upper_potential_certificate=upper,
                checks=[{k:v for k,v in checks[t].items() if k not in ('cycle','potential')} for t in sorted(checks)],
                full_FA_timing_used=False,dispatch_policy_assumed=False,period_one_assumed=False,
                all_cut_memberships_use_original_graph=True,
                self_tests='PASS 100 exhaustive corner comparisons, mandatory margins, negative margin, two-iteration cycle',
                wall_seconds=time.monotonic()-t0,
                limits=['Conditional native path, SMSP assignment and resource assumptions inherited',
                        'Selected structural anchors only; three unfolded iterations',
                        'Potential feasibility bounds only this recurrence graph, not full resource scheduling',
                        'No physical RF/cache/forwarding/queue model added'])
    f=p/('pipeline_energetic_structural.json' if structural else 'pipeline_energetic_windows.json')
    assert not f.exists();f.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ('cuts','lower_certificate','upper_potential_certificate','checks')},indent=2),flush=True)

if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('--structural',action='store_true');args=ap.parse_args()
    run(args.structural)
