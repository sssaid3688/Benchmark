"""Mathematical next-cycle exclusion control. Never reads native FA timing."""
from pathlib import Path
import json,re
from pipeline_cycle_bound import Edge
from dispatch_yield_candidate import simulate
p=Path(__file__).resolve().parent
pat=r'/\*([0-9a-f]+)\*/\s+([^;]+);\s*/\* 0x([0-9a-f]+) \*/\s*/\* 0x([0-9a-f]+) \*/'
def read(name):
    xs=[dict(pc=int(m[1],16),asm=m[2].strip(),lo=int(m[3],16),hi=int(m[4],16)) for m in re.finditer(pat,(p/name).read_text())]
    return [dict(x,stall=(x['hi']>>41)&15,yield_bit=(x['hi']>>45)&1) for x in xs if 0x100<=x['pc']<=0x14f0]
def graph(xs,n):
    nodes={};edges=[];roles=[f'w{i}' for i in range(n)]
    for role in roles:
        for j,x in enumerate(xs):
            name=f'{role}:{x["pc"]:x}';nxt=f'{role}:{xs[(j+1)%len(xs)]["pc"]:x}'
            nodes[name]=dict(x,role=role,**{'yield':x['yield_bit']})
            edges.append(Edge(name,nxt,int(j+1==len(xs)),x['stall'],'encoded_delay'))
    return nodes,edges,roles
pairs=[('clock4','cs4_tail1','cs4_clock0_tail1'),('nop4','cs1_nop4_y1','cs1_nop4_y0')]
checks=[]
for target,aa,bb in pairs:
    x=read(f'scheduler_clock_trace_{aa}.sass');y=read(f'scheduler_clock_trace_{bb}.sass')
    assert len(x)==len(y)==320
    diffs=[(a,b) for a,b in zip(x,y) if a!=b];assert len(diffs)==32
    assert all(a['stall']==b['stall']==4 and a['lo']==b['lo'] and a['hi']^b['hi']==1<<45 for a,b in diffs)
    for warps in [1,2,3,4]:
        na,ea,roles=graph(x,warps);nb,eb,_=graph(y,warps)
        for fallback in ['youngest','round_robin']:
            for cs_port in [1,2]:
                for gap in [0,3,11]:
                    reservations=lambda asm:[('clock',cs_port)] if 'SR_CLOCKLO' in asm else []
                    release={r:i*gap for i,r in enumerate(roles)}
                    a=simulate(na,ea,4,roles,reservations,fallback=fallback,initial_release=release)
                    b=simulate(nb,eb,4,roles,reservations,fallback=fallback,initial_release=release)
                    assert a['times']==b['times'] and a['finish_cycle']==b['finish_cycle']
                    checks.append(dict(target=target,warps=warps,fallback=fallback,clock_port_candidate=cs_port,initial_gap=gap,identical_complete_timeline=True))
assert len(checks)==96
result=dict(status='PASS: 96 complete timeline equality controls',checks=checks,
            proof='At every changed site, encoded delay4 implies successor issue>=t+4, which subsumes the additional next-cycle-only exclusion >=t+2. Any unchanged policy with no other use of raw yield sees identical candidates.',
            implication='The model must predict no changed trace under identical initial conditions. Real trace comparison remains separate and includes unknown front-end/clock effects.',
            full_FA_time_used=False,accepted_FA_parameter=False)
(p/'scheduler_yield_redundancy_check.json').write_text(json.dumps(result,indent=2)+'\n')
print(result['status'],flush=True)
