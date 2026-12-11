"""One short LP-FA4 capture in an observed GPU gap; never claims clean timing."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

P = Path(__file__).resolve().parent
REPO = Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')

def save(path, obj): path.write_text(json.dumps(obj, indent=2)+'\n')
def sha(path): return hashlib.sha256(path.read_bytes()).hexdigest()

def classify(samples, events, max_gap=0.5):
    boundary_names = ('capture_start_before', 'capture_start_after',
                      'capture_stop_before', 'capture_stop_after')
    boundaries = {name: [e['monotonic_ns'] for e in events if e['event']==name]
                  for name in boundary_names}
    if any(len(values)!=1 for values in boundaries.values()):
        return dict(schema_version=2, labels=['NO_COMPLETE_CAPTURE_BOUNDARIES'])
    before, start, stop, after = (boundaries[name][0] for name in boundary_names)
    if not before <= start < stop <= after:
        return dict(schema_version=2, labels=['INVALID_CAPTURE_BOUNDARY_ORDER'])
    # Start/Stop API work is not kernel execution. A whole telemetry query must
    # lie inside the launch+synchronize host window to classify it as internal.
    # Queries crossing a boundary are retained separately, without attributing
    # their idle clocks or later GPU processes to the measured kernels.
    overlaps = [s for s in samples if s['query_end_ns'] >= start and s['query_start_ns'] <= stop]
    selected = [s for s in overlaps if s['query_start_ns'] >= start and s['query_end_ns'] <= stop]
    boundary_samples = [s for s in overlaps if s not in selected]
    foreign = sorted({x for s in selected for x in s.get('foreign', [])})
    configs = sorted({s['clock_config']['value'] for s in selected if 'clock_config' in s})
    def clock_stats(rows):
        values = []
        for row in rows:
            try: values.append(tuple(float(x.strip()) for x in row['gpu'].split(',')[:3]))
            except (KeyError, ValueError): pass
        return dict(sample_count=len(values),
                    utilization_percent_range=[min(x[0] for x in values), max(x[0] for x in values)] if values else None,
                    SM_MHz_range=[min(x[1] for x in values), max(x[1] for x in values)] if values else None,
                    MEM_MHz_range=[min(x[2] for x in values), max(x[2] for x in values)] if values else None,
                    observed_SM_MEM_MHz=sorted({(x[1], x[2]) for x in values}))
    active = []
    for sample in selected:
        try:
            if float(sample['gpu'].split(',')[0]) >= 50: active.append(sample)
        except (KeyError, ValueError): pass
    raw_clocks, active_clocks = clock_stats(selected), clock_stats(active)
    centers = sorted([start]+[max(start,min(stop,(s['query_start_ns']+s['query_end_ns'])//2)) for s in selected]+[stop])
    gap = max((b-a)/1e9 for a,b in zip(centers,centers[1:]))
    labels = []
    if foreign: labels.append('FOREIGN_GPU_PROCESS_OBSERVED_DURING_CAPTURE')
    else: labels.append('NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_EXECUTION_WINDOW')
    if len(configs)>1: labels.append('CONFIGURED_CLOCK_OR_POWER_LIMIT_CHANGED_DURING_CAPTURE')
    elif len(configs)==1: labels.append('CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES')
    if len(selected)<2 or gap>max_gap or any('error' in s or 'gpu' not in s or 'clock_config' not in s for s in selected):
        labels.append('MONITOR_COVERAGE_INSUFFICIENT')
    return dict(schema_version=2, labels=labels, capture_seconds=(stop-start)/1e9, sample_count=len(selected),
                execution_window='capture_start_after to capture_stop_before; includes launch and synchronize, excludes profiler API overhead',
                boundary_monotonic_ns={name: values[0] for name, values in boundaries.items()},
                profiler_api_seconds=dict(start=(start-before)/1e9, stop=(after-stop)/1e9,
                                          outer_envelope=(after-before)/1e9),
                max_sample_gap_seconds=gap, foreign=foreign, observed_SM_MEM_MHz=raw_clocks['observed_SM_MEM_MHz'],
                raw_execution_window_clocks=raw_clocks, active_util_ge50_clocks=active_clocks,
                configured_clock_power=configs, configured_clock_power_stable_observed=len(configs)==1,
                runtime_SM_variation_observed=bool(raw_clocks['SM_MHz_range'] and raw_clocks['SM_MHz_range'][0]!=raw_clocks['SM_MHz_range'][1]),
                boundary_query_count=len(boundary_samples), boundary_query_clocks=clock_stats(boundary_samples),
                boundary_query_foreign=sorted({x for s in boundary_samples for x in s.get('foreign', [])}),
                clock_interpretation='Runtime SM frequency can vary under normal boost/power/thermal control. Variation alone is not evidence of an external frequency change. Application clock/power configuration is reported separately.',
                limitation='Sampled host execution window, not exact per-kernel telemetry or proof of exclusivity. Boundary-crossing queries are separate; short tasks or clock changes between samples can be missed. No clean/uncontended claim.')

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',action='store_true')
    p.add_argument('--arm',choices=['mxfp8_default','mxfp8_broadcast_b1'],default='mxfp8_default')
    p.add_argument('--sequence',type=int,choices=[170100,510300],default=170100)
    p.add_argument('--samples',type=int,choices=[1,2,3],default=2)
    p.add_argument('--accuracy-gate',type=Path,default=P/'lp_accuracy_opportunistic_v1/accuracy.json')
    p.add_argument('--out-dir',type=Path,required=True)
    p.add_argument('--gap-timeout',type=float,default=60)
    p.add_argument('--timeout',type=float,default=1200)
    a=p.parse_args()
    if not a.run:
        print(json.dumps(dict(status='PLAN_ONLY_NO_GPU',arm=a.arm,sequence=a.sequence,samples=a.samples,warmup=10,
            capture_policy='Wait only immediately before capture for no observed foreign GPU process; monitor and label actual capture'),indent=2));return
    assert sys.platform.startswith('linux') and not a.out_dir.exists()
    gate=json.loads(a.accuracy_gate.read_text());assert gate['status']=='PASS'
    out=a.out_dir.resolve();out.mkdir(parents=True)
    old=P.parent/'ldred_model_20261127';sys.path.insert(0,str(old))
    from run_ablation import gpu_state,process_identity
    from run_keep_score_load_nop import clock_state
    driver=REPO/'comparison_b300/bench_lpfa4.py';summary=REPO/'comparison_b300/summarize_nsys.py';hook=P/'lp_capture_hook.py'
    assert sha(driver)==gate['driver_sha256'], 'Do not modify the running/validated driver'
    python=REPO/'.venv-cu13/bin/python';prefix=out/'capture';output=out/'run.json';events_path=out/'capture_events.jsonl'
    command=['/usr/local/bin/nsys','profile','--trace=cuda,nvtx','--sample=none','--cpuctxsw=none',
        '--capture-range=cudaProfilerApi','--capture-range-end=stop','--force-overwrite=false','-o',str(prefix),
        str(python),'-u',str(hook),'--driver',str(driver),'--events',str(events_path),'--old-dir',str(old),
        '--gap-timeout',str(a.gap_timeout),'--run','--mode','profile','--repo',str(REPO),'--arm',a.arm,
        '--sequence',str(a.sequence),'--samples',str(a.samples),'--accuracy-gate',str(a.accuracy_gate),'--output',str(output)]
    env=dict(os.environ)
    for key in ['PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT']: env.pop(key,None)
    record=dict(status='STARTING',command=command,driver_sha256=sha(driver),hook_sha256=sha(hook),
        accuracy_gate_sha256=sha(a.accuracy_gate),policy='Foreign work during preparation is recorded; capture interference is separately labelled; no clocks changed')
    save(out/'status.json',record);proc=None;samples=[];known={}
    try:
        with (out/'run.log').open('w') as log,(out/'telemetry.jsonl').open('w') as monitor:
            proc=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,env=env,start_new_session=True)
            ident=process_identity(proc.pid)
            if ident: known[proc.pid]=ident['start_ticks']
            record.update(status='RUNNING',pid=proc.pid);save(out/'status.json',record)
            began=time.monotonic()
            while True:
                started=time.monotonic_ns()
                try: state=dict(**gpu_state(proc.pid,known),clock_config=clock_state())
                except Exception as error: state=dict(error=repr(error))
                state.update(query_start_ns=started,query_end_ns=time.monotonic_ns())
                samples.append(state);monitor.write(json.dumps(state)+'\n');monitor.flush()
                if proc.poll() is not None: break
                assert time.monotonic()-began<a.timeout,'Batch/JIT watchdog timeout'
                time.sleep(0.05)
        assert proc.returncode==0,'Batch failed; inspect preserved log'
        events=[json.loads(x) for x in events_path.read_text().splitlines()]
        assessment=classify(samples,events)
        db=out/'capture.sqlite'
        with (out/'nsys_export.log').open('w') as export_log:
            subprocess.run(['/usr/local/bin/nsys','export','--type=sqlite','--output',str(db),str(out/'capture.nsys-rep')],check=True,stdout=export_log,stderr=subprocess.STDOUT)
        measured=out/'kernel_summary.json'
        subprocess.run([str(python),str(summary),'--sqlite',str(db),'--run-json',str(output),'--output',str(measured)],check=True,stdout=subprocess.DEVNULL)
        data=json.loads(measured.read_text())
        result=dict(status='SHORT_BATCH_RECORDED',arm=a.arm,sequence=a.sequence,samples_ms=data['samples_ms'],
            best_ms=data['best_ms'],median_ms=data['median_ms'],best_tflops=data['best_tflops'],assessment=assessment,
            whole_process_foreign=sorted({x for s in samples for x in s.get('foreign',[])}),
            gpu_metric='Only NSYS main kernel durations; no host loop, gap waiting, JIT or quantization time')
        save(out/'result.json',result);record.update(status='SHORT_BATCH_RECORDED',result=result);print(json.dumps(result,indent=2),flush=True)
    except BaseException as error:
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid,signal.SIGTERM)
            try:proc.wait(timeout=10)
            except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
        record.update(status='STOPPED',reason=repr(error));raise
    finally:save(out/'status.json',record)

if __name__=='__main__':main()
