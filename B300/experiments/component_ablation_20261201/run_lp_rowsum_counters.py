"""Ordinary counters for the frozen row-sum worker. CPU plan by default.

One NCU-selected launch, no timer, no clock changes, no source or gate edits.
Keep/freeze share the same fixed O policy and expected MMA/TMEM work model.
"""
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
import run_lp_rowsum_policy as rowsum
from prepare_lp_correction_patch import parse_sections,encode,parse_ncu,canonical
from run_combo_counters import METRICS,OPS,INST,READ,WRITE,integer
from run_lp_ncu_single import available_metrics,sha,save
from idle_resident_monitor import ResidentMonitor,assess


def logical_model(sequence,policy):
    assert sequence in (170100,510300) and policy in ('skip','execute')
    c=40*((sequence+255)//256);n=(sequence+127)//128;w=c*n
    stats=1024*c*(n-1);u=0 if policy=='skip' else 131072*c*(n-1)
    result=dict(logical_double_q_tiles=c,kv_steps=n,steps=w,expected_fp8_ops=4*w*256*128*128,
        expected_tensor_instructions=16*w,score_reads_logical_B=131072*w,packed_P_writes_logical_B=32768*w,
        scale_read_write_logical_B=stats,final_O_read_logical_B=131072*c,correction_read_write_logical_B=u,
        raw_unit_factor_hypothesis=256,excludes='MMA/UTCCP TMEM traffic; this models only LDT/STT payloads',
        same_for_keep_freeze=True)
    result['read_logical_B']=131072*w+stats+131072*c+u
    result['write_logical_B']=32768*w+stats+u
    assert result['read_logical_B']%256==result['write_logical_B']%256==0
    result['predicted_raw_read']=result['read_logical_B']//256
    result['predicted_raw_write']=result['write_logical_B']//256
    return result


def clock_samples(samples):
    active=[];all_values=[]
    for s in samples:
        try:
            util,sm,mem=map(float,s['gpu'].split(',')[:3])
            all_values.append((sm,mem))
            if util>=50:active.append((sm,mem))
        except (KeyError,ValueError):pass
    def ranges(values):
        return dict(samples=len(values),SM_MHz=[min(x[0] for x in values),max(x[0] for x in values)] if values else None,
            MEM_MHz=[min(x[1] for x in values),max(x[1] for x in values)] if values else None)
    return dict(whole_process=ranges(all_values),util_ge50_samples=ranges(active),
        scope='Whole process including preparation/warmups/replay and second unprofiled forward; not exact selected kernel')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    mode=ap.add_mutually_exclusive_group();mode.add_argument('--run',action='store_true');mode.add_argument('--check-only',action='store_true')
    ap.add_argument('--sum-mode',choices=('keep','freeze'),required=True)
    ap.add_argument('--policy',choices=('skip','execute'),required=True)
    ap.add_argument('--sequence',type=int,choices=(170100,510300),required=True)
    ap.add_argument('--out-dir',type=Path,required=True)
    ap.add_argument('--timeout',type=float,default=900)
    a=ap.parse_args();assert 0<a.timeout<=1800
    out=a.out_dir.resolve();model=logical_model(a.sequence,a.policy)
    plan=dict(shape=[1,40,a.sequence,128],sum_mode=a.sum_mode,policy=a.policy,metrics=METRICS,
        warmup=10,worker_calls_in_capture=2,selected_ncu_launches=1,max_passes=5,
        clock_control='none',pipeline_boost_state='omitted',globaltimer=False,original_worker_unchanged=True,
        performance_claim=False,model=model)
    if not a.run and not a.check_only:
        print(json.dumps(dict(status='CPU_PLAN_NO_GPU',**plan),indent=2));return
    a.metric_pack='compute';selected,availability=available_metrics(a);assert selected==METRICS
    manifest,variants,provenance,_=rowsum.artifacts(P/'lp_rowsum_patch_cpu_v1')
    value=variants[a.sum_mode,a.policy]
    parent_path=P/f'lp_guard_smoke_{a.policy}_v1/smoke.json'
    parent=rowsum.guard.gate(parent_path,'PASS_PATCHED_POLICY_SMOKE',a.policy,provenance['parent_guard_provenance'])
    smoke=P/f'lp_rowsum_smoke_{a.sum_mode}_{a.policy}_v1/smoke.json'
    identity=P/f'lp_rowsum_identity_{a.sum_mode}_{a.policy}_v1/identity.json'
    gates=[rowsum.arm_gate(smoke,rowsum.SMOKE_PASS,value,provenance,parent),
        rowsum.arm_gate(identity,rowsum.IDENTITY_PASS,value,provenance,parent)]
    command=[rowsum.guard.NCU,'--config-file','off','--clock-control','none','--cache-control','none',
        '--profile-from-start','off','--replay-mode','kernel','--kernel-name-base','demangled',
        '--kernel-name','regex:.*FlashAttentionForwardSm100.*','--launch-count','1','--metrics',','.join(selected),
        '--export',str(out/'capture'),str(rowsum.guard.REPO/'.venv-cu13/bin/python'),'-u',str(P/'run_lp_rowsum_policy.py'),
        '--run','--worker','--phase','perf','--sum-mode',a.sum_mode,'--policy',a.policy,'--sequence',str(a.sequence),
        '--smoke-gate',str(smoke),'--identity-gate',str(identity),'--parent-smoke-gate',str(parent_path),'--out-dir',str(out/'worker')]
    plan.update(availability=availability,command=command,gates=gates,parent_smoke=parent,provenance=provenance,arm=value['arm'])
    if a.check_only:
        print(json.dumps(dict(status='PASS_CPU_ROWSUM_COUNTER_GATES',GPU_launches=0,**plan),indent=2));return
    assert sys.platform.startswith('linux') and not out.exists();out.mkdir(parents=True)
    from run_ablation import gpu_state,process_identity
    from run_keep_score_load_nop import clock_state
    from prepare_ordinary_counter_run import read_raw_csv
    record=dict(status='WAITING_FOR_OBSERVED_GAP',plan=plan,wrapper_sha256=sha(Path(__file__)))
    save(out/'status.json',record);monitor=ResidentMonitor(out,gpu_state,clock_state).start();proc=None
    try:
        monitor.wait_start_gap(timeout=60)
        env=dict(os.environ)
        for key in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(key,None)
        with (out/'run.log').open('w') as stream:
            stream.write('COMMAND '+json.dumps(command)+'\n');stream.flush()
            start=time.monotonic_ns()
            proc=subprocess.Popen(command,stdout=stream,stderr=subprocess.STDOUT,env=env,start_new_session=True)
            monitor.owner=proc.pid;ident=process_identity(proc.pid)
            if ident:monitor.known[proc.pid]=ident['start_ticks']
            record.update(status='RUNNING',pid=proc.pid);save(out/'status.json',record)
            while proc.poll() is None:
                passes=[int(x) for x in re.findall(r'(\d+)\s+passes?\b',(out/'run.log').read_text())]
                assert not passes or max(passes)<=5,'Stop only own capture if NCU announces >5 passes'
                assert (time.monotonic_ns()-start)/1e9<a.timeout,'Own capture timeout'
                time.sleep(.1)
            stop=time.monotonic_ns()
        assert proc.returncode==0,'NCU/worker failed; preserve log'
        monitor.close()
        worker=json.loads((out/'worker/run.json').read_text())
        assert worker['status']=='CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT' and worker['captured_forward_calls']==2 and worker['warmup']==10
        assert worker['provenance']==provenance and worker['arm']==value['arm'] and worker['post_capture_finite']
        assert worker['selected_cubin_sha256']==value['sha256'] and worker['exact_original_cubin_occurrences_in_current_shape_object']==1
        if a.sum_mode=='keep':assert worker['post_capture_bitwise_equal_to_keep']
        report=out/'capture.ncu-rep';raw=report.read_bytes()
        functions=parse_sections(subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',value['cubin']],text=True))
        assert {name:rowsum.sha(encode(body)) for name,body in functions.items()}==value['full_function_sha256']
        body=functions[manifest['loaded_function']];words=encode(body);assert raw.count(words)==1
        source=subprocess.check_output([rowsum.guard.NCU,'--config-file','off','--import',str(report),'--page','source','--print-source','sass'],text=True)
        (out/'kernel_sass.txt').write_text(source);actual,_=parse_ncu(source)
        assert [canonical(x['asm']) for x in actual]==[canonical(x['asm']) for x in body]
        assert 'GLOBALTIMER' not in source.upper()
        with (out/'capture.csv').open('w') as stream,(out/'export.log').open('w') as errors:
            subprocess.run([rowsum.guard.NCU,'--config-file','off','--import',str(report),'--page','raw','--csv','--print-units','base'],stdout=stream,stderr=errors,check=True)
        values,units=read_raw_csv(out/'capture.csv') # Enforces exactly one profiled row.
        passes=integer(values['profiler__replayer_passes']);assert 1<=passes<=5
        for metric in selected:assert math.isfinite(float(values[metric].replace(',','')))
        assert integer(values[OPS])==model['expected_fp8_ops']
        assert integer(values[INST])==model['expected_tensor_instructions']
        for field,expected in [('launch__grid_dim_x',148),('launch__grid_dim_y',1),('launch__grid_dim_z',1),
            ('launch__block_size',512),('launch__shared_mem_per_block_dynamic',190464),('launch__shared_mem_per_block_static',0)]:
            assert integer(values[field])==expected,(field,values[field])
        model['predictions_equal_measured']=integer(values[READ])==model['predicted_raw_read'] and integer(values[WRITE])==model['predicted_raw_write']
        duration_ns=float(values['gpu__time_duration.sum'].replace(',',''))
        cycles=float(values['sm__cycles_elapsed.avg'].replace(',',''))
        assert duration_ns>0 and cycles>0
        record.update(status='RECORDED_EXACT_ROWSUM_COUNTERS',metrics={x:values[x] for x in selected},
            units={x:units[x] for x in selected},passes=passes,model=model,observation=assess(monitor.samples,start,stop),
            sampled_clocks=clock_samples(monitor.samples),
            average_SM_cycles_over_duration_MHz=cycles/duration_ns*1000 if units['gpu__time_duration.sum']=='nsecond' else None,
            exact_loaded_function_verified=True,selected_source_matches_expected=True,report_sha256=sha(report),
            worker_sha256=sha(out/'worker/run.json'),monitor_scope='whole profiled process, not exact selected launch',
            timing='NCU diagnostic only; compare matched policy NSYS for performance. Frequency differences must be reported.')
        save(out/'result.json',record)
        print(json.dumps(dict(status=record['status'],arm=value['arm'],sequence=a.sequence,passes=passes,
            model_agrees=model['predictions_equal_measured'],metrics=record['metrics'],observation=record['observation'])),flush=True)
    except BaseException as error:
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid,signal.SIGTERM)
            try:proc.wait(timeout=10)
            except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
        record.update(status='STOPPED_RETAINED_EVIDENCE',error=repr(error));raise
    finally:monitor.close();save(out/'status.json',record)


if __name__=='__main__':main()
