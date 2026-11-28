"""Native K/V ring feedback, expanded to a 12-KV super-iteration.

12 is lcm(4-KV native loader unroll, 6 K/V slot pairs). Zero transfer
and notification delays are optimistic omissions, not hardware claims.
TMA-latency sweeps are hypothetical and never fitted to measured FA time.
"""
from pathlib import Path
from dataclasses import asdict
from collections import Counter
import hashlib,json
from pipeline_cycle_bound import Edge,build,collapse_zero_lag,maximum_cycle_mean
from dependency_model import get_path
p=Path(__file__).resolve().parent
PERIOD=12
parameters=json.loads((p/'pipeline_cycle_ex2_result.json').read_text())['parameters']
source_audit=json.loads((p/'loader_slot_source_audit.json').read_text())
command=source_audit['build_command']['command']
assert '-DMXFP8_KV_STAGES=12' in command
assert not any(x in command for x in ('-DMXFP8_DROP_KV_PIPE','-DMXFP8_OSPLIT'))
native_nodes,native_edges=build(parameters)
loader=json.loads((p/'loader_cycle_bound.json').read_text())['with_independent_tma_read']
path=get_path(p/'ldred32.sass',[(0xe340,0xf900)])
assert len(path)==348
checks=[x for x in path if x['asm'].startswith('SYNCS.PHASECHK')]
tmas=[x for x in path if x['asm'].startswith('UTMALDG.')]
assert len(checks)==8 and len(tmas)==16
stages=[]
for i,check in enumerate(checks):
    ix=path.index(check);branch=path[ix+1]
    # One check has independent work before its branch.
    if not branch['asm'].startswith('@!P0 BRA'):
        branch=next(x for x in path[ix+1:] if x['asm'].startswith('@!P0 BRA'))
    group=tmas[2*i:2*i+2]
    assert check['pc']<branch['pc']<group[0]['pc']<group[1]['pc']
    if i+1<len(checks):assert group[1]['pc']<checks[i+1]['pc']
    assert '.MULTICAST.' not in group[0]['asm'] and '.MULTICAST.' in group[1]['asm']
    stages.append(dict(kind='KV'[i%2],tile=i//2,check_return=branch['pc'],data=group[0]['pc'],scale=group[1]['pc']))

def n(name,k):return f'{name}@{k%PERIOD}'
def l(pc,k):return n(f'load:{pc:x}',(k//4)*4)

def construct(data_ready=0,return_delivery=0):
    assert data_ready>=0 and return_delivery>=0
    nodes={};edges=[]
    def add(src,dst,lag,cycles,reason):
        assert lag in (0,1) and cycles>=0
        edges.append(Edge(src,dst,lag,cycles,reason))
    for k in range(PERIOD):
        for name,value in native_nodes.items():nodes[n(name,k)]=value
        for e in native_edges:
            add(n(e.src,k),n(e.dst,k+e.lag),(k+e.lag)//PERIOD,e.cycles,e.reason)
    for u in range(0,PERIOD,4):
        for x in path:nodes[l(x['pc'],u)]=dict(role='load',**x)
        for j,x in enumerate(path):
            last=j+1==len(path);v=u+4*last
            add(l(x['pc'],u),l(path[(j+1)%len(path)]['pc'],v),v//PERIOD,max(1,x['stall']),'loader_encoded_issue')
        for e in loader['added_edges']:
            v=u+4*e['lag']
            add(l(int(e['src'],16),u),l(int(e['dst'],16),v),v//PERIOD,e['cycles'],'loader_'+e['reason'])
        for stage in stages:
            k=u+stage['tile'];kind=stage['kind']
            # Source waits K(k), then V(k), even though its PV consumes V(k-1).
            wait='mma:2880' if kind=='K' else 'mma:2e20'
            for field in ('data','scale'):
                add(l(stage[field],k),n(wait,k),0,data_ready,'TMA_'+kind+'_'+field+'_before_consumer_wait_return')
    # Source releases V(k-1) followed by K(k), after PV(k-1).
    # K(k) is reused at k+6; V(k-1) is reused at k+5.
    for k in range(PERIOD):
        for kind,delta,release in [('K',6,'mma:34f0'),('V',5,'mma:34e0')]:
            target=k+delta
            stage=next(s for s in stages if s['kind']==kind and s['tile']==target%4)
            dst=l(stage['check_return'],target);lag=target//PERIOD
            add(n(release,k),dst,lag,return_delivery,'KV_'+kind+'_release_command_before_slot_reuse')
            add(n('tc:34c0',k),dst,lag,parameters['k32_service']+return_delivery,
                'PV_backend_done_before_'+kind+'_slot_reuse')
    assert all(e.src in nodes and e.dst in nodes for e in edges)
    return nodes,edges

def evaluate(data_ready=0,return_delivery=0):
    nodes,edges=construct(data_ready,return_delivery)
    boundary,compressed=collapse_zero_lag(nodes,edges)
    period,cert=maximum_cycle_mean(boundary,compressed)
    chain=[e for c in cert for e in c['path']]
    assert sum(e.cycles for e in chain)/sum(e.lag for e in chain)==float(period)
    return dict(cycles_per_12_kv=float(period),cycles_per_kv=float(period/PERIOD),
        exact_cycles_per_kv=str(period/PERIOD),nodes=len(nodes),edges=len(edges),
        boundary_nodes=len(boundary),certificate=[asdict(e) for e in chain],
        certificate_reason_counts=dict(Counter(e.reason for e in chain)),
        HYPOTHETICAL_TMA_issue_to_consumer_wait_cycles=data_ready,
        HYPOTHETICAL_return_delivery_cycles=return_delivery)

if __name__=='__main__':
    baseline=evaluate()
    rows=[]
    for delay in (128,256,512,1024,2048,4096,8192):
        r=evaluate(delay);rows.append({k:v for k,v in r.items() if k not in ('certificate','certificate_reason_counts')})
    thresholds={}
    for target in (772,786):
        low,high=0,4096
        assert evaluate(low)['cycles_per_kv']<=target<evaluate(high)['cycles_per_kv']
        while high-low>1:
            mid=(low+high)//2
            if evaluate(mid)['cycles_per_kv']>target:high=mid
            else:low=mid
        thresholds[str(target)]=dict(largest_integer_not_exceeding_target=low,
            first_integer_exceeding_target=high,
            bound_before=evaluate(low)['cycles_per_kv'],bound_after=evaluate(high)['cycles_per_kv'])
    result=dict(status='Conditional ring-feedback recurrence; unknown transfer/notification tails omitted',
        native_sass_sha256=hashlib.sha256((p/'ldred32.sass').read_bytes()).hexdigest(),
        source_audit_sha256=hashlib.sha256((p/'loader_slot_source_audit.json').read_bytes()).hexdigest(),
        superperiod_kv=PERIOD,slot_pairs=6,loader_unroll_kv=4,
        wait_v_index='V(k) is acquired in controller loop k before computing PV(k-1)',
        release_order='V(k-1), then K(k), after PV(k-1)',
        stage_map=stages,baseline=baseline,HYPOTHETICAL_sensitivity_only=rows,
        HYPOTHETICAL_transfer_thresholds_only=thresholds,
        full_fa_timing_used=False,
        limitations=['TMA data-ready and cluster return tails set to zero in accepted baseline',
            'Transfer-latency sweep is NOT a measured or accepted hardware parameter',
            'Each source role is representative; warp/CTA contention and ready-check transfer assumptions remain',
            'Loader scoreboard uses latest syntactic setter; earlier outstanding requests may add delay',
            'Logical ring-slot causality verified from source and native command order; no actual runtime slot trace',
            'This recurrence alone does not prove loader is not the actual bottleneck'])
    (p/'loader_slot_feedback.json').write_text(json.dumps(result,indent=2))
    print('LOADER_SLOT_FEEDBACK',baseline['cycles_per_kv'],'cycles/KV;',baseline['nodes'],'nodes;',baseline['edges'],'edges')
    print('HYPOTHETICAL_ONLY',[(r['HYPOTHETICAL_TMA_issue_to_consumer_wait_cycles'],r['cycles_per_kv']) for r in rows])
