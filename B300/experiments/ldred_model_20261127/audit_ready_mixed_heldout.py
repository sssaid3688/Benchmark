"""Independently verify every buffer and frozen prediction, including warmups."""
from pathlib import Path
import hashlib,json,re
from audit_ready_single import inspect_run
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
plan=json.loads((p/'ready_mixed_heldout_plan.json').read_text());vs={v['arm']:v for v in plan['variants']}
assert plan['independent_result_prediction']==38 and not plan['training_on_this_experiment']
assert sha((p/'ready_result_summary.json').read_bytes())==plan['uniform_summary_sha256']
assert sha((p/'ready_vector_candidate38_frozen.json').read_bytes())==plan['candidate38_source_sha256']
rows=json.loads((p/'ready_mixed_heldout_runs.json').read_text())
assert len(rows)==12 and sum(r['ordinary_launches'] for r in rows)==672
results=[];hashes={};checks=[]
for row in rows:
    cs,hs=inspect_run(row);hashes.update(hs);v=vs[row['arm']]
    assert sha((p/v['file']).read_bytes())==row['executable_sha256']==v['sha256']
    for c in cs:
        offset,phase=map(int,re.search(r'_o(\d+)_p(\d+)$',c['key']).groups())
        c.update(offset=offset,phase=phase)
        assert offset in [16,32] and phase in [0,1]
        if row['mode'] in ['forward','reverse']:
            assert c['mask']==1 and c['complete']==1
            predicted=v['gap']+(max(38,v['delay']) if v['wait'] else v['delay'])
            checks.append(dict(run=row['key'],key=c['key'],predicted=predicted,minimum=c['minimum'],median=c['median'],maximum=c['maximum'],
                               passed=abs(c['median']-predicted)<=1 and abs(c['minimum']-predicted)<=1))
    results.append(dict(run=row['key'],arm=row['arm'],mode=row['mode'],configs=cs))
    telemetry=[json.loads(s) for s in (p/(row['key']+'.telemetry.jsonl')).read_text().splitlines() if s]
    assert telemetry and all(not s['foreign'] for s in telemetry)
    print('READY_MIXED_HELDOUT_RAW_VERIFIED',row['key'],flush=True)
assert len(checks)==32
supported=all(c['passed'] for c in checks)
result=dict(status='PASS full output; frozen38 holdout '+('SUPPORTED conditionally' if supported else 'REJECTED'),
            ordinary_launches=672,all_raw_bytes_and_timestamps_verified=True,all_holdouts_passed=supported,
            independent_result_cycles=38,conditional_result_model_supported=supported,candidate_accepted_for_FA=False,
            checks=checks,runs=results,raw_sha256=hashes,plan_sha256=sha((p/'ready_mixed_heldout_plan.json').read_bytes()),
            full_FA_timing_used=False,SourceCounters=False,globaltimer=False,
            scope=plan['scope'])
f=p/'ready_mixed_heldout_summary.json';assert not f.exists();f.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ['runs','checks','raw_sha256']},indent=2))
print('MAX_MIN_ERROR',max(abs(c['minimum']-c['predicted']) for c in checks),'MAX_MEDIAN_ERROR',max(abs(c['median']-c['predicted']) for c in checks),flush=True)
