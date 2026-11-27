"""Only independently calibrated UTCBAR read edges may change the model."""
from pathlib import Path
from dataclasses import asdict
import hashlib,json
from pipeline_cycle_bound import evaluate,self_test
p=Path(__file__).resolve().parent
audit=json.loads((p/'mma_commit_read_runtime_artifact_audit.json').read_text())
assert all(x['all_8_runtime_configs_correct'] and not x['has_embedded_ptx'] for x in audit['variants'].values())
assert audit['conditional_commit_read_cycles']==12
params=json.loads((p/'pipeline_cycle_forward_branch.json').read_text())['parameters']
a,ea,ra=evaluate(params)
b,eb,rb=evaluate(dict(params,commit_operand_read=12))
assert a==b and not set(ea)-set(eb)
added=set(eb)-set(ea)
assert {(e.src,e.dst,e.lag,e.cycles) for e in added}=={
    ('mma:2df0','mma:2e20',0,12),('mma:2df0','mma:2f90',0,12),('mma:34f0','mma:2880',1,12)}
assert all(e.reason=='scoreboard_result:UTCBAR.2CTA.MULTICAST' for e in added)
assert ra['recurrence_cycles']==rb['recurrence_cycles']==772
self_test()
(p/'pipeline_cycle_commit_read.json').write_text(json.dumps(rb,indent=2)+'\n')
out=dict(status='PASS',added_edges=[asdict(e) for e in sorted(added,key=lambda e:(e.src,e.dst))],
         before_cycles=772,after_cycles=772,full_fa_time_used=False,
         artifact_audit_sha256=hashlib.sha256((p/'mma_commit_read_runtime_artifact_audit.json').read_bytes()).hexdigest(),
         interpretation='UTCBAR read release does not strengthen the existing recurrence: other dependencies already hide it. No TMEM store/fence parameter accepted from the new clock probes.')
(p/'commit_read_model_check.json').write_text(json.dumps(out,indent=2)+'\n')
print(json.dumps(out,indent=2))
