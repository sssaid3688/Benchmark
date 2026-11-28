"""Verify frozen-parent induction and rational certificates independently.

Membership is re-evaluated using numeric longest paths and vector interval
tests. No strongest-corner search or GPU/full-FA timing is used by this audit.
"""
from pathlib import Path
from dataclasses import asdict
from fractions import Fraction
import hashlib,json,time
import numpy as np
from pipeline_cycle_bound import Edge,build
from pipeline_modulo_solver import reservations
from pipeline_energetic_closure import expand_general
from pipeline_energetic_windows import forward,reverse
p=Path(__file__).resolve().parent;t0=time.monotonic();sha=lambda b:hashlib.sha256(b).hexdigest()
source=p/'pipeline_energetic_structural.json';d=json.loads(source.read_text())
prior=json.loads((p/'pipeline_resource_windows_audit.json').read_text())
assert next(r for r in prior['records'] if r['file']==source.name)['sha256']==sha(source.read_bytes())
assert prior['total_verified_cuts']==30747
nodes,base=build(d['parameters']);edges=base+[Edge(**r['edge']) for r in d['cuts']]
refine=json.loads((p/'pipeline_energetic_structural_refinement.json').read_text())
assert refine['source']['sha256']==sha(source.read_bytes()) and refine['exact']
ratio=Fraction(refine['recurrence_lower_exact']);pot=refine['scaled_check']['potential']
assert set(pot)==set(nodes) and refine['weight_scale']==ratio.denominator
assert all(pot[e.dst]+ratio.numerator*e.lag>=pot[e.src]+ratio.denominator*e.cycles for e in edges)
records=[];parents=[dict(name=source.name,sha256=sha(source.read_bytes()))]
for round_i in (1,2):
    f=p/f'pipeline_energetic_closure_round{round_i}.json';x=json.loads(f.read_text())
    assert x['parents']==parents and x['input_edges']==len(edges)
    assert x['parameters']==d['parameters'] and x['anchors']==d['anchors']
    assert x['all_memberships_use_frozen_previous_graph'] and not x['full_FA_timing_used']
    names,index,out,incoming=expand_general(nodes,edges);m=len(names);widths={}
    for i,n in enumerate(names):
        req=[] if nodes[n]['role']=='tc' else [('issue',1)]+reservations(nodes[n]['asm'],True)
        for resource,width in req:
            if resource not in widths:widths[resource]=np.zeros(m*3,dtype=np.int64)
            widths[resource][i::m]=width
    fc={};rc={};verification=hashlib.sha256();cuts=[];critical=[]
    critical_set={tuple(e[k] for k in ('src','dst','lag','cycles')) for e in x['certificate']['lower_cycle']}
    for proof in x['cuts']:
        e=Edge(**proof['edge']);a=index[e.src];b=index[e.dst]+m*e.lag
        if a not in fc:fc[a]=np.array(forward(out,a),dtype=np.int64)
        if b not in rc:rc[b]=np.array(reverse(incoming,b),dtype=np.int64)
        after,before=fc[a],rc[b];w=widths[proof['resource']]
        r,s=proof['release_threshold'],proof['completion_margin_threshold']
        selected=(w>0)&(after>=0)&(before>=0)&(after>=r)&(before-w>=s)
        ids=np.flatnonzero(selected);work=int(w[selected].sum())
        assert len(ids)==proof['jobs'] and work==proof['work'] and work+r+s==e.cycles
        assert proof['previous_graph_path_cycles']==int(after[b])
        jobs=[dict(node=names[j%m],iteration=int(j//m),width=int(w[j]),
                   release=int(after[j]),completion_margin=int(before[j]-w[j])) for j in ids]
        labels=[(j['node'],j['iteration']) for j in jobs];assert len(labels)==len(set(labels))
        check=dict(edge=asdict(e),selected_jobs_sha256=sha(json.dumps(jobs,sort_keys=True).encode()))
        verification.update((json.dumps(check,sort_keys=True)+'\n').encode());cuts.append(e)
        if (e.src,e.dst,e.lag,e.cycles) in critical_set:
            critical.append(dict(proof=proof,selected_jobs=jobs,**check))
    assert len(cuts)==x['new_cuts'];combined=edges+cuts;c=x['certificate'];ratio=Fraction(c['exact'])
    pot=c['potential_scaled'];assert set(pot)==set(nodes) and c['weight_scale']==ratio.denominator
    assert all(pot[e.dst]+ratio.numerator*e.lag>=pot[e.src]+ratio.denominator*e.cycles for e in combined)
    cycle=[Edge(**e) for e in c['lower_cycle']];es=set(combined)
    assert all(e in es for e in cycle)
    assert all(e.dst==cycle[(i+1)%len(cycle)].src for i,e in enumerate(cycle))
    assert Fraction(sum(e.cycles for e in cycle),sum(e.lag for e in cycle))==ratio
    records.append(dict(file=f.name,sha256=sha(f.read_bytes()),all_cuts_verified=len(cuts),
                        verification_sha256=verification.hexdigest(),recurrence_exact=str(ratio),
                        recurrence_cycles=float(ratio),lower_cycle=c['lower_cycle'],critical_new_cut_witnesses=critical))
    parents.append(dict(name=f.name,sha256=sha(f.read_bytes())))
    strongest={}
    for e in combined:
        key=e.src,e.dst,e.lag
        if key not in strongest or e.cycles>strongest[key].cycles:strongest[key]=e
    edges=list(strongest.values())
result=dict(status='PASS frozen-parent induction, every new cut, exact cycle and potential certificates',
            initial_structural_recurrence_exact=refine['recurrence_lower_exact'],records=records,
            total_verified_cuts=prior['total_verified_cuts']+sum(r['all_cuts_verified'] for r in records),
            conditional_recurrence_cycles=max(r['recurrence_cycles'] for r in records),
            full_FA_timing_used=False,new_hardware_parameter=False,period_one_assumed=False,
            dispatch_policy_assumed=False,full_hardware_feasibility_claimed=False,wall_seconds=time.monotonic()-t0)
f=p/'pipeline_energetic_closure_audit.json';assert not f.exists();f.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({**{k:v for k,v in result.items() if k!='records'},
                  'records':[{k:v for k,v in r.items() if k not in ('lower_cycle','critical_new_cut_witnesses')} for r in records]},indent=2))
