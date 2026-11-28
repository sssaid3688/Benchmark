"""Check slot identities, wait-ahead behavior, and superperiod preservation."""
from collections import Counter
from loader_slot_feedback import construct,evaluate,native_nodes,native_edges,PERIOD,loader
from pipeline_cycle_bound import collapse_zero_lag,maximum_cycle_mean
nodes,edges=construct()
triples={(e.src,e.dst,e.lag,e.reason) for e in edges}
# Explicit source ordering: loop0 releases V(-1),K(0). Those cells' next
# occupants are V(5),K(6), not V(6). Across wrap, loop7 -> V(12),K(13).
expected=[('mma:34e0@0','load:ed40@4',0,'V'),
          ('mma:34f0@0','load:ef80@4',0,'K'),
          ('mma:34e0@7','load:e730@0',1,'V'),
          ('mma:34f0@7','load:ea00@0',1,'K')]
for src,dst,lag,kind in expected:
    assert (src,dst,lag,'KV_'+kind+'_release_command_before_slot_reuse') in triples
# V(0) is waited before PV(-1), in loop0, although V(0)'s own PV is loop1.
assert ('load:e910@0','mma:2e20@0',0,'TMA_V_data_before_consumer_wait_return') in triples
assert not any(e.src=='load:e910@0' and e.dst=='mma:2e20@1' for e in edges)
counts=Counter(e.reason for e in edges)
for kind in 'KV':
    assert counts['KV_'+kind+'_release_command_before_slot_reuse']==PERIOD
    assert counts['PV_backend_done_before_'+kind+'_slot_reuse']==PERIOD
    for field in ('data','scale'):assert counts['TMA_'+kind+'_'+field+'_before_consumer_wait_return']==PERIOD
# Remove cross-role coupling: expanding twelve native iterations or three
# loader iterations must preserve each independent recurrence exactly.
for role_prefix,expected_period in [('load:',loader['cycles_per_kv_tile']),('',None)]:
    selected={k:v for k,v in nodes.items() if k.startswith('load:')==bool(role_prefix)}
    es=[e for e in edges if e.src in selected and e.dst in selected]
    boundary,collapsed=collapse_zero_lag(selected,es)
    period,_=maximum_cycle_mean(boundary,collapsed)
    if expected_period is None:
        boundary,collapsed=collapse_zero_lag(native_nodes,native_edges)
        expected_period,_=maximum_cycle_mean(boundary,collapsed)
    assert float(period/PERIOD)==float(expected_period)
base=evaluate();later=evaluate(4096)
assert base['cycles_per_kv']==772 and later['cycles_per_kv']>base['cycles_per_kv']
print('LOADER_SLOT_CHECK_PASS: ring identity, wait-ahead, phase wrap, independent periods, transfer sensitivity')
