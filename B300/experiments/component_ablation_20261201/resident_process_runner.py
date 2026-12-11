"""Host-only process wrapper for sampled idle-resident performance batches."""
import hashlib
import json
import os
from pathlib import Path
import signal
import subprocess
import time
from idle_resident_monitor import ResidentMonitor,assess

def save(path,data):path.write_text(json.dumps(data,indent=2)+'\n')

def monitored_resident(command,out,env,gap_timeout,timeout):
    from run_ablation import gpu_state,process_identity
    from run_keep_score_load_nop import clock_state
    out=Path(out);out.mkdir();monitor=ResidentMonitor(out,gpu_state,clock_state).start();proc=None
    events=[];record=dict(status='WAITING_OBSERVED_IDLE_GAP',command=command,entire_exclusive_window_claimed=False,
                        monitor_sha256=hashlib.sha256(Path(__file__).with_name('idle_resident_monitor.py').read_bytes()).hexdigest())
    def event(name):events.append(dict(event=name,monotonic_ns=time.monotonic_ns(),unix_ns=time.time_ns()))
    try:
        monitor.wait_start_gap(timeout=gap_timeout)
        with (out/'run.log').open('w') as log:
            log.write('COMMAND '+json.dumps(command)+'\n');log.flush();event('process_start_before')
            proc=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,env=env,start_new_session=True)
            event('process_start_after');monitor.owner=proc.pid
            identity=process_identity(proc.pid)
            if identity:monitor.known[proc.pid]=identity['start_ticks']
            record.update(status='RUNNING',pid=proc.pid);save(out/'status.json',record);began=time.monotonic()
            while proc.poll() is None:
                assert time.monotonic()-began<timeout,'Own process watchdog timeout'
                time.sleep(.1)
            event('process_stop_observed')
        assert proc.returncode==0,'Batch failed; retain log'
        monitor.close();observation=assess(monitor.samples,events[1]['monotonic_ns'],events[-1]['monotonic_ns'])
        observation['telemetry_scope']='Whole process, including initialization/warmup/reporting; not exact kernel boundaries'
        record.update(status='RECORDED_NOT_EXCLUSIVE',assessment=observation)
        return out/'run.log',observation
    except BaseException as error:
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid,signal.SIGTERM)
            try:proc.wait(timeout=10)
            except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
        record.update(status='STOPPED',reason=repr(error));raise
    finally:
        monitor.close();save(out/'status.json',record);save(out/'process_events.json',events)
