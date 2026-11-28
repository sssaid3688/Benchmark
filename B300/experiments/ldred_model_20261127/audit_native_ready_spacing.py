"""Compare modeled native checks with producer-spacing probe controls."""
from pathlib import Path
import hashlib,json,re
from sass_schedule import read
from pipeline_cycle_bound import build
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
spec=json.loads((p/'issue_resource_bound.json').read_text())
assert sha((p/'ldred32.sass').read_bytes())==spec['sass_sha256']
current=json.loads((p/'pipeline_ready_relaxed_summary.json').read_text())
nodes,_=build(current['parameters'])
modeled={n:x for n,x in nodes.items() if x['asm'].startswith('SYNCS.PHASECHK')}
assert len(modeled)==11
xs=read(p/'ldred32.sass');records=[]
for name,ins in modeled.items():
    k=next(i for i,x in enumerate(xs) if x['pc']==ins['pc'])
    producer=xs[k];tag=producer['wrbar'];assert tag<6
    distance=max(1,producer['stall']);waiter=None
    for x in xs[k+1:k+8]:
        if x['wait']&(1<<tag):waiter=x;break
        assert x['wrbar']!=tag and x['rdbar']!=tag
        distance+=max(1,x['stall'])
    assert waiter is not None and distance>=2
    assert '.TRYWAIT ' in producer['asm']
    uniform=bool(re.search(r'\[UR\d+\+',producer['asm']))
    records.append(dict(node=name,producer=producer,first_waiter=waiter,minimum_encoded_distance=distance,
                        address_class='uniform' if uniform else 'vector_or_mixed'))
assert sum(r['address_class']=='uniform' for r in records)==5
result=dict(status='PASS first wait distance>=2; only5of11 modeled checks match the uniform-address probe',
            source_sha256=spec['sass_sha256'],modeled_checks=records,uniform_address_nodes=5,vector_or_mixed_address_nodes=6,
            all_trywait=True,all_first_waits_at_least2=True,
            full_FA_timing_used=False,new_latency_parameter_accepted=False,
            limitation='Static spacing compatibility only; no proof of mixed-context latency or arbitration. A uniform-only result cannot be assigned to all11 checks.')
dest=p/'native_ready_spacing_audit.json';assert not dest.exists();dest.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps(result,indent=2))
