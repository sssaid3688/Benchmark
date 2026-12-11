"""Read-only sampled pmon observations; resident contexts alone are not activity."""
import json
from pathlib import Path
import subprocess
import threading
import time


def parse_pmon(text):
    header=None;rows={};recognized=False
    for line in text.splitlines():
        fields=line.split()
        if fields[:2]==['#','gpu'] and 'pid' in fields and 'sm' in fields and 'mem' in fields:
            header=fields[1:];recognized=True;continue
        if not fields or fields[0].startswith('#') or header is None:continue
        try:
            row=dict(zip(header,fields));pid=row['pid']
            if pid=='-':continue
            rows[int(pid)]={key:None if row.get(key,'-')=='-' else float(row[key]) for key in ['sm','mem']}
        except (ValueError,KeyError):continue
    return dict(recognized_header=recognized,pids=rows)


def classify_processes(state, pmon):
    active=[];idle=[];unknown=[]
    foreign={int(item.split(',',1)[0]) for item in state.get('foreign',[])}
    owned={int(pid) for pid in state.get('owned_process_start_ticks',{})}
    # Retain a pmon-observed process that exited before compute-apps was read.
    foreign |= {int(pid) for pid in pmon['pids']} - owned
    for pid in sorted(foreign):
        row=pmon['pids'].get(pid,pmon['pids'].get(str(pid)))
        if not row or row['sm'] is None or row['mem'] is None:unknown.append(pid)
        elif row['sm']>0 or row['mem']>0:active.append(pid)
        else:idle.append(pid)
    return dict(foreign_active_pids=active,foreign_idle_resident_pids=idle,foreign_unknown_pids=unknown)


def start_gap_ready(samples, now_ns=None):
    if len(samples)<2:return False
    recent=samples[-2:];now_ns=now_ns or time.monotonic_ns()
    if now_ns-recent[-1]['query_end_ns']>3_000_000_000:return False
    if recent[-1]['query_end_ns']-recent[0]['query_end_ns']<500_000_000:return False
    try:return all('error' not in row and float(row['gpu'].split(',')[0])==0 and not row['foreign_active_pids'] for row in recent)
    except (KeyError,ValueError):return False


class ResidentMonitor:
    def __init__(self,directory,gpu_state,clock_state):
        self.directory=Path(directory);self.gpu_state=gpu_state;self.clock_state=clock_state
        self.owner=None;self.known={};self.samples=[];self.stop_event=threading.Event()
        self.thread=threading.Thread(target=self.loop,daemon=True)
    def start(self):self.thread.start();return self
    def loop(self):
        with (self.directory/'telemetry.jsonl').open('w') as log:
            while not self.stop_event.is_set():
                began=time.monotonic_ns()
                try:
                    response=subprocess.run(['nvidia-smi','pmon','-i','0','-s','um','-c','1'],text=True,capture_output=True,timeout=5)
                    pmon=parse_pmon(response.stdout)
                    state=self.gpu_state(self.owner,self.known)
                    state.update(clock_config=self.clock_state(),pmon=pmon,pmon_returncode=response.returncode,
                                 pmon_raw=response.stdout,pmon_stderr=response.stderr)
                    state.update(classify_processes(state,pmon))
                except Exception as error:state=dict(error=repr(error))
                state.update(query_start_ns=began,query_end_ns=time.monotonic_ns())
                self.samples.append(state);log.write(json.dumps(state)+'\n');log.flush()
                target=self.directory/'latest_telemetry.json';temporary=target.with_suffix('.tmp')
                temporary.write_text(json.dumps(self.samples[-2:]));temporary.replace(target)
                # pmon -c1 can return immediately. Enforce spacing so the last
                # two idle observations cover the required >=0.5s interval.
                self.stop_event.wait(.5)
    def wait_start_gap(self,timeout=15):
        began=time.monotonic()
        while not start_gap_ready(self.samples):
            if time.monotonic()-began>timeout:raise RuntimeError('No observed stable global-util-zero start gap; no launch')
            time.sleep(.1)
    def close(self):self.stop_event.set();self.thread.join(timeout=7)


def assess(samples,start,stop):
    # pmon utilization covers a recent period; 1 second padding prevents an
    # idle sample after a short launch from being treated as exact boundaries.
    selected=[s for s in samples if s['query_end_ns']>=start and s['query_start_ns']<=stop+1_000_000_000]
    active=sorted({pid for s in selected for pid in s.get('foreign_active_pids',[])})
    unknown=sorted({pid for s in selected for pid in s.get('foreign_unknown_pids',[])})
    configs=sorted({s['clock_config']['value'] for s in selected if 'clock_config' in s})
    centers=sorted([start,stop]+[max(start,min(stop,(s['query_start_ns']+s['query_end_ns'])//2)) for s in selected])
    gap=max((b-a)/1e9 for a,b in zip(centers,centers[1:]))
    insufficient=(stop-start)<2_000_000_000 or len(selected)<2 or gap>2 or any('error' in s or not s.get('pmon',{}).get('recognized_header') or s.get('pmon_returncode')!=0 for s in selected)
    labels=[]
    if active:labels.append('FOREIGN_GPU_ACTIVITY_OBSERVED_EXCLUDE_PERFORMANCE')
    if len(configs)>1:labels.append('CONFIGURED_CLOCK_OR_POWER_CHANGED_EXCLUDE_PERFORMANCE')
    if unknown or insufficient:labels.append('PROCESS_ACTIVITY_OBSERVATION_UNKNOWN')
    if not labels:labels.append('NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES')
    return dict(labels=labels,foreign_active_pids=active,foreign_unknown_pids=unknown,
                foreign_idle_resident_pids=sorted({pid for s in selected for pid in s.get('foreign_idle_resident_pids',[])}),
                configured_clock_power=configs,sample_count=len(selected),max_sample_gap_seconds=gap,
                limitation='pmon is sampled at roughly one second; zero is not proof of no work between samples. Short (<2s) captures remain unknown. Resident contexts alone are allowed; no exclusivity claim.')
