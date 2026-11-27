"""Deterministic issue-policy exploration, not a proven throughput ceiling.

Inputs are instruction/dependency graphs and declared service reservations.
No measured full-FA duration or fitted full-FA parameter is accepted here.
"""
from collections import defaultdict


def simulate(nodes, edges, iterations, order, reservations, policy='round_robin', initial_release=None):
    initial_release=initial_release or {}
    assert policy in ('round_robin','yield_aware')
    names=list(nodes);index={n:i for i,n in enumerate(names)}
    paths={r:[index[n] for n in names if nodes[n]['role']==r] for r in order}
    back=[index[n] for n in names if nodes[n]['role']=='tc']
    assert all(paths.values()) and sum(map(len,paths.values()))+len(back)==len(names)
    incoming=[[] for _ in names]
    for e in edges:incoming[index[e.dst]].append((index[e.src],e.lag,e.cycles))
    done=[[None]*len(names) for _ in range(iterations)]
    fronts={r:[0,0] for r in order};backend=[0,0]
    resource_free=defaultdict(int);pointer=0;now=0;issued=0;idle=0
    by_role=defaultdict(int)
    req={i:reservations(nodes[n]['asm']) for i,n in enumerate(names) if nodes[n]['role']!='tc'}
    def earliest(k,i):
        at=0
        for src,lag,delay in incoming[i]:
            if k<lag:continue # optimistic free initial state
            t=done[k-lag][src]
            if t is None:return None
            at=max(at,t+delay)
        return at
    def advance_backend():
        if not back:return
        while backend[0]<iterations:
            k,j=backend;i=back[j];at=earliest(k,i)
            if at is None:break
            done[k][i]=at
            if j+1==len(back):backend[:]=[k+1,0]
            else:backend[1]+=1
    total=iterations*sum(map(len,paths.values()))
    while issued<total:
        advance_backend();candidates={};future=[]
        for r,(k,j) in fronts.items():
            if k==iterations:continue
            i=paths[r][j];at=earliest(k,i)
            if at is None:continue
            at=max([at]+[resource_free[port] for port,width in req[i]])
            if k==0 and j==0:at=max(at,initial_release.get(r,0))
            future.append(at)
            if at<=now:candidates[r]=(k,j,i)
        if not candidates:
            assert future, ('Dependency deadlock',now,fronts,backend)
            nxt=min(future);assert nxt>now
            idle+=nxt-now;now=nxt;continue
        pos=next((pointer+d)%len(order) for d in range(len(order)) if order[(pointer+d)%len(order)] in candidates)
        role=order[pos];k,j,i=candidates[role];done[k][i]=now
        for port,width in req[i]:resource_free[port]=now+width
        fronts[role]=[k+1,0] if j+1==len(paths[role]) else [k,j+1]
        pointer=pos if policy=='yield_aware' and nodes[names[i]].get('yield',1)==0 else (pos+1)%len(order)
        by_role[role]+=1;issued+=1;now+=1
    advance_backend()
    assert all(t is not None for row in done for t in row)
    # Verify every theoretical graph edge; an issue policy must never bypass it.
    for k in range(iterations):
        for e in edges:
            if k>=e.lag:assert done[k][index[e.dst]]>=done[k-e.lag][index[e.src]]+e.cycles
    return dict(times=done,names=names,finish_cycle=now,issued_instructions=issued,
        idle_cycles=idle,role_issues=dict(by_role),policy=policy,order=list(order))
