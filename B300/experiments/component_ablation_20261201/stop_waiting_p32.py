"""Stop only our waiting runner after an external clock benchmark appeared."""
import json,os,signal,time
from pathlib import Path
pid=2661398
proc=Path('/proc')/str(pid)
cmd=proc.joinpath('cmdline').read_bytes().split(b'\0')
assert cmd[:3]==[b'python3',b'-u',b'run_p32_full.py'],cmd
cwd=proc.joinpath('cwd').resolve()
assert cwd==Path(__file__).resolve().parent
children=[]
for entry in Path('/proc').iterdir():
    if not entry.name.isdigit():continue
    try:
        status=(entry/'status').read_text()
        if f'PPid:\t{pid}\n' in status:children.append(int(entry.name))
    except (FileNotFoundError,PermissionError):pass
# Waiting runner should have no GPU child; nvidia-smi monitor may be transient.
for child in children:
    command=(Path('/proc')/str(child)/'cmdline').read_bytes()
    assert b'nvidia-smi' in command,command
record=dict(time=time.time(),pid=pid,command=[x.decode() for x in cmd if x],children=children,
            reason='External /workspace/dyy/b300_frequency_bench running between launches; preserve GPU exclusivity and clock comparability')
(cwd/'p32_external_clock_task_stop.json').write_text(json.dumps(record,indent=2)+'\n')
os.kill(pid,signal.SIGTERM)
print('STOPPED_OWN_WAITING_RUNNER',pid)
