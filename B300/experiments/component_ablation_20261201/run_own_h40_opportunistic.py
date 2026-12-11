"""Finite H40 native/allhw batches in observed gaps; CPU plan by default.

No clock changes, exclusive-window assertion, source edits, or GPU work without
--run. NSYS selects only GPU main-kernel durations after exactly ten warmups.
Telemetry covers the whole profiled process because these binaries do not have
cudaProfiler API boundaries; it is not exact measured-kernel telemetry.
"""
import argparse
import json
import math
import os
from pathlib import Path
import re
import signal
import statistics
import subprocess
import sys
import time

from run_lp_comparison import OWN_ARMS, sha, save
from run_lp_perf_opportunistic import classify
from run_softmax_bypass import output_digest

P = Path(__file__).resolve().parent
OLD = P.parent/'ldred_model_20261127'


def artifacts(arm):
    manifest_path=P/'allhw_exp_build_v2/build_manifest.json'
    manifest=json.loads(manifest_path.read_text())
    arms={r['arm']:r for r in manifest['arms'] if r['arm'] in OWN_ARMS}
    assert set(arms)==set(OWN_ARMS)
    row=arms[arm];exe=Path(row['executable'])
    assert sha(exe)==row['executable_sha256']
    history_path=P/'allhw_runs.json';history=json.loads(history_path.read_text())
    identity=[r for r in history if r.get('kind')=='native_identity' and r['arm']==arm and r['exact_module']]
    assert len(identity)==1
    assert identity[0]['function_text_sha256'] in [f['text_sha256'] for f in row['functions'].values()]
    golden=[r for r in history if r.get('kind')=='golden' and r['arm']==arm and r['h']==16 and r['q'] in [129,8193]]
    assert {r['q'] for r in golden}=={129,8193}
    assert all(r['application_exit']==0 and r['passed_O'] and r['passed_LSE'] and r['all_candidate_and_reference_finite'] for r in golden)
    return exe,dict(arm=arm,manifest_sha256=sha(manifest_path),executable_sha256=sha(exe),
        existing_identity=identity[0],existing_H16_golden_q=[129,8193])


def own_command(exe,q,samples,verify=False):
    return [str(exe),'--b=1','--h=40',f'--q={q}',f'--k={q}','--d=128','--mask=no',
        '--tensor_ring_buffers=1','--warmup_iterations='+('0' if verify else '10'),
        '--iterations='+('1' if verify else str(samples))]+(['--verify'] if verify else [])


def check_golden(log,q):
    assert 'passed_O: 1' in log and 'passed_LSE: 1' in log
    diag=re.findall(r'\[FA_DIAG\] (\S+) candidate_nonfinite=(\d+) reference_nonfinite=(\d+) first_index=(\d+)',log)
    assert len(diag)==2 and {r[0] for r in diag}=={'O','LSE'}
    assert all(int(c)==int(r)==0 for _,c,r,_ in diag)
    errors={n:dict(max_diff=float(mx),mean_diff=float(mean)) for n,mx,mean in re.findall(r'(O|lse) max_diff:([^,]+), mean_diff:([^\s]+)',log)}
    assert set(errors)=={'O','lse'} and all(math.isfinite(v) for row in errors.values() for v in row.values())
    return dict(q=q,h=40,b=1,d=128,golden=True,all_candidate_and_reference_finite=True,
                diagnostics=diag,errors=errors,digests=check_digest(log,q))


def check_digest(log,q):
    d=output_digest(log)
    assert d['O']['bytes']==40*q*128*2 and d['LSE']['bytes']==40*q*4
    return d


def accuracy_gate(path,provenance):
    gate=json.loads(path.read_text())
    assert gate['status']=='PASS_H40_CORRECTNESS_ONLY' and gate['provenance']==provenance
    assert {r['q'] for r in gate['rows']}=={129,8193} and len(gate['rows'])==2
    for r in gate['rows']:
        assert r['h']==40 and r['golden'] and r['all_candidate_and_reference_finite']
        assert sha(Path(r['log']))==r['log_sha256']
        verified=check_golden(Path(r['log']).read_text(),r['q'])
        assert verified['digests']==r['digests'] and verified['errors']==r['errors']
    return dict(path=str(path),sha256=sha(path))


def process_assessment(samples,events):
    # Reuse the LP classifier's sampling/coverage logic, but explicitly rename
    # its API terminology. These are observed process boundaries, not CUDA API.
    names={'process_start_before':'capture_start_before','process_start_after':'capture_start_after',
           'process_stop_observed':'capture_stop_before','process_wait_return':'capture_stop_after'}
    adapted=[dict(e,event=names[e['event']]) for e in events]
    a=classify(samples,adapted)
    a['labels']=[v.replace('DURING_CAPTURE','DURING_PROFILED_PROCESS').replace('IN_EXECUTION_WINDOW','IN_PROFILED_PROCESS') for v in a['labels']]
    a['telemetry_scope']='Whole profiled process: initialization, warmups, measured launches, synchronization and reporting'
    a['execution_window']='process_start_after to process_stop_observed; not exact GPU kernel boundaries'
    if 'profiler_api_seconds' in a:a['process_launch_collection_seconds']=a.pop('profiler_api_seconds')
    a['boundary_monotonic_ns']={e['event']:e['monotonic_ns'] for e in events}
    a['limitation']='Sampled whole-process envelope, not per-kernel telemetry or proof of exclusivity. Foreign work or clock changes between samples can be missed. No clean/uncontended timing claim.'
    return a


def monitored(command,out,env,gap_timeout,timeout):
    from run_ablation import gpu_state,process_identity
    from run_keep_score_load_nop import clock_state
    out.mkdir();proc=None;known={};samples=[];events=[]
    def event(name):events.append(dict(event=name,monotonic_ns=time.monotonic_ns(),unix_ns=time.time_ns()))
    record=dict(status='WAITING_FOR_OBSERVED_GAP',command=command,clocks_changed=False)
    save(out/'status.json',record)
    try:
        with (out/'run.log').open('w') as log,(out/'telemetry.jsonl').open('w') as monitor:
            deadline=time.monotonic()+gap_timeout
            while True:
                state=gpu_state()
                monitor.write(json.dumps(dict(stage='gap_wait',**state))+'\n');monitor.flush()
                if not state['apps'] and float(state['gpu'].split(',')[0])<=5:break
                assert time.monotonic()<deadline,'No observed GPU gap before finite deadline; nothing launched'
                time.sleep(.1)
            log.write('COMMAND '+json.dumps(command)+'\n');log.flush()
            event('process_start_before')
            proc=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,env=env,start_new_session=True)
            event('process_start_after')
            ident=process_identity(proc.pid)
            if ident:known[proc.pid]=ident['start_ticks']
            record.update(status='RUNNING',pid=proc.pid);save(out/'status.json',record)
            began=time.monotonic()
            while True:
                started=time.monotonic_ns()
                try:state=dict(**gpu_state(proc.pid,known),clock_config=clock_state())
                except Exception as error:state=dict(error=repr(error))
                state.update(query_start_ns=started,query_end_ns=time.monotonic_ns())
                samples.append(state);monitor.write(json.dumps(dict(stage='process',**state))+'\n');monitor.flush()
                if proc.poll() is not None:break
                assert time.monotonic()-began<timeout,'Own process watchdog timeout'
                time.sleep(.05)
            event('process_stop_observed');proc.wait();event('process_wait_return')
        assert proc.returncode==0,'Own batch failed; inspect preserved run.log'
        assessment=process_assessment(samples,events)
        record.update(status='RECORDED_NOT_EXCLUSIVE',returncode=0,assessment=assessment)
        return out/'run.log',assessment
    except BaseException as error:
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid,signal.SIGTERM)
            try:proc.wait(timeout=10)
            except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
        record.update(status='STOPPED',reason=repr(error));raise
    finally:
        save(out/'status.json',record);save(out/'process_events.json',events)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--phase',choices=['accuracy','perf'],required=True)
    p.add_argument('--arm',choices=OWN_ARMS,required=True)
    p.add_argument('--sequence',type=int,choices=[170100,510300],default=170100)
    p.add_argument('--samples',type=int,choices=[2,3],default=2)
    p.add_argument('--gap-timeout',type=float,default=60)
    p.add_argument('--timeout',type=float,default=1200)
    p.add_argument('--accuracy-gate',type=Path)
    p.add_argument('--out-dir',type=Path,required=True)
    p.add_argument('--nsys',default='/usr/local/bin/nsys')
    mode=p.add_mutually_exclusive_group();mode.add_argument('--run',action='store_true');mode.add_argument('--cpu-audit',action='store_true')
    a=p.parse_args();assert 0<a.gap_timeout<=120 and 0<a.timeout<=1800
    plan=dict(phase=a.phase,arm=a.arm,h=40,b=1,d=128,accuracy_q=[129,8193],sequence=a.sequence,
        warmup=10 if a.phase=='perf' else 0,samples=a.samples if a.phase=='perf' else 1,
        finite_gap_timeout=a.gap_timeout,metric='NSYS main GPU kernel durations only; drop exactly ten warmups',
        monitoring='Whole process including initialization and warmup; no precise cudaProfiler capture boundary',
        no_exclusive_claim=True,clocks_changed=False)
    if not a.run and not a.cpu_audit:print(json.dumps(dict(status='PLAN_ONLY_NO_GPU',**plan),indent=2));return
    assert sys.platform.startswith('linux')
    exe,provenance=artifacts(a.arm)
    gate_path=(a.accuracy_gate or P/('own_h40_accuracy_'+a.arm+'_v1/accuracy.json')).resolve()
    if a.cpu_audit:
        gate=accuracy_gate(gate_path,provenance) if gate_path.exists() else None
        print(json.dumps(dict(status='CPU_ARTIFACT_AUDIT_PASS',provenance=provenance,H40_gate=gate,
            required_accuracy_command=['python3',str(Path(__file__).resolve()),'--phase','accuracy','--arm',a.arm,
                '--out-dir',str(gate_path.parent),'--run'],**plan),indent=2));return
    gate=accuracy_gate(gate_path,provenance) if a.phase=='perf' else None
    out=a.out_dir.resolve();assert not out.exists(),'Retain prior evidence; use a fresh output directory'
    out.mkdir(parents=True)
    sys.path.insert(0,str(OLD))
    env=dict(os.environ,FA_OUTPUT_DIGEST='1',FA_VERIFY_DIAG='1')
    for key in ['PYTHONPATH','CUDA_DISABLE_PTX_JIT','CUDA_FORCE_PTX_JIT','FA_UNIFORM_DUMP_PREFIX']:env.pop(key,None)
    record=dict(status='STARTING',plan=plan,provenance=provenance,accuracy_gate=gate,rows=[])
    save(out/'status.json',record)
    try:
        if a.phase=='accuracy':
            for q in [129,8193]:
                log,assessment=monitored(own_command(exe,q,1,True),out/f'q{q}',env,a.gap_timeout,a.timeout)
                row=check_golden(log.read_text(),q)
                row.update(log=str(log),log_sha256=sha(log),assessment=assessment)
                record['rows'].append(row);save(out/'status.json',record)
            record['status']='PASS_H40_CORRECTNESS_ONLY';save(out/'accuracy.json',record)
            print(json.dumps(record,indent=2),flush=True)
        else:
            runout=out/'profile';prefix=runout/'capture'
            command=[a.nsys,'profile','--trace=cuda,nvtx','--sample=none','--cpuctxsw=none',
                '--force-overwrite=false','-o',str(prefix)]+own_command(exe,a.sequence,a.samples)
            log,assessment=monitored(command,runout,env,a.gap_timeout,a.timeout)
            db=runout/'capture.sqlite'
            with (out/'nsys_export.log').open('w') as export_log:
                subprocess.run([a.nsys,'export','--type=sqlite','--output',str(db),str(runout/'capture.nsys-rep')],check=True,stdout=export_log,stderr=subprocess.STDOUT)
            from run_ablation import kernel_times
            times,attrs,kernel=kernel_times(db,a.samples)
            assert len(times)==a.samples and all(math.isfinite(t) and t>0 for t in times)
            result=dict(status='SHORT_BATCH_RECORDED',arm=a.arm,sequence=a.sequence,h=40,samples_ms=times,
                best_ms=min(times),median_ms=statistics.median(times),best_tflops=4*40*a.sequence*a.sequence*128/(min(times)*1e9),
                kernel=kernel,attributes=attrs,digests=check_digest(log.read_text(),a.sequence),assessment=assessment,
                provenance=provenance,accuracy_gate=gate,
                gpu_metric='Only NSYS main-kernel GPU durations; ten warmups discarded, host/JIT/init/gap/synchronization/reporting excluded',
                comparison_scope='Same B1 H40 D128 dense FA FLOP convention as LP; LP and own input generation/layout/output dtype differ')
            save(out/'result.json',result);record.update(status='SHORT_BATCH_RECORDED',result=result)
            print(json.dumps(result,indent=2),flush=True)
    except BaseException as error:
        record.update(status='STOPPED',reason=repr(error));raise
    finally:save(out/'status.json',record)


if __name__=='__main__':main()
