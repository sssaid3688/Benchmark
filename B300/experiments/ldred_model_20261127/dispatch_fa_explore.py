"""Candidate issue policies on the current optimistic native-FA graph.

This is a scheduling prediction, NOT an optimal-issue lower bound, and cannot
replace ceiling_comparison.py without independently validating the policy.
"""
from pathlib import Path
import json
from pipeline_cycle_bound import build
from pipeline_modulo_solver import reservations
from instruction_dispatch_model import simulate
p=Path(__file__).resolve().parent
params=json.loads((p/'pipeline_cycle_forward_branch.json').read_text())['parameters']
nodes,edges=build(params);runs=[]
for policy in ('round_robin','yield_aware'):
    for ports in (False,True):
        for order in [('g0','g1','corr','mma'),('mma','corr','g1','g0')]:
            result=simulate(nodes,edges,128,order,lambda asm:reservations(asm,True) if ports else [],policy)
            idx=result['names'].index('mma:2820');times=result.pop('times')
            samples=[times[k+1][idx]-times[k][idx] for k in range(32,127)]
            result.pop('names');result.update(ports=ports,steady_min=min(samples),steady_max=max(samples),
                steady_mean=sum(samples)/len(samples),steady_period_samples=samples)
            runs.append(result)
out=dict(status='exploration only; unvalidated policy predictions, not theoretical upper bounds',
    full_fa_time_used=False,parameters=params,runs=runs,
    limits=['One representative partition; other SMSPs and peer CTA assumed never later',
        'Arbitration policy is a hypothesis, not a tuned full-FA parameter',
        'Unknown store/fence and cluster-return latency remain zero',
        'Reservations on predicated operations remain a modeling assumption'])
(p/'dispatch_fa_explore.json').write_text(json.dumps(out,indent=2))
print(json.dumps(dict(status=out['status'],runs=[{k:v for k,v in r.items() if k!='steady_period_samples'} for r in runs]),indent=2))
