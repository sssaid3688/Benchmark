"""Ordinary counters for frozen LP O-policy worker. No timer, no source edits."""
import argparse
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

P=Path(__file__).resolve().parent
sys.path.insert(0,str(P.parent/'ldred_model_20261127'))
from run_lp_guard_policy import artifacts,gate,REPO,NCU
from prepare_lp_correction_patch import parse_sections,encode,parse_ncu,canonical
from run_combo_counters import METRICS,OPS,INST,READ,WRITE,integer
from run_lp_ncu_single import available_metrics,sha,save
from idle_resident_monitor import ResidentMonitor,assess

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--run',action='store_true')
    ap.add_argument('--policy',choices=['skip','execute'],required=True)
    ap.add_argument('--sequence',type=int,choices=[170100,510300],required=True)
    ap.add_argument('--out-dir',type=Path,required=True)
    a=ap.parse_args()
    a.metric_pack='compute'
    selected,availability=available_metrics(a)
    assert selected==METRICS
    m,variants,provenance=artifacts(P/'lp_guard_artifacts_q8193_v1')
    smoke=P/f'lp_guard_smoke_{a.policy}_v1/smoke.json'
    identity=P/f'lp_guard_identity_{a.policy}_v1/identity.json'
    gates=[gate(smoke,'PASS_PATCHED_POLICY_SMOKE',a.policy,provenance),
           gate(identity,'PASS_EXACT_PATCHED_LOADED_IDENTITY',a.policy,provenance)]
    command=[NCU,'--config-file','off','--clock-control','none','--cache-control','none',
        '--profile-from-start','off','--replay-mode','kernel','--kernel-name-base','demangled',
        '--kernel-name','regex:.*FlashAttentionForwardSm100.*','--launch-count','1','--metrics',','.join(selected),
        '--export',str(a.out_dir/'capture'),str(REPO/'.venv-cu13/bin/python'),'-u',str(P/'run_lp_guard_policy.py'),
        '--run','--worker','--phase','perf','--policy',a.policy,'--sequence',str(a.sequence),
        '--smoke-gate',str(smoke),'--identity-gate',str(identity),'--out-dir',str(a.out_dir/'worker')]
    plan=dict(shape=[1,40,a.sequence,128],policy=a.policy,metrics=selected,availability=availability,
        warmup=10,worker_calls_in_capture=2,selected_ncu_launches=1,max_passes=5,clock_control='none',
        pipeline_boost_state='omitted',globaltimer=False,original_worker_unchanged=True,
        performance_claim=False,command=command,gates=gates,provenance=provenance)
    if not a.run:print(json.dumps(dict(status='CPU_PLAN_NO_GPU',**plan),indent=2));return
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    from run_ablation import gpu_state,process_identity
    from run_keep_score_load_nop import clock_state
    from prepare_ordinary_counter_run import read_raw_csv
    record=dict(status='WAITING_FOR_OBSERVED_GAP',plan=plan,wrapper_sha256=sha(Path(__file__)))
    save(a.out_dir/'status.json',record)
    monitor=ResidentMonitor(a.out_dir,gpu_state,clock_state).start();proc=None
    try:
        monitor.wait_start_gap(timeout=60)
        env=dict(os.environ)
        for key in ['PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT']:env.pop(key,None)
        with (a.out_dir/'run.log').open('w') as stream:
            start=time.monotonic_ns()
            proc=subprocess.Popen(command,stdout=stream,stderr=subprocess.STDOUT,env=env,start_new_session=True)
            monitor.owner=proc.pid;ident=process_identity(proc.pid)
            if ident:monitor.known[proc.pid]=ident['start_ticks']
            record.update(status='RUNNING',pid=proc.pid);save(a.out_dir/'status.json',record)
            while proc.poll() is None:
                passes=[int(x) for x in re.findall(r'(\d+)\s+passes?\b',(a.out_dir/'run.log').read_text())]
                assert not passes or max(passes)<=5,'Stop own capture if >5 passes'
                assert (time.monotonic_ns()-start)/1e9<900,'Own capture timeout'
                time.sleep(.1)
            stop=time.monotonic_ns()
        assert proc.returncode==0,'NCU/worker failed; retained log'
        monitor.close()
        worker=json.loads((a.out_dir/'worker/run.json').read_text())
        assert worker['status']=='CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT' and worker['captured_forward_calls']==2
        assert worker['provenance']==provenance and worker['post_capture_finite']
        report=a.out_dir/'capture.ncu-rep';raw=report.read_bytes()
        body=parse_sections(subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',variants[a.policy]['cubin']],text=True))[m['loaded_function']]
        words=encode(body);assert raw.count(words)==1
        source=subprocess.check_output([NCU,'--config-file','off','--import',str(report),'--page','source','--print-source','sass'],text=True)
        (a.out_dir/'kernel_sass.txt').write_text(source)
        actual,_=parse_ncu(source)
        assert [canonical(x['asm']) for x in actual]==[canonical(x['asm']) for x in body]
        assert 'GLOBALTIMER' not in source.upper()
        with (a.out_dir/'capture.csv').open('w') as stream,(a.out_dir/'export.log').open('w') as errors:
            subprocess.run([NCU,'--config-file','off','--import',str(report),'--page','raw','--csv','--print-units','base'],stdout=stream,stderr=errors,check=True)
        values,units=read_raw_csv(a.out_dir/'capture.csv')
        passes=integer(values['profiler__replayer_passes']);assert 1<=passes<=5
        for metric in selected:assert math.isfinite(float(values[metric].replace(',','')))
        c=40*((a.sequence+255)//256);n=(a.sequence+127)//128;w=c*n
        assert integer(values[OPS])==4*w*256*128*128
        assert integer(values[INST])==16*w
        stats=1024*c*(n-1);u=0 if a.policy=='skip' else 131072*c*(n-1)
        model=dict(physical_ctas=148,logical_double_q_tiles=c,kv_steps=n,steps=w,
            read_logical_bytes=131072*w+stats+131072*c+u,write_logical_bytes=32768*w+stats+u,
            correction_read_write_bytes=u,raw_unit_factor_hypothesis=256)
        model['predicted_raw_read']=model['read_logical_bytes']//256
        model['predicted_raw_write']=model['write_logical_bytes']//256
        model['predictions_equal_measured']=integer(values[READ])==model['predicted_raw_read'] and integer(values[WRITE])==model['predicted_raw_write']
        record.update(status='RECORDED_EXACT_POLICY_COUNTERS',metrics={x:values[x] for x in selected},
            units={x:units[x] for x in selected},passes=passes,model=model,observation=assess(monitor.samples,start,stop),
            exact_loaded_function_verified=True,selected_source_matches_expected=True,report_sha256=sha(report),
            worker_sha256=sha(a.out_dir/'worker/run.json'),monitor_scope='whole profiled process, not exact capture',
            timing='NCU diagnostic only; use separate NSYS for performance')
        save(a.out_dir/'result.json',record)
        print(json.dumps(dict(status=record['status'],policy=a.policy,sequence=a.sequence,passes=passes,
            model_agrees=model['predictions_equal_measured'],metrics=record['metrics'],observation=record['observation'])),flush=True)
    except BaseException as error:
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid,signal.SIGTERM)
            try:proc.wait(timeout=10)
            except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
        record.update(status='STOPPED_RETAINED_EVIDENCE',error=repr(error));raise
    finally:monitor.close();save(a.out_dir/'status.json',record)

if __name__=='__main__':main()
