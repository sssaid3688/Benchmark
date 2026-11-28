"""Recompute the softmax phase relaxation with independent EX2 latency."""
from pathlib import Path
import json
from softmax_phase_bound import solve

p=Path(__file__).resolve().parent
old=json.loads((p/'softmax_phase_forward_branch.json').read_text())
keep={'tmem_load_result','score_pair_result','local_role_handoff','named_barrier_tail',
      'assume_immediate_named_join','named_branch_gate','forward_uniform_branch_issue'}
params={k:v for k,v in old['parameters'].items() if k in keep}
params['ex2_result']=14
result=solve(45, old['ports'], old['coupled_packed_max'], params)
(p/'softmax_phase_ex2_result.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ('timeline','response')},indent=2))
