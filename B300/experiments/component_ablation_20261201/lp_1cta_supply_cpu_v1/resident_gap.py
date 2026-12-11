"""Allow resident contexts only when two recent GPU/activity samples are idle."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

P=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(P));sys.path.insert(0,str(P.parent/'ldred_model_20261127'))
from idle_resident_monitor import ResidentMonitor,start_gap_ready,assess
from run_ablation import gpu_state,process_identity
from run_keep_score_load_nop import clock_state

def monitored(command,out,env,gap_timeout,timeout):
    out.mkdir();monitor=ResidentMonitor(out,gpu_state,clock_state).start();proc=None
    record=dict(status='WAITING_FOR_OBSERVED_ACTIVITY_GAP',no_clock_changes=True,no_external_process_control=True)
    def save(): (out/'status.json').write_text(json.dumps(record,indent=2)+'\n')
    save()
    try:
        deadline=time.monotonic()+gap_timeout
        while True:
            samples=list(monitor.samples)
            if start_gap_ready(samples) and all(not s.get('foreign_unknown_pids') for s in samples[-2:]):break
            if time.monotonic()>=deadline:raise RuntimeError('No verified idle activity gap; no GPU worker launched')
            time.sleep(.1)
        record['start_samples']=samples[-2:];save()
        with (out/'run.log').open('w') as log:
            log.write('COMMAND '+json.dumps(command)+'\n');log.flush()
            began=time.monotonic_ns()
            proc=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,env=env,start_new_session=True)
            monitor.owner=proc.pid
            ident=process_identity(proc.pid)
            if ident:monitor.known[proc.pid]=ident['start_ticks']
            record.update(status='RUNNING_OWN_CAPTURE',pid=proc.pid,process_start_ns=began);save()
            while proc.poll() is None:
                if time.monotonic_ns()-began>timeout*1e9:raise RuntimeError('Own capture timeout')
                time.sleep(.1)
            stop=time.monotonic_ns()
        monitor.close()
        assert proc.returncode==0,'Own capture failed; retained run.log'
        obs=assess(monitor.samples,began,stop)
        record.update(status='RECORDED_SAMPLED_ACTIVITY',process_stop_ns=stop,assessment=obs);save()
        return out/'run.log',obs
    except BaseException as error:
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid,signal.SIGTERM)
            try:proc.wait(timeout=10)
            except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
        record.update(status='STOPPED_RETAINED',error=repr(error));raise
    finally:monitor.close();save()
