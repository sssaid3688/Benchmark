"""Supplemental exact-empty-row review. Never rewrite original eligibility."""
import copy,json,sys
from pathlib import Path
from prepare import H,P,sha,save
sys.path.insert(0,str(P))
from idle_resident_monitor import assess

def review(f):
    r=json.loads(f.read_text());out=f.parent
    row=dict(directory=out.name,result_sha256=sha(f),original_eligible=r['eligible'],admitted=r['eligible'],
             status='ORIGINAL_PASS' if r['eligible'] else 'ORIGINAL_EXCLUSION_RETAINED')
    if r['eligible'] or r['observation']['labels']!=['PROCESS_ACTIVITY_OBSERVATION_UNKNOWN']:return row
    wp=out/'worker/run.json';w=json.loads(wp.read_text());assert sha(wp)==r['worker_record_sha256']
    if not w['finite'] or not w['repeat_bitwise_equal']:return row
    if w['phase']!='smoke' and (w['status']!='CAPTURE_COMPLETE' or not w['post_capture_same']):return row
    samples=[json.loads(s) for s in (out/'profile/telemetry.jsonl').read_text().splitlines()]
    process=json.loads((out/'profile/status.json').read_text());reference={}
    for i,s in enumerate(samples):
        if s.get('pmon',{}).get('recognized_header') and s.get('pmon_returncode')==0 and not s.get('pmon_stderr'):
            for line in s.get('pmon_raw','').splitlines():
                t=tuple(line.split())
                if t==('0',)+('-',)*11:reference[t]=i
    scope=[i for i,s in enumerate(samples) if s['query_end_ns']>=process['process_start_ns'] and s['query_start_ns']<=process['process_stop_ns']+1_000_000_000]
    missing=[i for i in scope if not samples[i].get('pmon',{}).get('recognized_header')]
    patched=copy.deepcopy(samples);matches=[]
    for i in missing:
        s=samples[i];lines=[l for l in s.get('pmon_raw','').splitlines() if l.strip()];t=tuple(lines[0].split()) if len(lines)==1 else ()
        if t in reference and s.get('pmon_returncode')==0 and not s.get('pmon_stderr') and not s.get('foreign') and not s.get('pmon',{}).get('pids'):
            patched[i]['pmon']['recognized_header']=True;matches.append(dict(index=i,reference=reference[t],tokens=list(t)))
    if missing and len(matches)==len(missing):
        obs=assess(patched,process['process_start_ns'],process['process_stop_ns'])
        if obs['labels']==['NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'] and len(obs['configured_clock_power'])==1:
            row.update(status='PASS_EXACT_EMPTY_ROW_SCHEMA_REVIEW',admitted=True,matches=matches,reviewed_observation=obs,
                       worker_sha256=sha(wp),telemetry_sha256=sha(out/'profile/telemetry.jsonl'),
                       basis='Exact GPU0 plus eleven dashes, matching header-validated empty row in same run; zero return, no stderr, no foreign app or pmon PID. Original full process window plus 1s padding retained. Sampling does not prove exclusive execution.')
    return row

if __name__=='__main__':
    rows=[review(f) for f in sorted(H.glob('*/result.json')) if f.parent.name.startswith(('smoke_','identity_','perf_','counters_'))]
    save(H/'observation_review.json',dict(status='COMPLETE_FOR_EXISTING_RESULTS',reviewer_sha256=sha(__file__),rows=rows))
    print(json.dumps(dict(rows=len(rows),admitted=sum(r['admitted'] for r in rows),excluded=[r['directory'] for r in rows if not r['admitted']]),indent=2))
