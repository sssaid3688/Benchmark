"""Can whole independent roundtrip constraints strengthen the native graph?

CPU only. No FA timing input, no newly accepted hardware parameter. Even the
UNSUBTRACTED measured probe spans are compared as hypothetical edge weights;
this does NOT claim they are transferable native lower bounds.
"""
from pathlib import Path
from dataclasses import asdict
import hashlib,json
from pipeline_cycle_bound import Edge,build
from pipeline_energetic_closure import expand_general
from extend_pipeline_energetic_closure import deduplicate
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
last=json.loads((p/'pipeline_energetic_closure_round3.json').read_text())
assert last['selected_window_operator_fixed_point'] and not last['cuts']
nodes,original=build(last['parameters']);edges=list(original);sources={}
for entry in last['parents']:
    b=(p/entry['name']).read_bytes();assert sha(b)==entry['sha256']
    sources[entry['name']]=sha(b)
    edges.extend(Edge(**r['edge']) for r in json.loads(b)['cuts'])
edges=deduplicate(edges)
probe_file=p/'mma_return_try0.summary.json';probes=json.loads(probe_file.read_text())
sources[probe_file.name]=sha(probe_file.read_bytes())

def longest_with_certificate(es,start,end,lag):
    names,index,out,_=expand_general(nodes,es,layers=2);m=len(names)
    a=index[start];b=index[end]+m*lag;dist=[-1]*len(out);dist[a]=0;pred={}
    by_key={(e.src,e.dst,e.lag,e.cycles):e for e in es}
    for u in range(a,len(out)):
        if dist[u]<0:continue
        for v,w in out[u]:
            if dist[u]+w>dist[v]:dist[v]=dist[u]+w;pred[v]=(u,w)
    assert dist[b]>=0
    chain=[];v=b
    while v!=a:
        u,w=pred[v];e=by_key[names[u%m],names[v%m],v//m-u//m,w]
        chain.append(e);v=u
    chain.reverse()
    assert sum(e.cycles for e in chain)==dist[b]
    assert sum(e.lag for e in chain)==lag
    assert chain[0].src==start and chain[-1].dst==end
    assert all(e.dst==chain[i+1].src for i,e in enumerate(chain[:-1]))
    return dict(cycles=dist[b],path=[asdict(e) for e in chain])

cases=[]
# Native QK(k) -> P(k) returned in controller iteration k+1, eight consumer warps/CTA.
# Native PV(k-1) -> correction(k) -> O release in controller iteration k+1, four/CTA.
for kind,ts,consumers,start,end in [('QK_to_P',0,8,'mma:2be0','mma:2fb0'),('PV_to_O',1,4,'mma:33f0','mma:2f70')]:
    chosen=[r for r in probes if r['ts']==ts and r['commands']==4 and r['consumers']==consumers]
    assert sorted(r['mode'] for r in chosen)==[0,1,2]
    raw=max(r['min'] for r in chosen)
    proofs={name:longest_with_certificate(es,start,end,1) for name,es in [('original_graph',original),('current_closure_graph',edges)]}
    cases.append(dict(kind=kind,consumer_warps_per_cta=consumers,probe_rows=chosen,
                      start=start,end=end,iteration_distance=1,
                      strongest_unsubtracted_probe_span=raw,
                      hypothetical_raw_span_edge_is_redundant=all(x['cycles']>=raw for x in proofs.values()),
                      existing_path_proofs=proofs))
assert all(c['hypothetical_raw_span_edge_is_redundant'] for c in cases)
result=dict(status='PASS: whole roundtrip alone is redundant; decomposition not identified',
            source_sha256=sources,cases=cases,full_FA_timing_used=False,GPU_launched=False,
            new_FA_parameters=[],theory_cycles_changed=False,accepted_bound_exact=last['certificate']['exact'],
            inference_limits=[
                'Raw probe spans are not asserted native lower bounds; comparison is a sufficiency test only.',
                'QK probe waits then immediately returns; native executes score loads/softmax/TMEM publication before P return.',
                'PV probe waits then immediately returns; native correction first waits on new stats and returns the O buffer.',
                'Measured roundtrip contains probe-specific branch/reconvergence and scheduling costs.',
                'Subtracting minimum encoded instruction delays cannot identify the residual physical one-way latency.',
                'F+R+C=L does not identify F or R if the scaffold term C is unknown.',
                'Native body cannot simply be added to L: that requires matched endpoints and independently validated separability.',
                'No division by two, subtraction across different binaries, or double counting of existing TC completion tails.'])
dest=p/'feedback_transfer_sufficiency.json';assert not dest.exists()
dest.write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8',newline='\n')
print(json.dumps([dict(kind=c['kind'],raw_probe=c['strongest_unsubtracted_probe_span'],
                      original=c['existing_path_proofs']['original_graph']['cycles'],
                      closure=c['existing_path_proofs']['current_closure_graph']['cycles']) for c in cases],indent=2))
