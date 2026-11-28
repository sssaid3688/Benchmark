"""Structural checks and prospective schedule exploration, no FA timing input."""
from pathlib import Path
from collections import Counter
import hashlib,json
from pipeline_cycle_bound import Edge,build
from pipeline_modulo_solver import reservations
from dispatch_yield_candidate import simulate
p=Path(__file__).resolve().parent

def short(raw,delay,roles):
    nodes={};edges=[]
    for role in roles:
        nodes[role+'0']=dict(role=role,asm='NOP',yield_=raw)
        nodes[role+'0']['yield']=raw
        nodes[role+'1']=dict(role=role,asm='NOP',yield_=1)
        nodes[role+'1']['yield']=1
        edges.append(Edge(role+'0',role+'1',0,delay,'test declared delay'))
    return nodes,edges
checks=[]
for raw,delay,expected in [(0,1,2),(1,1,1),(0,2,2),(1,2,2)]:
    ns,es=short(raw,delay,['a']);r=simulate(ns,es,1,['a'],lambda asm:[],0)
    assert r['times'][0]==[0,expected]
    checks.append(dict(raw=raw,delay=delay,second_issue=expected))
ns,es=short(0,1,['a','b']);r=simulate(ns,es,1,['a','b'],lambda asm:[],0)
assert r['times'][0]==[0,2,1,3]
ns,es=short(1,1,['a','b']);r=simulate(ns,es,1,['a','b'],lambda asm:[],0)
assert r['times'][0]==[0,1,2,3]
# A width2 reservation prevents overlapping use regardless of warp readiness.
r=simulate(ns,es,1,['a','b'],lambda asm:[('shared',2)],0)
assert sorted(r['times'][0])==[0,2,4,6]

params=json.loads((p/'pipeline_cycle_ex2_result.json').read_text())['parameters']
nodes,edges=build(params);assert len(nodes)==794 and len(edges)==889
raw_counts={role:[dict(raw=raw,stall=stall,count=count) for (raw,stall),count in
                  sorted(Counter((x['yield'],x['stall']) for x in nodes.values() if x['role']==role).items())]
            for role in ['g0','g1','corr','mma']}
raw0_stall1=sum(x['count'] for rows in raw_counts.values() for x in rows if x['raw']==0 and x['stall']==1)
assert raw0_stall1==0
runs=[]
for polarity in [0,1]:
    for fallback in ['round_robin','youngest']:
        for order in [('g0','g1','corr','mma'),('mma','corr','g1','g0')]:
            r=simulate(nodes,edges,256,order,lambda asm:reservations(asm,True),polarity,fallback)
            times=r.pop('times');names=r.pop('names');idx=names.index('mma:2820')
            samples=[times[k+1][idx]-times[k][idx] for k in range(128,255)]
            r.update(steady_min=min(samples),steady_max=max(samples),steady_mean=sum(samples)/len(samples),
                     steady_period_samples=samples)
            runs.append(r)
result=dict(status='CANDIDATES ONLY; raw-bit hardware test and real arbitration remain unvalidated',
            structural_checks='PASS bubble, hidden yield, ready-other-warp, greedy continuation, resource exclusion, all graph edges',
            checks=checks,native_raw_control_counts=raw_counts,native_raw0_stall1_instructions=raw0_stall1,
            implication='If raw0 forces one-cycle yield, all native marked yields are already hidden by encoded delay>=2; no direct additive cycle constraint follows',
            historical_candidate_note='instruction_dispatch_model.py yield_aware keeps raw0 warp sticky and lacks single-warp yield bubbles; retained unchanged as a historical heuristic, not a literal validated yield model',
            full_FA_timing_used=False,accepted_new_FA_cycle_parameter=False,parameters=params,runs=runs,
            limits=['No RF/cache/forwarding or upstream allocation-queue model',
                    'One representative SMSP; peer CTA and other SMSPs assumed no later',
                    'Role order is declared sensitivity, not independently established warp age',
                    'Generated feasible schedules are not optimal lower bounds and cannot determine theoretical ceiling'])
(p/'dispatch_yield_candidates.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(dict(status=result['status'],native_raw0_stall1_instructions=raw0_stall1,
                     runs=[{k:v for k,v in r.items() if k!='steady_period_samples'} for r in runs]),indent=2))
