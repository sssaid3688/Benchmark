"""Report original36 failures separately from prospective38 validation."""
from pathlib import Path
import hashlib,json
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
frozen=json.loads((p/'ready_vector_candidate38_frozen.json').read_text())
assert frozen['candidate_cycles']==38
assert sha((p/'ready_vector_v2_plan.json').read_bytes())==frozen['vector_plan_sha256']
assert sha((p/'ready_mixed_summary.json').read_bytes())==frozen['mixed_summary_sha256']
mixed=json.loads((p/'ready_mixed_summary.json').read_text())
vector=json.loads((p/'ready_vector_v2_summary.json').read_text())
held=json.loads((p/'ready_mixed_heldout_summary.json').read_text())
assert all(d['all_raw_bytes_and_timestamps_verified'] and not d['full_FA_timing_used'] for d in [mixed,vector,held])
vs={v['arm']:v for v in json.loads((p/'ready_vector_v2_plan.json').read_text())['variants']}
checks=[]
for row in vector['runs']:
    if row['mode'] not in ['forward','reverse']:continue
    v=vs[row['arm']]
    for c in row['configs']:
        predicted=v['gap']+(max(38,v['delay']) if v['wait'] else v['delay'])
        checks.append(dict(run=row['key'],key=c['key'],prediction=predicted,
                           minimum=c['minimum'],median=c['median'],maximum=c['maximum'],
                           passed=abs(c['minimum']-predicted)<=1 and abs(c['median']-predicted)<=1))
assert len(checks)==64
result=dict(status='Independent address-result validation; original failures retained',
            original_uniform36_mixed_transfer_passed=mixed['all_holdouts_passed'],
            original_uniform36_vector_transfer_passed=vector['all_holdouts_passed'],
            prospective_vector38_passed=all(c['passed'] for c in checks),
            prospective_mixed38_new_conditions_passed=held['all_holdouts_passed'],
            address_result_cycles=38,uniform_result_cycles=36,
            conditional_address38_supported=all(c['passed'] for c in checks) and held['all_holdouts_passed'],
            total_launches=sum(d['ordinary_launches'] for d in [mixed,vector,held]),
            prospective_formal_configurations=64+len(held['checks']),
            all_raw_bytes_verified=True,vector_secondary_checks=checks,
            source_sha256={n:sha((p/n).read_bytes()) for n in ['ready_vector_candidate38_frozen.json','ready_mixed_summary.json',
                          'ready_vector_v2_summary.json','ready_mixed_heldout_summary.json']},
            candidate_accepted_for_FA=False,full_FA_timing_used=False,
            limitations=['Two address scaffolds differ outside timing; the cross-family difference is not a one-bit A/B causal decomposition.',
                         'Each timing pair changes only the end-clock wait bit; native mixed execution and frequency transfer remain conditional.',
                         'The new38 result is distinct from the older rejected38 unrolled-flow model and local-role handoff38.',
                         'Probe producer gaps2/3/7; native first-observation distances>=2. One native producer gap1 with later observation is an additional transfer assumption.'])
f=p/'ready_address38_validation.json';assert not f.exists();f.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ['vector_secondary_checks','source_sha256']},indent=2))
