"""Independent arithmetic-loop holdout for candidate issue policies."""
from pathlib import Path
from collections import defaultdict
import hashlib,json,re
from pipeline_cycle_bound import Edge
from sass_schedule import read
from instruction_dispatch_model import simulate
p=Path(__file__).resolve().parent
source=p/'warp_partition_probe.sass';ins=read(source)
loop=[x for x in ins if 0x340<=x['pc']<=0x760]
assert len(loop)==67 and sum('FFMA' in x['asm'] for x in loop)==64
assert loop[-1]['asm']=='BRA.U UP0, 0x340'
predictions=[]
for warps in (1,2,4):
    ns={};es=[];roles=[f'w{i}' for i in range(warps)]
    for role in roles:
        for j,ins in enumerate(loop):
            n=f'{role}:{ins["pc"]:x}';nxt=f'{role}:{loop[(j+1)%len(loop)]["pc"]:x}'
            ns[n]=dict(ins,role=role)
            # A declared 10-cycle taken-branch candidate. Forward BRA.U was
            # calibrated independently; backwards transfer is tested here.
            delay=10 if j+1==len(loop) else max(1,ins['stall'])
            es.append(Edge(n,nxt,int(j+1==len(loop)),delay,'static_issue_or_branch_candidate'))
    for policy in ('round_robin','yield_aware'):
        for gap in (0,1,4,8,16,32):
            result=simulate(ns,es,128,roles,lambda asm:[],policy,{r:j*gap for j,r in enumerate(roles)})
            idx=result['names'].index('w0:340');times=result['times']
            samples=[times[k+1][idx]-times[k][idx] for k in range(32,127)]
            predictions.append(dict(warps_same_partition=warps,policy=policy,initial_release_gap=gap,
                min_period=min(samples),max_period=max(samples),mean_period=sum(samples)/len(samples)))
# Prediction is fixed before reading independent measured loop data.
observed=json.loads((p/'warp_partition_try0.fit.json').read_text())
result=dict(status='candidate scheduler exploration; does not establish actual GPU arbitration policy',
    sass_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),predictions=predictions,
    full_fa_time_used=False,
    limits=['Clock/prologue offsets omitted','Only encoded-delay loop plus one taken-backedge constraint',
        'Independent arithmetic saturation does not prove policy for mixed async operations'],
    observed_file='warp_partition_try0.fit.json',observed_sha256=hashlib.sha256((p/'warp_partition_try0.fit.json').read_bytes()).hexdigest())
(p/'dispatch_probe_check.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result,indent=2))
