"""Synthetic CPU checks; no nvidia-smi, profiler, torch or CUDA invocation."""
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from idle_resident_monitor import parse_pmon,classify_processes,start_gap_ready,assess
from run_lp_ncu_single import command_for
from run_combo_counters import METRICS

P=Path(__file__).resolve().parent
raw='''# gpu pid type sm mem enc dec jpg ofa fb command
# Idx # C/G % % % % % % MB name
0 101 C 0 0 - - - - 30000 idle_process
0 202 C 12 3 - - - - 2000 busy_process
0 303 C - - - - - - 1000 unknown_process
'''
parsed=parse_pmon(raw);assert parsed['recognized_header'] and parsed['pids'][101]=={'sm':0.0,'mem':0.0}
activity=classify_processes(dict(foreign=['101, idle','202, busy','303, unknown','404, absent']),parsed)
assert activity==dict(foreign_active_pids=[202],foreign_idle_resident_pids=[101],foreign_unknown_pids=[303,404])
departed=classify_processes(dict(foreign=[],owned_process_start_ticks={101:1}),parsed)
assert departed['foreign_active_pids']==[202] and departed['foreign_unknown_pids']==[303] and departed['foreign_idle_resident_pids']==[]
def sample(t,active=(),unknown=(),util=0):
    return dict(query_start_ns=int((t-.1)*1e9),query_end_ns=int(t*1e9),gpu=f'{util},1500,3996',
                foreign_active_pids=list(active),foreign_unknown_pids=list(unknown),foreign_idle_resident_pids=[101],
                pmon=parsed,pmon_returncode=0,clock_config={'value':'2032,3996,1100'})
assert start_gap_ready([sample(1),sample(2)],now_ns=2_000_000_000)
assert not start_gap_ready([sample(1),sample(2,active=[202])],now_ns=2_000_000_000)
assert not start_gap_ready([sample(1),sample(2)],now_ns=6_000_000_000)
assert 'FOREIGN_GPU_ACTIVITY_OBSERVED_EXCLUDE_PERFORMANCE' in assess([sample(1),sample(2,active=[202]),sample(3)],500_000_000,3_000_000_000)['labels']
assert 'PROCESS_ACTIVITY_OBSERVATION_UNKNOWN' in assess([sample(1,unknown=[404]),sample(2)],500_000_000,2_000_000_000)['labels']
assert 'PROCESS_ACTIVITY_OBSERVATION_UNKNOWN' in assess([sample(1),sample(2)],1_000_000_000,1_300_000_000)['labels']
args=SimpleNamespace(arm='mxfp8_broadcast_b1',sequence=510300,accuracy_gate=Path('/gate.json'))
command=command_for(args,Path('/output'))
assert command[command.index('--clock-control')+1]=='none' and '--pipeline-boost-state' not in command
assert command[command.index('--profile-from-start')+1]=='off' and command[command.index('--samples')+1]=='1'
assert command[command.index('--warmup')+1]=='10' and command[command.index('--metrics')+1].split(',')==METRICS and len(METRICS)==10
assert '--section' not in command and '--set' not in command and '--disable-profiler-start-stop' not in command
result=subprocess.run([sys.executable,str(P/'run_lp_ncu_single.py'),'--out-dir','plan_only_no_files'],capture_output=True,text=True,check=True)
assert json.loads(result.stdout)['status']=='PLAN_ONLY_NO_GPU' and not Path('plan_only_no_files').exists()
print('PASS: pmon idle/active/unknown, stable start gap and stale observations, short-capture unknown, fixed 10 metrics, samples1/warm10/API capture, none/omit, default dry-run; no GPU')
