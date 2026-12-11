"""Monitor finite row-sum probe smoke or short NSYS batches; no clock changes."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time

HERE=Path(__file__).resolve().parent
P=HERE.parent
REPO=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')
ARMS=['off_keep','probe_keep','probe_freeze','off_freeze']
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,v):Path(p).write_text(json.dumps(v,indent=2)+'\n')

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--run',action='store_true')
    ap.add_argument('--mode',choices=['smoke','capture'],default='smoke')
    ap.add_argument('--sequence',type=int,choices=[8193,170100,510300],default=8193)
    ap.add_argument('--order',nargs='+',choices=ARMS,default=ARMS+list(reversed(ARMS)))
    ap.add_argument('--samples',type=int,choices=[1,2,3],default=2)
    ap.add_argument('--gate',type=Path,default=HERE/'smoke_v1/worker/result.json')
    ap.add_argument('--out-dir',type=Path,required=True)
    a=ap.parse_args()
    assert (a.mode=='smoke' and a.sequence==8193) or (a.mode=='capture' and a.sequence in [170100,510300])
    plan=dict(mode=a.mode,shape=[1,40,a.sequence,128],order=a.order if a.mode=='capture' else ['all_four_smoke'],
              samples=a.samples,warmup=10 if a.mode=='capture' else 0,clock_changes=False,
              freeze_is_math_breaking_diagnostic=True,globaltimer_no_NCU=True,
              monitor_scope='Whole profiled process, not exact GPU kernel boundaries; raw labels retained')
    if not a.run:print(json.dumps(plan,indent=2));return
    assert sys.platform.startswith('linux')
    if a.mode=='capture':assert json.loads(a.gate.read_text())['status']=='PASS_INDEPENDENT_ROWSUM_PROBE_SMOKE'
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    sys.path.insert(0,str(P));sys.path.insert(0,str(P.parent/'ldred_model_20261127'))
    from run_ablation import gpu_state,process_identity
    from run_keep_score_load_nop import clock_state
    from idle_resident_monitor import ResidentMonitor,assess
    save(a.out_dir/'plan.json',dict(plan,wrapper_sha256=sha(__file__),worker_sha256=sha(HERE/'run_rowsum_probe.py')))
    results=[]
    for index,arm in enumerate(a.order if a.mode=='capture' else ['all_four_smoke']):
        out=a.out_dir/f'{index}_{arm}' if a.mode=='capture' else a.out_dir
        if a.mode=='capture':out.mkdir()
        cmd=[str(REPO/'.venv-cu13/bin/python'),'-u',str(HERE/'run_rowsum_probe.py'),'--run',
             '--mode',a.mode,'--sequence',str(a.sequence),'--out-dir',str(out/'worker')]
        if a.mode=='capture':
            variant,sum_mode=arm.split('_')
            cmd+=['--variant',variant,'--sum-mode',sum_mode,'--samples',str(a.samples),'--gate',str(a.gate)]
            cmd=['/usr/local/bin/nsys','profile','--trace=cuda','--sample=none','--cpuctxsw=none',
                 '--capture-range=cudaProfilerApi','--capture-range-end=stop','--force-overwrite=false',
                 '-o',str(out/'capture')]+cmd
        record=dict(status='WAITING_FOR_OBSERVED_GAP',command=cmd,arm=arm)
        save(out/'status.json',record)
        monitor=ResidentMonitor(out,gpu_state,clock_state).start();proc=None
        try:
            monitor.wait_start_gap(timeout=60)
            env=dict(os.environ)
            for key in ['PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT']:env.pop(key,None)
            with (out/'run.log').open('w') as log:
                start=time.monotonic_ns();proc=subprocess.Popen(cmd,stdout=log,stderr=subprocess.STDOUT,env=env,start_new_session=True)
                monitor.owner=proc.pid;ident=process_identity(proc.pid)
                if ident:monitor.known[proc.pid]=ident['start_ticks']
                record.update(status='RUNNING',pid=proc.pid);save(out/'status.json',record)
                while proc.poll() is None:
                    assert (time.monotonic_ns()-start)/1e9<900,'Own batch timeout'
                    time.sleep(.1)
                stop=time.monotonic_ns()
            assert proc.returncode==0,'Inspect preserved run.log'
            monitor.close();observation=assess(monitor.samples,start,stop)
            worker=json.loads((out/'worker/result.json').read_text())
            record.update(observation=observation,monitor_scope=plan['monitor_scope'],
                          worker_result_sha256=sha(out/'worker/result.json'),process_start_ns=start,process_stop_ns=stop,
                          clean_best=False)
            if a.mode=='smoke':
                assert worker['status']=='PASS_INDEPENDENT_ROWSUM_PROBE_SMOKE'
                record.update(status=worker['status'],gate=str(out/'worker/result.json'))
            else:
                assert worker['status']=='PASS' and worker['captured_calls']==a.samples
                with (out/'export.log').open('w') as log:
                    subprocess.run(['/usr/local/bin/nsys','export','--type=sqlite','--output',str(out/'capture.sqlite'),
                                    str(out/'capture.nsys-rep')],stdout=log,stderr=subprocess.STDOUT,check=True)
                with sqlite3.connect(f'file:{(out/"capture.sqlite").as_posix()}?mode=ro',uri=True) as con:
                    names=dict(con.execute('select id,value from StringIds'))
                    rows=list(con.execute('select start,end,demangledName,gridX,gridY,gridZ,blockX,blockY,blockZ,dynamicSharedMemory,staticSharedMemory from CUPTI_ACTIVITY_KIND_KERNEL order by start'))
                assert len(rows)==a.samples and len({r[2] for r in rows})==1
                assert all('FlashAttentionForwardSm100' in names[r[2]] and r[1]>r[0] for r in rows)
                assert all(tuple(r[3:])==(148,1,1,512,1,1,190464,0) for r in rows)
                times=[(r[1]-r[0])/1e6 for r in rows]
                record.update(status='RECORDED',shape=plan['shape'],variant=variant,sum_mode=sum_mode,
                    samples_ms=times,best_ms=min(times),attributes=rows[0][3:],kernel=names[rows[0][2]],
                    diagnostic_effective_tflops=4*40*a.sequence**2*128/(min(times)*1e9),
                    eligible_for_observed_gap_comparison=observation['labels']==['NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'],
                    probe_sha256=sha(out/'worker/probe.json'),sqlite_sha256=sha(out/'capture.sqlite'),
                    probe_is_last_launch_only=True,correct_FA_claim=sum_mode=='keep')
            save(out/'result.json',record);results.append(record);save(a.out_dir/'results.json',results)
            print(json.dumps({k:record[k] for k in ['status','arm']+(['samples_ms','eligible_for_observed_gap_comparison'] if a.mode=='capture' else [])}),flush=True)
        except BaseException as error:
            if proc is not None and proc.poll() is None:
                os.killpg(proc.pid,signal.SIGTERM)
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
            record.update(status='STOPPED_RETAINED_EVIDENCE',error=repr(error));raise
        finally:monitor.close();save(out/'status.json',record)

if __name__=='__main__':main()
