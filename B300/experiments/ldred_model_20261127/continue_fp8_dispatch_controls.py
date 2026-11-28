"""Wait for one verified existing controller; audit then run NOP controls once.

Never launches or restarts the source-swap runner. An incomplete/failed source
run stops this continuation before the second GPU experiment is launched.
"""
from pathlib import Path
import json,os,subprocess,sys,time
from run_ablation import process_identity
from audit_fp8_dispatch_controls import audit
p=Path(__file__).resolve().parent
state_path=p/'fp8_dispatch_controls_workflow.json'
assert not state_path.exists(),'Inspect the original workflow; do not duplicate it'
watched_pid=292837;watched_start=44666523
def record(stage,**fields):
    state=dict(stage=stage,time=time.time(),controller_pid=os.getpid(),controller_identity=process_identity(os.getpid()),
               watched_pid=watched_pid,watched_start_ticks=watched_start,**fields)
    state_path.write_text(json.dumps(state,indent=2)+'\n')
    print(json.dumps(state),flush=True)
try:
    record('WAIT_EXISTING_SOURCE_SWAP')
    while True:
        ident=process_identity(watched_pid)
        if ident is None or ident['start_ticks']!=watched_start:break
        try:
            proc_state=Path(f'/proc/{watched_pid}/stat').read_text().rsplit(')',1)[1].split()[0]
        except FileNotFoundError:break
        if proc_state=='Z':break
        # The exact PID/start identity, not a lock file, proves ongoing work.
        time.sleep(10)
    record('AUDIT_SOURCE_SWAP')
    swap=audit('swap');assert swap['configurations']==288
    assert not list(p.glob('fp8_nop_yield_*_try*.log')),'Existing NOP logs require inspection, not a rerun'
    record('RUN_NOP_YIELD',source_swap_configurations=swap['configurations'])
    subprocess.run([sys.executable,str(p/'run_fp8_nop_yield.py')],check=True)
    record('AUDIT_NOP_YIELD')
    result=audit('yield');assert result['configurations']==90
    record('BOTH_EXPERIMENTS_COMPLETE',source_swap_configurations=288,nop_yield_configurations=90,
           full_FA_bottleneck_complete=False)
except Exception as exc:
    record('STOPPED_REQUIRES_INSPECTION',error=repr(exc))
    raise
