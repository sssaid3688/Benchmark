"""Independently check every cut using numeric paths and interval membership."""
from pathlib import Path
from dataclasses import asdict
from fractions import Fraction
from collections import Counter
import hashlib,json,time
import numpy as np
from pipeline_cycle_bound import Edge,build
from pipeline_modulo_solver import reservations
from pipeline_energetic_windows import expand,forward,reverse
p=Path(__file__).resolve().parent;t0=time.monotonic()
params=json.loads((p/'pipeline_cycle_ex2_result.json').read_text())['parameters'];nodes,edges=build(params)
records=[]
for name in ['pipeline_resource_window_cuts.json','pipeline_energetic_windows.json','pipeline_energetic_structural.json']:
    f=p/name;d=json.loads(f.read_text());assert d['parameters']==params
    energetic=name!='pipeline_resource_window_cuts.json';layers=3 if energetic else 2
    names,index,out,incoming=expand(nodes,edges,layers);m=len(names)
    widths={}
    for i,n in enumerate(names):
        req=[] if nodes[n]['role']=='tc' else [('issue',1)]+reservations(nodes[n]['asm'],True)
        for resource,width in req:
            if resource not in widths:widths[resource]=np.zeros(m*layers,dtype=np.int64)
            for k in range(layers):widths[resource][k*m+i]=width
    fc={};rc={};verified=[];cut_edges=[];verification_hash=hashlib.sha256();verified_count=0
    critical_set={tuple(e[k] for k in ('src','dst','lag','cycles')) for e in
                  (d['lower_certificate']['cycle'] if energetic else d['certificate_path'])}
    for proof in d['cuts']:
        e=Edge(**proof['edge']);a=index[e.src];b=e.lag*m+index[e.dst]
        assert 0<=e.lag<layers and a<b
        if a not in fc:fc[a]=np.array(forward(out,a),dtype=np.int64)
        if b not in rc:rc[b]=np.array(reverse(incoming,b),dtype=np.int64)
        after,before=fc[a],rc[b];w=widths[proof['resource']]
        selected=(w>0)&(after>=0)&(before>=0)
        if energetic:
            r=proof['release_threshold'];s=proof['completion_margin_threshold']
            selected&=(after>=r)&(before-w>=s)
            work=int(w[selected].sum());count=int(selected.sum())
            assert work==proof['work'] and count==proof['jobs'] and count>0
            assert work+r+s==e.cycles
            assert proof['original_path_cycles']==int(after[b])
        else:
            selected&=(before>=w)
            work=int(w[selected].sum());assert work==proof['work']==e.cycles
            counts=Counter(int(v) for v in w[selected])
            assert all(counts[x['width']]==x['count'] for x in proof['selected_counts'])
        selected_indices=np.flatnonzero(selected)
        # Labels retain the iteration; a job in a later iteration is distinct.
        labels=[f'{names[j%m]}@{j//m}:{int(w[j])}' for j in selected_indices]
        assert len(labels)==len(set(labels))
        record=dict(edge=asdict(e),jobs=len(labels),work=work,
                    selected_jobs_sha256=hashlib.sha256('\n'.join(labels).encode()).hexdigest())
        verification_hash.update((json.dumps(record,sort_keys=True)+'\n').encode());verified_count+=1
        if (e.src,e.dst,e.lag,e.cycles) in critical_set:verified.append(record)
        cut_edges.append(e)
    assert len(cut_edges)==d['new_cuts']
    combined=edges+cut_edges
    if energetic:
        lower=d['lower_certificate'];upper=d['upper_potential_certificate'];pot=upper['potential'];t=upper['period']
        assert upper['feasible_potential'] and set(pot)==set(nodes)
        assert all(pot[e.dst]+t*e.lag>=pot[e.src]+e.cycles for e in combined)
        cycle=[Edge(**e) for e in lower['cycle']]
        edge_set=set(combined)
        assert all(e in edge_set for e in cycle)
        assert all(cycle[i].dst==cycle[(i+1)%len(cycle)].src for i in range(len(cycle)))
        cost=sum(e.cycles for e in cycle);lag=sum(e.lag for e in cycle)
        ratio=Fraction(cost,lag)
        assert cost==lower['cycles'] and lag==lower['iteration_distance']
        assert str(ratio)==d['proven_cycle_lower_bound_exact'] and ratio<=t
        assert d['selected_graph_exact']==(ratio==t)
        result=dict(proven_recurrence_lower=float(ratio),recurrence_upper=t,exact=ratio==t)
    else:
        cycle=[Edge(**e) for e in d['certificate_path']]
        assert all(e in set(combined) for e in cycle)
        assert all(cycle[i].dst==cycle[(i+1)%len(cycle)].src for i in range(len(cycle)))
        ratio=Fraction(sum(e.cycles for e in cycle),sum(e.lag for e in cycle))
        assert str(ratio)==d['recurrence_exact']
        result=dict(proven_recurrence_lower=float(ratio))
    records.append(dict(file=name,sha256=hashlib.sha256(f.read_bytes()).hexdigest(),
                        all_cuts_verified=verified_count,verification_sha256=verification_hash.hexdigest(),
                        critical_cut_verification=verified,**result))
result=dict(status='PASS every resource cut, original-graph paths, selected job identities, cycle witnesses and energetic upper potentials',
            records=records,total_verified_cuts=sum(r['all_cuts_verified'] for r in records),
            full_FA_timing_used=False,new_hardware_parameter=False,dispatch_policy_assumed=False,period_one_assumed=False,
            wall_seconds=time.monotonic()-t0)
out=p/'pipeline_resource_windows_audit.json';assert not out.exists();out.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({**{k:v for k,v in result.items() if k!='records'},
                  'records':[{k:v for k,v in r.items() if k!='critical_cut_verification'} for r in records]},indent=2),flush=True)
