"""Retry only a verified no-launch idle-gap timeout; never restart live/partial work."""
import json
from pathlib import Path
import subprocess
import sys
H=Path(__file__).resolve().parent
root=H/'smoke_v1'
def retain_no_launch():
    states=list(root.glob('*/profile/status.json'))
    assert len(states)==1 and not list(root.glob('*/worker')), 'Partial GPU work: do not automatically restart'
    state=json.loads(states[0].read_text())
    assert state['status']=='STOPPED_RETAINED' and 'No verified idle activity gap; no GPU worker launched' in state['error']
    assert 'pid' not in state and 'process_start_ns' not in state
    store=H/'no_launch_attempts';store.mkdir(exist_ok=True)
    index=len(list(store.glob('attempt_*')))
    target=store/f'attempt_{index:03}'
    assert root.resolve().parent==H.resolve() and target.resolve().is_relative_to(H.resolve()) and not target.exists()
    root.rename(target)
    print(json.dumps(dict(retained_no_launch=str(target))),flush=True)
if root.exists():retain_no_launch()
for attempt in range(5):
    cmd=[sys.executable,'-u',str(H/'run.py'),'--run','--phase','smoke','--out-dir',str(root),'--gap-timeout','120','--timeout','1200']
    print(json.dumps(dict(attempt=attempt,command=cmd)),flush=True)
    code=subprocess.call(cmd)
    if code==0:raise SystemExit(0)
    retain_no_launch()
raise SystemExit('Five verified no-launch gap timeouts retained; stopped without GPU work')
