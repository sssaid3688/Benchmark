"""All bytes, all internal windows, frozen predictions; no FA timings."""
from pathlib import Path
import hashlib,json
from audit_ready_single import inspect_run
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
plan=json.loads((p/'ready_result_plan.json').read_text());vs={v['arm']:v for v in plan['variants']}
frozen=json.loads((p/'ready_result_training_frozen.json').read_text());assert frozen['plan_sha256']==sha((p/'ready_result_plan.json').read_bytes())
rows=json.loads((p/'ready_result_runs.json').read_text());assert len(rows)==38 and sum(r['ordinary_launches'] for r in rows)==1024
results=[];hashes={};checks=[]
for row in rows:
    cs,hs=inspect_run(row);hashes.update(hs);v=vs[row['arm']]
    if row['mode'] in ['forward','reverse']:
        for c in cs:
            assert c['mask']==1
            predicted=v['gap']+(max(frozen['candidate_result_cycles'],v['delay']) if v['wait'] else v['delay'])
            checks.append(dict(run=row['key'],key=c['key'],predicted=predicted,minimum=c['minimum'],median=c['median'],maximum=c['maximum'],
                               passed=abs(c['median']-predicted)<=1 and abs(c['minimum']-predicted)<=1))
    results.append(dict(run=row['key'],arm=row['arm'],mode=row['mode'],configs=cs))
    telemetry=[json.loads(s) for s in (p/(row['key']+'.telemetry.jsonl')).read_text().splitlines() if s]
    assert telemetry and all(not s['foreign'] for s in telemetry)
    print('READY_RESULT_RAW_VERIFIED',row['key'],flush=True)
assert len(checks)==48
supported=frozen['early_baseline_pass'] and all(c['passed'] for c in checks)
result=dict(status='PASS full output; frozen result model '+('SUPPORTED conditionally' if supported else 'REJECTED'),
            ordinary_launches=1024,all_raw_bytes_and_timestamps_verified=True,all_holdouts_passed=all(c['passed'] for c in checks),
            early_baseline_pass=frozen['early_baseline_pass'],candidate_result_cycles=frozen['candidate_result_cycles'],
            conditional_result_model_supported=supported,candidate_accepted_for_FA=False,checks=checks,runs=results,raw_sha256=hashes,
            plan_sha256=frozen['plan_sha256'],frozen_training_sha256=sha((p/'ready_result_training_frozen.json').read_bytes()),
            full_FA_timing_used=False,SourceCounters=False,globaltimer=False,
            scope='Ready-state, uniform address, producer delay2/3, same-SM clock64 and single active warp; native mixed-context transfer not proven')
f=p/'ready_result_summary.json';assert not f.exists();f.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ['runs','checks','raw_sha256']},indent=2))
print(json.dumps(checks,indent=2))
