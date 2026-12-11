"""Supplement, never overwrite, the original conservative process observation."""
import hashlib
import json
from pathlib import Path
import sys

H=Path(__file__).resolve().parent;P=H.parent
sys.path.insert(0,str(P))
from idle_resident_monitor import assess
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()

d=H/'smem_170100_gap3';r=json.loads((d/'result.json').read_text())
worker_path=d/'worker/run.json';worker=json.loads(worker_path.read_text())
assert not r['eligible'] and r['observation']['labels']==['PROCESS_ACTIVITY_OBSERVATION_UNKNOWN']
assert not r['observation']['foreign_active_pids'] and not r['observation']['foreign_unknown_pids']
assert worker['status']=='CAPTURE_COMPLETE' and worker['post_capture_same']
assert sha(worker_path)==r['worker_json_sha256']
samples=list(map(json.loads,(d/'profile/telemetry.jsonl').read_text().splitlines()))
process=json.loads((d/'profile/status.json').read_text())
# gpu_state records wall-clock time inside each query's monotonic bounds.
# Intersect these bounds instead of assuming a precise point mapping.
lo=max(round(s['time']*1e9)-s['query_end_ns'] for s in samples)
hi=min(round(s['time']*1e9)-s['query_start_ns'] for s in samples)
assert lo<=hi
mtime=worker_path.stat().st_mtime_ns
completion_lower=mtime-hi;completion_upper=mtime-lo
assert process['process_start_ns']<completion_lower<=completion_upper<process['process_stop_ns']
bad=[s for s in samples if not s.get('pmon',{}).get('recognized_header') or s.get('pmon_returncode')!=0 or 'error' in s]
assert len(bad)==1
assert all(s['query_start_ns']>completion_upper+1_000_000_000 for s in bad)
reviewed=assess(samples,process['process_start_ns'],completion_upper)
assert reviewed['labels']==['NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES']
assert reviewed['configured_clock_power']==['2032, 3996, 1100.00']
result=dict(status='PASS_POST_GPU_COMPLETION_OBSERVATION_REVIEW',directory=d.name,original_eligible=False,
    result_sha256=sha(d/'result.json'),worker_sha256=sha(worker_path),telemetry_sha256=sha(d/'profile/telemetry.jsonl'),
    worker_record_mtime_ns=mtime,wall_minus_monotonic_interval_ns=[lo,hi],completion_monotonic_interval_ns=[completion_lower,completion_upper],
    missing_query_starts_at_least_seconds_after_final_worker_record=[(s['query_start_ns']-completion_upper)/1e9 for s in bad],
    reviewed_observation=reviewed,reviewed_eligible=True,
    basis='Frozen worker writes CAPTURE_COMPLETE in its finally block after cudaProfilerStop, synchronization and post-capture output equality. The only unrecognized pmon query starts more than one second after the conservative upper completion bound. This covers all GPU work and keeps the one-second padding; it is not a claim of exact selected-kernel timestamps.',
    caveat='Original result/labels and raw telemetry remain unchanged. Sampled no-foreign activity does not prove exclusive ownership.')
(H/'postcapture_review.json').write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps(result,indent=2))
