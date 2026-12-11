"""Read-only bounded telemetry; no GPU launches and no clock/power mutation."""
from collections import Counter
import csv
import hashlib
import io
import json
from pathlib import Path
import subprocess
import time

P=Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/experiments/component_ablation_20261201')
E=P/'lp_full_score_mov_cpu_v1'
OUT=E/'clock_reason_observation_v1'
FIELDS=['index','uuid','utilization.gpu','utilization.memory','clocks.current.sm','clocks.current.memory',
        'power.draw','temperature.gpu','clocks.applications.graphics','clocks.applications.memory',
        'clocks.default_applications.graphics','clocks.default_applications.memory','power.limit','enforced.power.limit',
        'power.default_limit','power.max_limit','clocks_event_reasons.supported','clocks_event_reasons.active',
        'clocks_event_reasons.gpu_idle','clocks_event_reasons.applications_clocks_setting','clocks_event_reasons.sw_power_cap',
        'clocks_event_reasons.hw_slowdown','clocks_event_reasons.hw_thermal_slowdown',
        'clocks_event_reasons.hw_power_brake_slowdown','clocks_event_reasons.sw_thermal_slowdown','clocks_event_reasons.sync_boost']
COMMAND=['nvidia-smi','-i','0','--query-gpu='+','.join(FIELDS),'--format=csv,noheader,nounits']

def point():return dict(monotonic_ns=time.monotonic_ns(),unix_ns=time.time_ns())
def save(path,value):path.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
def tasks():
    rows=[]
    for file in sorted(E.glob('counters_*/profile/status.json')):
        item=dict(path=str(file),observed_at=point())
        try:
            d=json.loads(file.read_text());item.update(status=d.get('status'),phase=d.get('phase'),status_mtime_ns=file.stat().st_mtime_ns,provenance=d.get('provenance'))
            worker=file.parent.parent/'worker/run.json'
            if worker.exists():
                w=json.loads(worker.read_text());item['worker']=dict(path=str(worker),mtime_ns=worker.stat().st_mtime_ns,
                    status=w.get('status'),shape=w.get('shape'),arm=w.get('arm'),policy=w.get('policy'),
                    warmup=w.get('warmup'),captured_forward_calls=w.get('captured_forward_calls'),post_capture_finite=w.get('post_capture_finite'))
        except Exception as e:item['read_error']=repr(e)
        rows.append(item)
    return rows

assert not OUT.exists();OUT.mkdir()
spec=dict(status='RUNNING_READ_ONLY',GPU_launches=0,clock_or_power_changes=False,command=COMMAND,fields=FIELDS,
    requested_seconds=600,requested_interval_seconds=0.5,start=point(),
    scope='Current bounded sampled observation only, not earlier batches. Task CAPTURE_PENDING covers profiler/replay envelope, not precise selected-kernel boundaries; warmup/initialization may be present.',
    reason_values='Preserve raw NONE/N/A/unsupported/Active/Not Active values without coercing absent evidence to no limitation.')
save(OUT/'observation.json',spec)
rows=[];begin=time.monotonic();next_due=begin
with (OUT/'samples.jsonl').open('w',buffering=1) as stream:
    while time.monotonic()<begin+600 and not (E/'counters_suite.json').exists():
        before=point()
        try:
            result=subprocess.run(COMMAND,capture_output=True,text=True,timeout=2)
            row=dict(index=len(rows),query_before=before,query_after=point(),returncode=result.returncode,stdout=result.stdout,stderr=result.stderr)
            values=list(csv.reader(io.StringIO(result.stdout)))
            if result.returncode==0 and len(values)==1 and len(values[0])==len(FIELDS):row['gpu']={k:v.strip() for k,v in zip(FIELDS,values[0])}
            else:row['parse_status']='NO_VALID_SINGLE_GPU_ROW'
        except Exception as e:row=dict(index=len(rows),query_before=before,query_after=point(),query_error=repr(e))
        row['counter_tasks']=tasks();row['sample_completed']=point();stream.write(json.dumps(row,allow_nan=False)+'\n');rows.append(row)
        next_due+=0.5
        delay=next_due-time.monotonic()
        if delay>0:time.sleep(delay)
        if len(rows)%40==0:print(json.dumps(dict(sample_count=len(rows),elapsed_seconds=time.monotonic()-begin)),flush=True)
spec.update(status='COMPLETE_READ_ONLY_OBSERVATION',stop=point(),elapsed_seconds=time.monotonic()-begin,sample_count=len(rows),
    valid_gpu_rows=sum('gpu' in r for r in rows),raw_jsonl_sha256=hashlib.sha256((OUT/'samples.jsonl').read_bytes()).hexdigest())
save(OUT/'observation.json',spec)
def numeric(value):
    try:return float(value)
    except (TypeError,ValueError):return None
def describe(group):
    valid=[r for r in group if 'gpu' in r];ranges={}
    for field in FIELDS:
        vs=[numeric(r['gpu'].get(field)) for r in valid];vs=[v for v in vs if v is not None]
        if vs:ranges[field]=[min(vs),max(vs)]
    reason={f:dict(Counter(r['gpu'].get(f,'MISSING') for r in valid)) for f in FIELDS if f.startswith('clocks_event_reasons.')}
    return dict(sample_count=len(group),valid_gpu_rows=len(valid),numeric_ranges=ranges,reason_value_counts=reason)
active=[r for r in rows if numeric(r.get('gpu',{}).get('utilization.gpu')) is not None and numeric(r['gpu']['utilization.gpu'])>0]
pending=[r for r in rows if any(x.get('worker',{}).get('status')=='CAPTURE_PENDING' and x.get('status')=='RUNNING_OWN_CAPTURE' for x in r['counter_tasks'])]
save(OUT/'summary.json',dict(scope=spec['scope'],GPU_launches=0,clock_or_power_changes=False,raw_jsonl_sha256=spec['raw_jsonl_sha256'],all_samples=describe(rows),gpu_utilization_above_zero=describe(active),counter_capture_pending_samples=describe(pending),task_status_values={str(f):dict(Counter(x.get('status','MISSING') for r in rows for x in r['counter_tasks'] if x['path']==f)) for f in sorted({x['path'] for r in rows for x in r['counter_tasks']})}))
print(json.dumps(spec),flush=True)
