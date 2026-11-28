"""Validate full raw predicates/timestamps and frozen single-check predictions."""
from pathlib import Path
from collections import Counter,defaultdict
import hashlib,json,statistics,struct
p=Path(__file__).resolve().parent;sha=lambda b:hashlib.sha256(b).hexdigest()
def fnv(data):
    h=14695981039346656037
    for b in data:h=((h^b)*1099511628211)&((1<<64)-1)
    return str(h)
def inspect_run(row):
    folder=p/(row['key']+'_outputs');groups=defaultdict(list)
    for rec in row['records']:groups[rec['key']].append(rec)
    result=[];digests={}
    for key,records in groups.items():
        n,mask,complete=records[0]['windows'],records[0]['mask'],records[0]['complete']
        frame=struct.pack('<512I',*[complete if (mask>>(t//32))&1 else 0xffffffff for t in range(512)])*n
        expected_fnv=fnv(frame);size=len(frame)+n*32*8
        raw=(folder/(key+'.bin')).read_bytes();assert len(raw)==size*len(records)
        assert [r['rep'] for r in records]==list(range(len(records)))
        spans=[];warps=defaultdict(list);launches=[]
        for j,r in enumerate(records):
            assert (r['windows'],r['mask'],r['complete'])==(n,mask,complete)
            f=raw[j*size:j*size+len(frame)];c=raw[j*size+len(frame):(j+1)*size]
            assert f==frame and r['flags_fnv']==expected_fnv and fnv(c)==r['clocks_fnv']
            assert r['pass'] and r['warmup']==(row['mode']!='smoke' and j<10)
            ts=struct.unpack('<'+str(n*32)+'Q',c);ss=[]
            for it in range(n):
                for w in range(16):
                    a,b=ts[(it*16+w)*2:(it*16+w)*2+2]
                    if (mask>>w)&1:
                        assert 0<a<b and b-a<=1000000
                        ss.append(b-a)
                        if not r['warmup']:warps[w].append(b-a)
                    else:assert (a,b)==(0,0)
            assert min(ss)==r['min_span'] and max(ss)==r['max_span']
            if not r['warmup']:spans.extend(ss)
            launches.append(dict(rep=j,warmup=r['warmup'],minimum=min(ss),median=statistics.median(ss),maximum=max(ss)))
        result.append(dict(key=key,mask=mask,windows=n,complete=complete,
                           postwarm_windows=len(spans),minimum=min(spans),median=statistics.median(spans),maximum=max(spans),
                           histogram=dict(sorted(Counter(spans).items())),launches=launches,
                           by_warp={str(w):dict(minimum=min(v),median=statistics.median(v),maximum=max(v)) for w,v in warps.items()},
                           raw_file=folder.name+'/'+key+'.bin',raw_sha256=sha(raw),all_output_bytes_verified=True))
        digests[folder.name+'/'+key+'.bin']=sha(raw)
    return result,digests
def freeze_training(rows):
    dest=p/'ready_single_training_frozen.json';assert not dest.exists()
    got={};raw_hashes={}
    for row in rows:
        configs,digests=inspect_run(row);raw_hashes.update(digests)
        if row['mode']=='train':
            assert len(configs)==1 and configs[0]['mask']==1 and configs[0]['windows']==32
            got[row['arm']]=configs[0]
    assert set(got)=={'g1_early','g1_wait'}
    early,late=got['g1_early'],got['g1_wait'];L=late['median']-early['median']+1
    baseline=early['median']==2 and early['minimum']==2
    record=dict(status='Frozen independent training; heldouts have not launched',
                candidate_result_cycles=L,early_clock_baseline_pass=baseline,
                prediction={f'g{g}_{arm}':g+(L if arm=='wait' else 1) for g in [1,3,7] for arm in ['early','wait']},
                training=got,verified_training_and_smoke_raw_sha256=raw_hashes,
                plan_sha256=sha((p/'ready_single_plan.json').read_bytes()),
                candidate_accepted_for_FA=False,full_FA_timing_used=False,
                no_new_gpu_launch_after_training_before_this_record=True)
    dest.write_text(json.dumps(record,indent=2)+'\n')
    print('READY_SINGLE_TRAINING_FROZEN',json.dumps(dict(L=L,early_median=early['median'],late_median=late['median'],baseline_pass=baseline)),flush=True)
    return record
def audit_all():
    plan=json.loads((p/'ready_single_plan.json').read_text());frozen=json.loads((p/'ready_single_training_frozen.json').read_text())
    assert sha((p/'ready_single_plan.json').read_bytes())==frozen['plan_sha256']
    rows=json.loads((p/'ready_single_runs.json').read_text());assert len(rows)==20
    assert sum(r['ordinary_launches'] for r in rows)==1492
    summaries=[];raw_hashes={};checks=[]
    for row in rows:
        configs,digests=inspect_run(row);raw_hashes.update(digests)
        if row['mode'] in ('forward','reverse'):
            for c in configs:
                if c['mask']!=1:continue
                expected=frozen['prediction'][row['arm']]
                checks.append(dict(run=row['key'],arm=row['arm'],key=c['key'],prediction=expected,
                                   median=c['median'],minimum=c['minimum'],maximum=c['maximum'],
                                   median_error=c['median']-expected,minimum_error=c['minimum']-expected,
                                   passed=abs(c['median']-expected)<=plan['heldout']['median_tolerance_cycles'] and abs(c['minimum']-expected)<=plan['heldout']['minimum_tolerance_cycles']))
        summaries.append(dict(run=row['key'],arm=row['arm'],mode=row['mode'],configs=configs))
        telemetry=[json.loads(s) for s in (p/(row['key']+'.telemetry.jsonl')).read_text().splitlines() if s]
        assert telemetry and all(not s['foreign'] for s in telemetry)
        print('READY_SINGLE_RAW_VERIFIED',row['key'],flush=True)
    assert len(checks)==24
    accepted=frozen['early_clock_baseline_pass'] and all(c['passed'] for c in checks)
    result=dict(status='PASS full outputs; clock/holdout identification '+('SUPPORTED conditionally' if accepted else 'REJECTED'),
                ordinary_launches=1492,all_outputs_and_timestamps_verified=True,all_one_warp_holdouts_passed=all(c['passed'] for c in checks),
                early_clock_baseline_pass=frozen['early_clock_baseline_pass'],candidate_result_cycles=frozen['candidate_result_cycles'],
                single_instruction_identification_supported=accepted,candidate_accepted_for_FA=False,
                checks=checks,runs=summaries,raw_sha256=raw_hashes,plan_sha256=frozen['plan_sha256'],
                frozen_training_sha256=sha((p/'ready_single_training_frozen.json').read_bytes()),
                full_FA_timing_used=False,globaltimer=False,SourceCounters=False,
                limitations=['Uniform-address independent check, no native mixed queue/arbitration load.',
                             'Multiwarp cases are diagnostics; no universal latency claim.',
                             'A supported control model still needs transfer scrutiny before FA adoption.'])
    dest=p/'ready_single_summary.json';assert not dest.exists();dest.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps({k:v for k,v in result.items() if k not in ['runs','raw_sha256','checks']},indent=2))
    print(json.dumps(checks,indent=2))
if __name__=='__main__':audit_all()
