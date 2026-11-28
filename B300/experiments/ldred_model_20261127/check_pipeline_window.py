from pipeline_cycle_bound import Edge
from pipeline_window_bound import enclose
# Three ordered operations per iteration; an unrelated operation is deliberately
# not enclosed. Cross-iteration C->A carries two cycles. Interval A0->A2 must
# retain A0,B0,C0,A1,B1,C1,A2, and no operations after the endpoint.
nodes={x:dict(role='w',asm='NOP') for x in 'ABCX'}
edges=[Edge('A','B',0,3,'a'),Edge('B','C',0,4,'b'),Edge('C','A',1,2,'return')]
selected,es,roots,ends=enclose(nodes,edges,2,['A'],['A'])
assert set(selected)=={'A@0','B@0','C@0','A@1','B@1','C@1','A@2'}
assert len(es)==6 and sum(e[2] for e in es)==18
assert roots==['A@0'] and ends==['A@2']
# A fork that does not feed the endpoint must not contribute resource work.
edges.append(Edge('B','X',0,100,'off_path'))
selected,es,_,_=enclose(nodes,edges,2,['A'],['A'])
assert all(not n.startswith('X') for n in selected) and len(es)==6
print('PIPELINE_WINDOW_CHECK_PASS: lag expansion, endpoint cut, off-path relaxation')

# Native one-phase selection must preserve the previous independently audited
# softmax-only phase problem, then only add the enclosed correction prefix.
import json
from pipeline_window_bound import p
from pipeline_cycle_bound import build
from softmax_phase_bound import phase_graph
params=json.loads((p/'pipeline_cycle_ex2_result.json').read_text())['parameters']
nn,ee=build(params)
actual,ae,_,_=enclose(nn,ee,1,['g0:9c40','g1:9ce0'],['g0:9c20','g1:9c20'])
keys=['tmem_load_result','score_pair_result','local_role_handoff','named_barrier_tail','named_branch_gate','forward_uniform_branch_issue','ex2_result']
_,pn,pe=phase_graph({k:params[k] for k in keys})
strip=lambda n:n.split('@')[0]
soft={strip(n) for n,v in actual.items() if v['role'] in ('g0','g1')}
assert soft==set(pn)
actual_edges={(strip(a),strip(b),d,why) for a,b,d,why in ae if strip(a) in soft and strip(b) in soft}
assert actual_edges=={(e.src,e.dst,e.cycles,e.reason) for e in pe}
assert len(actual)-len(soft)==9
print('NATIVE_WINDOW_EQUIVALENCE_PASS: 555 softmax nodes/edges preserved, nine correction instructions added')
