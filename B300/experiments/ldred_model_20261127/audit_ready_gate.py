"""Independent full-output audit and prospective branch-gated holdout checks."""
from pathlib import Path
import hashlib,json
from audit_ready_single import inspect_run
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
plan=json.loads((p/'ready_gate_plan.json').read_text());protocol=json.loads((p/'ready_gate_training_plan.json').read_text())
frozen=json.loads((p/'ready_gate_training_frozen.json').read_text());variants={v['arm']:v for v in plan['variants']}
assert sha((p/'ready_gate_plan.json').read_bytes())==protocol['static_plan_sha256']
assert sha((p/'ready_gate_training_plan.json').read_bytes())==frozen['training_plan_sha256']
rows=json.loads((p/'ready_gate_runs.json').read_text());assert len(rows)==26
assert sum(r['ordinary_launches'] for r in rows)==2012
results=[];hashes={};checks=[]
for row in rows:
    configs,digests=inspect_run(row);hashes.update(digests)
    v=variants[row['arm']]
    if row['mode'] in ('forward','reverse'):
        for c in configs:
            if c['mask']!=1:continue
            L=1 if v['bypass'] else frozen['candidate_result_cycles']
            expected=v['gap']+L+2+(10 if v['taken'] else 1)
            old=v['gap']+1+2+(10 if v['taken'] else 1)
            checks.append(dict(run=row['key'],key=c['key'],arm=row['arm'],prediction=expected,old_L1_prediction=old,
                               minimum=c['minimum'],median=c['median'],maximum=c['maximum'],
                               passed=abs(c['median']-expected)<=1 and abs(c['minimum']-expected)<=1,
                               old_L1_passed=abs(c['median']-old)<=1 and abs(c['minimum']-old)<=1))
    results.append(dict(run=row['key'],arm=row['arm'],mode=row['mode'],configs=configs))
    telemetry=[json.loads(s) for s in (p/(row['key']+'.telemetry.jsonl')).read_text().splitlines() if s]
    assert telemetry and all(not s['foreign'] for s in telemetry)
    print('READY_GATE_FULL_RAW_VERIFIED',row['key'],flush=True)
assert len(checks)==32
supported=frozen['fixed_baseline_pass'] and frozen['independent_branch_estimates_agree'] and all(c['passed'] for c in checks)
result=dict(status='PASS full output; frozen gated identification '+('SUPPORTED conditionally' if supported else 'REJECTED'),
            ordinary_launches=2012,all_outputs_and_timestamps_verified=True,candidate_result_cycles=frozen['candidate_result_cycles'],
            fixed_baseline_pass=frozen['fixed_baseline_pass'],independent_branch_estimates_agree=frozen['independent_branch_estimates_agree'],
            all_formal_single_warp_holdouts_passed=all(c['passed'] for c in checks),conditional_identification_supported=supported,
            previous_L1_transfer_supported=all(c['old_L1_passed'] for c in checks),candidate_accepted_for_FA=False,
            checks=checks,runs=results,raw_sha256=hashes,static_plan_sha256=protocol['static_plan_sha256'],
            frozen_training_sha256=sha((p/'ready_gate_training_frozen.json').read_bytes()),
            full_FA_timing_used=False,globaltimer=False,SourceCounters=False,
            limitations=['Result is a conditional PHASECHK-to-SEL chain under ready uniform-address conditions.',
                         'Multiwarp contention is diagnostic, not a universal same-latency claim.',
                         'Transfer to native mixed FA context requires explicit assumptions; this audit does not update FA.'])
dest=p/'ready_gate_summary.json';assert not dest.exists();dest.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ['checks','runs','raw_sha256']},indent=2))
print(json.dumps(checks,indent=2))
