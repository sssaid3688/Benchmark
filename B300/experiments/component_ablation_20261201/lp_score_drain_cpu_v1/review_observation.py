"""Preserve original labels and review only missing observations after GPU work."""
import hashlib
import copy
import json
from pathlib import Path
import sys

H=Path(__file__).resolve().parent;P=H.parent
sys.path.insert(0,str(P))
from idle_resident_monitor import assess
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def review(f):
    r=json.loads(f.read_text());out=f.parent
    row=dict(directory=out.name,result_sha256=sha(f),original_eligible=r['eligible'],admitted=r['eligible'],status='ORIGINAL_PASS' if r['eligible'] else 'ORIGINAL_EXCLUSION_RETAINED')
    if r['eligible'] or r['observation']['labels']!=['PROCESS_ACTIVITY_OBSERVATION_UNKNOWN']:return row
    worker_path=out/'worker/run.json';worker=json.loads(worker_path.read_text())
    assert sha(worker_path)==r['worker_json_sha256']
    if worker['status']!='CAPTURE_COMPLETE' or not worker['post_capture_same']:return row
    samples=list(map(json.loads,(out/'profile/telemetry.jsonl').read_text().splitlines()))
    process=json.loads((out/'profile/status.json').read_text())
    # An exact empty data row can occasionally be emitted without the header.
    # Recognize it only by matching an already header-validated empty row from
    # this same run, and only with no foreign compute-app PID in that sample.
    reference={}
    for i,s in enumerate(samples):
        if s.get('pmon',{}).get('recognized_header') and s.get('pmon_returncode')==0 and not s.get('pmon_stderr'):
            for line in s.get('pmon_raw','').splitlines():
                tokens=tuple(line.split())
                if tokens==('0',)+('-',)*11:reference[tokens]=i
    scope_indices=[i for i,s in enumerate(samples) if s['query_end_ns']>=process['process_start_ns'] and s['query_start_ns']<=process['process_stop_ns']+1_000_000_000]
    headerless=[i for i in scope_indices if not samples[i].get('pmon',{}).get('recognized_header')]
    patched=copy.deepcopy(samples);matched=[]
    for i in headerless:
        s=samples[i];lines=[line for line in s.get('pmon_raw','').splitlines() if line.strip()]
        tokens=tuple(lines[0].split()) if len(lines)==1 else ()
        if tokens in reference and s.get('pmon_returncode')==0 and not s.get('pmon_stderr') and not s.get('foreign') and not s.get('pmon',{}).get('pids'):
            patched[i]['pmon']['recognized_header']=True
            matched.append(dict(sample_index=i,reference_headered_empty_row_sample=reference[tokens],tokens=list(tokens)))
    if headerless and len(matched)==len(headerless):
        parsed_obs=assess(patched,process['process_start_ns'],process['process_stop_ns'])
        if parsed_obs['labels']==['NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'] and len(parsed_obs['configured_clock_power'])==1:
            row.update(status='PASS_EXACT_EMPTY_ROW_SCHEMA_REVIEW',admitted=True,worker_sha256=sha(worker_path),telemetry_sha256=sha(out/'profile/telemetry.jsonl'),matched_empty_rows=matched,reviewed_observation=parsed_obs,
                basis='Each headerless sample is exactly GPU 0 plus eleven dashes, identical to a header-validated empty data row in the same run; return code zero, no stderr, no pmon PID and no foreign compute-app PID. Only the missing schema header is supplied in an in-memory review copy. Original telemetry and result labels are unchanged; all original process-window and one-second-padding criteria still apply.')
            return row
    if any('time' not in s for s in samples):return row
    lo=max(round(s['time']*1e9)-s['query_end_ns'] for s in samples)
    hi=min(round(s['time']*1e9)-s['query_start_ns'] for s in samples)
    if lo>hi:return row
    lower=worker_path.stat().st_mtime_ns-hi;upper=worker_path.stat().st_mtime_ns-lo
    if not process['process_start_ns']<lower<=upper<process['process_stop_ns']:return row
    # Restrict to the original process envelope (plus existing one-second
    # padding); do not count unrelated waiting-for-gap samples as failures.
    scope=[s for s in samples if s['query_end_ns']>=process['process_start_ns'] and s['query_start_ns']<=process['process_stop_ns']+1_000_000_000]
    bad=[s for s in scope if not s.get('pmon',{}).get('recognized_header') or s.get('pmon_returncode')!=0 or 'error' in s]
    if not bad or not all(s['query_start_ns']>upper+1_000_000_000 for s in bad):return row
    obs=assess(samples,process['process_start_ns'],upper)
    if obs['labels']!=['NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'] or len(obs['configured_clock_power'])!=1:return row
    row.update(status='PASS_POST_GPU_COMPLETION_REVIEW',admitted=True,worker_sha256=sha(worker_path),telemetry_sha256=sha(out/'profile/telemetry.jsonl'),
        worker_record_mtime_ns=worker_path.stat().st_mtime_ns,wall_minus_monotonic_interval_ns=[lo,hi],completion_monotonic_interval_ns=[lower,upper],
        missing_query_min_after_completion_seconds=min((s['query_start_ns']-upper)/1e9 for s in bad),reviewed_observation=obs,
        basis='Worker records final CAPTURE_COMPLETE after cudaProfilerStop, synchronization and post-capture equality. Missing queries begin after the conservative completion upper bound plus one second. Original labels remain unchanged; no claim of exact selected-launch timestamps.')
    return row

if __name__=='__main__':
    rows=[review(f) for f in sorted(H.glob('*/result.json'))]
    (H/'observation_review.json').write_text(json.dumps(dict(status='OBSERVATION_REVIEW_COMPLETE',rows=rows),indent=2)+'\n')
    print(json.dumps([{k:r[k] for k in ('directory','original_eligible','admitted','status')} for r in rows],indent=2))
