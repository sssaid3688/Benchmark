"""Offline, narrowly scoped review of one final headerless empty pmon row.

Never edits telemetry, old result/gates, or the monitor. No GPU capture/query.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from decimal import Decimal

P=Path(__file__).resolve().parent

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def write(p,x):Path(p).write_text(json.dumps(x,indent=2)+'\n')

def qualifies(row):
    reasons=[]
    if 'error' in row:reasons.append('sample_error')
    if row.get('pmon_returncode')!=0:reasons.append('pmon_returncode_not_zero')
    if row.get('pmon_stderr')!='':reasons.append('nonempty_or_missing_stderr')
    raw=row.get('pmon_raw','')
    lines=[s.strip() for s in raw.splitlines() if s.strip()]
    if len(lines)!=1 or lines[0].split()!=['0']+['-']*11:reasons.append('not_exact_one_gpu0_plus_11_dashes')
    if row.get('pmon')!={'recognized_header':False,'pids':{}}:reasons.append('not_exact_original_empty_unrecognized_parse')
    try:
        if Decimal(row['gpu'].split(',')[0].strip())!=0:reasons.append('global_GPU_utilization_not_zero')
    except Exception:reasons.append('missing_or_invalid_global_utilization')
    for key in ['foreign','foreign_active_pids','foreign_idle_resident_pids','foreign_unknown_pids']:
        if row.get(key)!=[]:reasons.append('not_empty_'+key)
    owned=row.get('owned_process_start_ticks')
    if not isinstance(owned,dict) or not owned or any(not str(k).isdigit() or not isinstance(v,int) or v<=0 for k,v in owned.items()):
        reasons.append('invalid_owned_process_identity');owned={}
    apps=row.get('apps')
    if not isinstance(apps,list):reasons.append('missing_apps')
    else:
        for app in apps:
            m=re.fullmatch(r'(\d+), \[No data\]',app)
            if not m or m[1] not in {str(k) for k in owned}:reasons.append('app_is_not_owned_no_data_context')
    if not isinstance(row.get('query_start_ns'),int) or not isinstance(row.get('query_end_ns'),int) or row.get('query_end_ns',0)<=row.get('query_start_ns',0):
        reasons.append('invalid_query_window')
    return dict(qualifies=not reasons,rejections=reasons)

def fixtures():
    row=dict(pmon_returncode=0,pmon_stderr='',pmon_raw=' 0 '+' - '*11+'\n',
        pmon=dict(recognized_header=False,pids={}),gpu='0, 2032, 3996, 100, 30, 2',foreign=[],
        foreign_active_pids=[],foreign_idle_resident_pids=[],foreign_unknown_pids=[],
        owned_process_start_ticks={'5':100},apps=['5, [No data]'],query_start_ns=100,query_end_ns=200)
    cases=[('owned_no_data',row,True),('no_apps',dict(row,apps=[]),True)]
    for name,patch in [
        ('gpu1',{'gpu':'1, 2032'}),('wrong_GPU',{'pmon_raw':'1 '+'- '*11}),
        ('field_count',{'pmon_raw':'0 '+'- '*10}),('second_line',{'pmon_raw':row['pmon_raw']+row['pmon_raw']}),
        ('error',{'error':'bad'}),('rc',{'pmon_returncode':1}),('stderr',{'pmon_stderr':'warning'}),
        ('foreign',{'foreign':['6, worker']}),('foreign_pmon',{'foreign_active_pids':[6]}),
        ('unknown',{'foreign_unknown_pids':[6]}),('foreign_app',{'apps':['6, [No data]']}),
        ('live_named_app',{'apps':['5, python']}),('unknown_ownership',{'owned_process_start_ticks':{}}),
        ('numeric_pid',{'pmon_raw':'0 5 '+'- '*10}),('recognized',{'pmon':{'recognized_header':True,'pids':{}}}),
        ('parsed_pid',{'pmon':{'recognized_header':False,'pids':{'6':{'sm':1}}}}),
        ('no_gpu',{'gpu':'not a number'}),('bad_timestamp',{'query_end_ns':99})]:
        cases.append((name,dict(row,**patch),False))
    results=[]
    for name,value,expected in cases:
        before=json.dumps(value,sort_keys=True);actual=qualifies(value)
        assert actual['qualifies']==expected,(name,actual)
        assert json.dumps(value,sort_keys=True)==before
        results.append(dict(name=name,expected=expected,actual=actual))
    return dict(status='PASS_CPU_FIXTURES',count=len(results),cases=results)

def nsys_order(source,out,rows,indices,nsys):
    report=source/'capture.nsys-rep';db=source/'capture.sqlite'
    if not report.exists() or not db.exists():return dict(status='NO_NSYS_ALIGNMENT_AVAILABLE',measured_capture_order_proven=False)
    target=out/'normalized.sqlite'
    with (out/'normalize_export.log').open('w') as log:
        subprocess.run([nsys,'export','--type=sqlite','--ts-normalize=true','--output',str(target),str(report)],stdout=log,stderr=subprocess.STDOUT,check=True)
    def extract(path):
        with sqlite3.connect(f'file:{path.as_posix()}?mode=ro',uri=True) as con:
            ks=con.execute('select start,end from CUPTI_ACTIVITY_KIND_KERNEL order by start').fetchall()
            epochs=con.execute('select utcEpochNs from TARGET_INFO_SESSION_START_TIME').fetchall()
            return ks,epochs
    raw,epoch=extract(db);norm,norm_epoch=extract(target)
    assert len(epoch)==1 and len(raw)==len(norm)>0
    offsets={b-a for x,y in zip(raw,norm) for a,b in zip(x,y)}
    assert len(offsets)==1 and next(iter(offsets))==epoch[0][0]
    last=max(y for x,y in norm);details=[]
    # state.time was recorded inside the enclosing query_start/end interval.
    # Treat its entire query duration as an uncertainty allowance. Do not
    # compare NSYS relative timestamps directly against time.monotonic_ns.
    wall_offsets=[]
    for row in rows:
        if isinstance(row.get('time'),(int,float)):
            unix=int(Decimal(str(row['time']))*1_000_000_000)
            wall_offsets.append((unix-row['query_end_ns'],unix-row['query_start_ns']))
    interval_intersection=[max(x[0] for x in wall_offsets),min(x[1] for x in wall_offsets)]
    stable=interval_intersection[0]<=interval_intersection[1]
    for index in indices:
        row=rows[index];unix=int(Decimal(str(row['time']))*1_000_000_000)
        duration=row['query_end_ns']-row['query_start_ns']
        lower=unix-duration
        details.append(dict(sample_index=index,query_wall_start_lower_bound_ns=lower,
            last_measured_kernel_end_utc_ns=last,minimum_query_after_kernel_seconds=(lower-last)/1e9,
            query_after_last_measured_kernel=stable and lower>last,
            minimum_margin_after_optional_one_second_pmon_lookback_seconds=(lower-last)/1e9-1,
            caveat='The one-second pmon lookback is a conservative descriptive allowance, not a proven hardware sampling boundary.'))
    return dict(status='NSYS_NORMALIZED_EXPORT_CROSSCHECKED',normalized_sqlite_sha256=sha(target),
        raw_sqlite_sha256=sha(db),report_sha256=sha(report),kernel_count=len(raw),
        UTC_offset_ns=epoch[0][0],normalized_offset_matches_capture_epoch=True,
        wall_to_monotonic_offset_interval_intersection_ns=interval_intersection,
        sampled_wall_monotonic_alignment_consistent=stable,rows=details,
        measured_capture_order_proven=stable and all(x['query_after_last_measured_kernel'] for x in details),
        source='https://docs.nvidia.com/nsight-systems/UserGuide/index.html#cli-export-command-switch-options',
        scope='Timestamped query occurs after measured kernel interval; does not establish exclusivity during capture.')

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--source',type=Path,nargs='*',default=[])
    ap.add_argument('--out-dir',type=Path,required=True)
    ap.add_argument('--nsys',default='/usr/local/bin/nsys')
    ap.add_argument('--normalize-nsys',action='store_true')
    a=ap.parse_args();assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    from idle_resident_monitor import assess
    write(a.out_dir/'fixtures.json',fixtures());reports=[]
    for number,source in enumerate(a.source):
        target=a.out_dir/f'{number}_{source.name}';target.mkdir()
        paths=[source/'telemetry.jsonl',source/'result.json',P/'idle_resident_monitor.py']
        paths.extend(p for p in [source/'capture.sqlite',source/'capture.nsys-rep'] if p.exists())
        before={str(p):sha(p) for p in paths}
        rows=[json.loads(x) for x in paths[0].read_text().splitlines()]
        original=json.loads(paths[1].read_text());old=original['observation']
        missing=[i for i,row in enumerate(rows) if not row.get('pmon',{}).get('recognized_header')]
        reviews=[dict(index=i,last_sample=i==len(rows)-1,**qualifies(rows[i])) for i in missing]
        # Bound the exception to exactly one FINAL sample, never arbitrary
        # missing-header holes throughout a performance run.
        accepted=[x['index'] for x in reviews if x['qualifies'] and x['last_sample'] and len(missing)==1]
        revised=copy.deepcopy(rows)
        for i in accepted:revised[i]['pmon']['recognized_header']=True
        if 'process_start_ns' in original and 'process_stop_ns' in original:
            start,stop=original['process_start_ns'],original['process_stop_ns']
            scope='Same saved whole-profiled-process start/stop boundaries as original result'
            reproduced=assess(rows,start,stop)
            assert reproduced==old,'Existing assess must reproduce old observation exactly'
        else:
            start,stop=rows[0]['query_start_ns'],rows[-1]['query_end_ns']
            scope='Entire saved monitoring session including prelaunch gap; original exact process boundaries were not persisted'
            reproduced=None
        new=assess(revised,start,stop)
        # An absent clock observation cannot be promoted to a stable config.
        stable_clocks=all('clock_config' in x for x in revised) and len({x['clock_config']['value'] for x in revised})==1
        qualifies_review=bool(accepted) and stable_clocks and new['labels']==['NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES']
        alignment=nsys_order(source,target,rows,accepted,a.nsys) if a.normalize_nsys and accepted else dict(status='NOT_REQUESTED_OR_NO_ACCEPTED_SAMPLE',measured_capture_order_proven=False)
        after={str(p):sha(p) for p in paths};assert before==after
        record=dict(source=str(source),status='REVIEWED_HEADERLESS_FINAL_IDLE_ROW' if qualifies_review else 'NOT_PROMOTED',
            original_observation=old,original_eligibility=original.get('eligible_for_observed_gap_comparison'),
            original_assessment_reproduced=reproduced,individual_reviews=reviews,accepted_sample_indices=accepted,
            new_independent_assessment=new,review_scope=scope,all_saved_samples_have_same_clock_config=stable_clocks,
            new_reviewed_sampled_no_foreign_observation=qualifies_review,nsys_order=alignment,
            input_sha256_before=before,input_sha256_after=after,raw_inputs_unchanged=True,
            policy='Only one final rc0/stderr-empty GPU0+11dash pmon row, global-util0, no foreign lists, no pmon pids, and only owned No-data contexts or empty apps.',
            limitation='This reclassifies a narrowly recognized empty observation, not GPU exclusivity or clean performance. It does not erase old UNKNOWN or change gates. Nonzero-util, unknown apps, malformed rows, other errors, insufficient coverage, and foreign activity remain excluded.')
        write(target/'review.json',record);reports.append(record)
    write(a.out_dir/'report.json',dict(status='CPU_REASSESSMENT_COMPLETE',script_sha256=sha(__file__),GPU_launches=0,reviews=reports))
    print(json.dumps([dict(source=r['source'],status=r['status'],accepted=r['accepted_sample_indices'],after_kernel=r['nsys_order']['measured_capture_order_proven']) for r in reports],indent=2))

if __name__=='__main__':main()
