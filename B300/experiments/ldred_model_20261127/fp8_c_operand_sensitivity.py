"""HYPOTHETICAL resource sharing, not an accepted hardware parameter.

The operand-only probe finds interference but does not identify its physical
cause or a universal service cost. This asks whether widths1/2 would matter.
"""
from pathlib import Path
import json,re
from collections import Counter
import softmax_phase_bound as phase
from pipeline_cycle_bound import build
from pipeline_modulo_solver import reservations
p=Path(__file__).resolve().parent
old=json.loads((p/'softmax_phase_ex2_result.json').read_text())
keep={'tmem_load_result','score_pair_result','local_role_handoff','named_barrier_tail',
      'assume_immediate_named_join','named_branch_gate','forward_uniform_branch_issue','ex2_result'}
params={k:v for k,v in old['parameters'].items() if k in keep}
def register_c(asm):
    op=re.sub(r'^@!?[A-Z0-9]+\s+','',asm)
    return op.startswith('F2FP.') and op.rsplit(',',1)[1].strip()!='RZ'
nodes,_=build(json.loads((p/'pipeline_cycle_ex2_result.json').read_text())['parameters'])
selected={n:v for n,v in nodes.items() if register_c(v['asm'])}
assert Counter(v['role'] for v in selected.values())=={'g0':16,'g1':16}
records=[]
for width in [1,2]:
    def changed(asm,coupled):
        r=reservations(asm,coupled)
        if register_c(asm):r.append(('packed_max_shared',width))
        return r
    phase.reservations=changed
    result=phase.solve(45,True,True,params)
    result.update(hypothetical_only=True,accepted_hardware_parameter=False,
        hypothetical_extra_shared_resource_width=width,full_fa_timing_used=False,
        selected_native_pcs=sorted(selected),inherited_proven_phase_lower_bound=old['conditional_lower_bound'],
        combined_conditional_phase_lower_bound=max(old['conditional_lower_bound'],result['conditional_lower_bound']))
    (p/f'fp8_c_operand_hypothesis_width{width}.json').write_text(json.dumps(result,indent=2)+'\n',newline='\n')
    row={k:result[k] for k in ['hypothetical_extra_shared_resource_width','status','conditional_lower_bound','combined_conditional_phase_lower_bound','feasible_phase_cycles']}
    records.append(row);print(json.dumps(row),flush=True)
phase.reservations=reservations
(p/'fp8_c_operand_sensitivity.json').write_text(json.dumps(dict(status='HYPOTHETICAL ONLY; no parameter accepted',
    selected_count=len(selected),results=records,full_fa_timing_used=False),indent=2)+'\n',newline='\n')
