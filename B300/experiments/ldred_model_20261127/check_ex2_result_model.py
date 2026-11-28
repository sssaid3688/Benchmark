"""Transfer independently measured EX2 result latency to native scoreboard edges.

The transfer is conditional: this is not a new full-pipeline timing fit.
Read-release latency and undocumented scheduler policies remain unspecified.
"""
from pathlib import Path
from dataclasses import asdict
import hashlib, json
from pipeline_cycle_bound import evaluate, self_test

p = Path(__file__).resolve().parent
primitive = p / 'primitive_microbench_try0.fit.json'
fits = json.loads(primitive.read_text())
cal = [r for r in fits if r['op']=='EX2' and r['ilp']==1 and r['warps']==1]
assert len(cal)==1 and cal[0]['slope']==14 and cal[0]['adjacent_slopes']==[14,14]
assert all(r==0 for r in cal[0]['residual_cycles'])
params = json.loads((p / 'pipeline_cycle_commit_read.json').read_text())['parameters']
nodes0, edges0, result0 = evaluate(params)
nodes1, edges1, result1 = evaluate(dict(params, ex2_result=14))
assert nodes0 == nodes1 and not set(edges0)-set(edges1)
added = sorted(set(edges1)-set(edges0), key=lambda e:(e.src,e.dst))
assert len(added)==32
assert all(e.cycles==14 and e.reason=='scoreboard_result:MUFU.EX2' for e in added)
assert all(nodes1[e.src]['asm'].startswith('MUFU.EX2 ') for e in added)
assert result0['recurrence_cycles']==772
assert result1['recurrence_cycles'] >= result0['recurrence_cycles']
self_test()
(p / 'pipeline_cycle_ex2_result.json').write_text(json.dumps(result1, indent=2)+'\n')
report = dict(status='PASS; EX2 result-latency transfer remains an explicit assumption',
    calibration_sha256=hashlib.sha256(primitive.read_bytes()).hexdigest(),
    calibration=dict(op='EX2',ilp=1,warps=1,dependent_result_cycles=14),
    added_edges=[asdict(e) for e in added],
    omitted_predicated_origins=['g0:9ea0 @P0 MUFU.EX2', 'g1:9ea0 @P0 MUFU.EX2'],
    before_cycles=result0['recurrence_cycles'], after_cycles=result1['recurrence_cycles'],
    full_fa_timing_used=False,
    interpretation='Use only unpredicated native scoreboard result dependencies. Two conditional origins are omitted optimistically. Do not add 14 cycles to every EX2 instruction or sum this bound with resource demand.')
(p / 'ex2_result_model_check.json').write_text(json.dumps(report, indent=2)+'\n')
print('EX2_MODEL_CHECK_PASS', len(added), 'edges;',report['before_cycles'], '->', report['after_cycles'])
