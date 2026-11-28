"""Historical raw-bit candidates; rejected as a complete hardware model.

The B300 delay2 F2FP mixed holdout differs by about80 cycles although this
next-cycle-only rule is provably redundant at every changed instruction.
See one_cycle_only_yield_rejection.json and DISPATCH_COUPLING_AND_FIXED_POINT.md.
Keep the implementation for reproduction; never use its native schedules as
a calibrated theoretical ceiling. Yield/reuse coupling remains unmodeled.

The older instruction_dispatch_model.py is retained unchanged for historical
reproduction. Here an asserted yield forbids the same warp in the next cycle,
including the no-other-ready-warp bubble. Raw polarity is a declared input.
"""
from collections import defaultdict

def simulate(nodes, edges, iterations, order, reservations, yield_raw_bit=0,
             fallback='round_robin', initial_release=None):
    assert yield_raw_bit in (0,1) and fallback in ('round_robin','youngest')
    initial_release=initial_release or {}
    names=list(nodes);index={n:i for i,n in enumerate(names)}
    paths={r:[index[n] for n in names if nodes[n]['role']==r] for r in order}
    back=[index[n] for n in names if nodes[n]['role']=='tc']
    assert all(paths.values()) and sum(map(len,paths.values()))+len(back)==len(names)
    incoming=[[] for _ in names]
    for e in edges:incoming[index[e.dst]].append((index[e.src],e.lag,e.cycles))
    done=[[None]*len(names) for _ in range(iterations)]
    fronts={r:[0,0] for r in order};backend=[0,0]
    free=defaultdict(int);pointer=0;now=0;issued=0;idle=0
    last_role=None;last_cycle=-2;last_yield=False;by_role=defaultdict(int)
    req={i:reservations(nodes[n]['asm']) for i,n in enumerate(names) if nodes[n]['role']!='tc'}
    def earliest(k,i):
        at=0
        for src,lag,delay in incoming[i]:
            if k<lag:continue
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
            at=max([at]+[free[port] for port,width in req[i]])
            if k==0 and j==0:at=max(at,initial_release.get(r,0))
            if r==last_role and last_yield:at=max(at,last_cycle+2)
            future.append(at)
            if at<=now:candidates[r]=(k,j,i)
        if not candidates:
            assert future,('Dependency deadlock',now,fronts,backend)
            nxt=min(future);assert nxt>now
            idle+=nxt-now;now=nxt;continue
        if last_role in candidates:
            pos=order.index(last_role)
        elif fallback=='youngest':
            pos=max(i for i,r in enumerate(order) if r in candidates)
        else:
            pos=next((pointer+d)%len(order) for d in range(len(order)) if order[(pointer+d)%len(order)] in candidates)
        role=order[pos];k,j,i=candidates[role];done[k][i]=now
        for port,width in req[i]:free[port]=now+width
        fronts[role]=[k+1,0] if j+1==len(paths[role]) else [k,j+1]
        pointer=(pos+1)%len(order)
        last_role=role;last_cycle=now;last_yield=nodes[names[i]].get('yield',1)==yield_raw_bit
        by_role[role]+=1;issued+=1;now+=1
    advance_backend()
    assert all(t is not None for row in done for t in row)
    for k in range(iterations):
        for e in edges:
            if k>=e.lag:assert done[k][index[e.dst]]>=done[k-e.lag][index[e.src]]+e.cycles
    return dict(times=done,names=names,finish_cycle=now,issued_instructions=issued,idle_cycles=idle,
                role_issues=dict(by_role),yield_raw_bit=yield_raw_bit,fallback=fallback,order=list(order))
