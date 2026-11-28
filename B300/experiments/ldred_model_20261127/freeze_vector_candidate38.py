"""Secondary prospective prediction; never rewrite the failed original36 test."""
from pathlib import Path
import hashlib,json
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
mixed=json.loads((p/'ready_mixed_summary.json').read_text())
assert mixed['all_raw_bytes_and_timestamps_verified'] and not mixed['all_holdouts_passed']
assert not (p/'ready_vector_v2_runs.json').exists()
assert not list(p.glob('ready_vector_v2_*_outputs'))
plan=json.loads((p/'ready_mixed_plan.json').read_text());vs={v['arm']:v for v in plan['variants']}
candidates=[]
for row in mixed['runs']:
    if row['mode'] not in ['forward','reverse']:continue
    v=vs[row['arm']]
    for c in row['configs']:
        if v['wait']:
            assert c['minimum']==c['median']==c['maximum']
            candidates.append(c['median']-v['gap'])
        else:assert c['minimum']==c['median']==c['maximum']==v['gap']+v['delay']
assert set(candidates)=={38}
record=dict(status='PROSPECTIVE secondary38 prediction frozen before vector-v2 GPU launches',
            candidate_cycles=38,mixed_derivation='All completed mixed waiting windows minus start gap equal38; early controls match explicit spacing.',
            mixed_original36_test='REJECTED and preserved unchanged',original_vector36_test='Remains the primary declared transfer test; reported separately.',
            mixed38_evidence_status='Exploratory derivation, not an independent heldout success',
            vector38_role='New-address-form prospective validation, not a single-variable contrast between address families.',
            formula='early=gap+producer_delay; wait=gap+max(38,producer_delay)',minimum_and_median_tolerance_cycles=1,
            raw_output_validation_required=True,no_outlier_discard=True,no_further_retuning=True,
            vector_plan_sha256=sha((p/'ready_vector_v2_plan.json').read_bytes()),
            mixed_summary_sha256=sha((p/'ready_mixed_summary.json').read_bytes()),
            full_FA_timing_used=False,candidate_accepted_for_FA=False)
f=p/'ready_vector_candidate38_frozen.json';assert not f.exists();f.write_text(json.dumps(record,indent=2)+'\n')
print('VECTOR38_SECONDARY_FROZEN; original36 tests preserved')
