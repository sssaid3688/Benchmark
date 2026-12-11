"""One H40 LP-FA4 ordinary-counter capture; default is a CPU-only plan."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

from run_combo_counters import METRICS,OPS,INST,READ,WRITE,integer
from idle_resident_monitor import ResidentMonitor,assess

P=Path(__file__).resolve().parent
REPO=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
MEMORY_GROUPS={
    'traffic':['gpu__time_duration.sum','sm__cycles_elapsed.avg',
        'sm__inst_executed_pipe_tma_pred_on_any.sum','l1tex__tmain_requests.sum',
        'l1tex__m_xbar2l1tex_read_bytes_mem_global_op_tma_ld.sum',
        'l1tex__m_l1tex2xbar_write_bytes_mem_global_op_tma_st.sum',
        'lts__t_bytes.sum','lts__t_sector_hit_rate.pct','dram__bytes.sum'],
    'smem':['gpu__time_duration.sum','sm__cycles_elapsed.avg',
        'l1tex__data_pipe_lsu_wavefronts_mem_shared_cmd_read.sum',
        'l1tex__data_pipe_lsu_wavefronts_mem_shared_cmd_write.sum',
        'l1tex__data_pipe_tc_wavefronts_mem_shared_op_utccp.sum',
        'l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_a.sum',
        'l1tex__data_pipe_tc_wavefronts_mem_shared_op_utcmma_matrix_b_scope_1cta.sum']}
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def save(path,data):path.write_text(json.dumps(data,indent=2)+'\n')

def requested_metrics(args):
    return METRICS if getattr(args,'metric_pack','compute')=='compute' else MEMORY_GROUPS[args.memory_group]

def available_metrics(args):
    from prepare_ordinary_counter_run import catalog
    query=P/'ordinary_query_v1';metadata=json.loads((query/'availability.json').read_text())
    assert sha(query/'metric_bases.csv')==metadata['base_catalog_sha256']
    assert sha(query/'metric_suffixes.csv')==metadata['suffix_catalog_sha256']
    available=set(metadata['available_metrics']);extra=P/'lp_memory_1cta_suffix.csv'
    sources={str(query/'availability.json'):sha(query/'availability.json')}
    if extra.exists() and extra.stat().st_size:
        values=catalog(extra.read_text())
        available.update(name for name,row in values.items() if row['available']);sources[str(extra)]=sha(extra)
    desired=requested_metrics(args);selected=[name for name in desired if name in available]
    missing=[name for name in desired if name not in available]
    assert all(name in selected for name in ['gpu__time_duration.sum','sm__cycles_elapsed.avg'])
    return selected,dict(requested=desired,available=selected,missing_or_unverified=missing,catalog_sha256=sources,
                         matrix_b_policy='1CTA only; never substitute scope_2cta',metadata_queries_launch_kernels=False)

def command_for(args,out,metrics=None):
    metrics=metrics or requested_metrics(args)
    return [NCU,'--config-file','off','--clock-control','none','--cache-control','none',
        '--profile-from-start','off','--replay-mode','kernel','--kernel-name-base','demangled',
        '--kernel-name','regex:.*FlashAttentionForwardSm100.*','--launch-count','1','--metrics',','.join(metrics),
        '--export',str(out/'capture'),str(REPO/'.venv-cu13/bin/python'),'-u',str(P/'lp_capture_hook_resident.py'),
        '--driver',str(REPO/'comparison_b300/bench_lpfa4.py'),'--events',str(out/'capture_events.jsonl'),
        '--telemetry',str(out/'latest_telemetry.json'),'--run','--mode','profile','--repo',str(REPO),
        '--arm',args.arm,'--sequence',str(args.sequence),'--samples','1','--warmup','10',
        '--accuracy-gate',str(args.accuracy_gate),'--output',str(out/'run.json')]

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',action='store_true')
    p.add_argument('--arm',choices=['mxfp8_default','mxfp8_broadcast_b1'],default='mxfp8_broadcast_b1')
    p.add_argument('--sequence',type=int,choices=[170100,510300],default=170100)
    p.add_argument('--metric-pack',choices=['compute','memory'],default='compute')
    p.add_argument('--memory-group',choices=['traffic','smem'],default='traffic')
    p.add_argument('--check-only',action='store_true',help='Read saved catalogs only, without GPU queries or kernels')
    p.add_argument('--accuracy-gate',type=Path,default=P/'lp_accuracy_opportunistic_v1/accuracy.json')
    p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--timeout',type=float,default=1200)
    args=p.parse_args();out=args.out_dir.resolve();metrics=requested_metrics(args);command=command_for(args,out)
    if args.run and args.check_only:p.error('--check-only cannot run GPU')
    plan=dict(status='PLAN_ONLY_NO_GPU',shape=[1,40,args.sequence,128],arm=args.arm,warmup=10,profiled_launches=1,
              metric_pack=args.metric_pack,memory_group=args.memory_group if args.metric_pack=='memory' else None,
              metrics=metrics,max_accepted_passes=5,clock_control='none',pipeline_boost_state='omitted',command=command,
              SourceCounters=False,globaltimer=False,timing='NCU diagnostic only; separate NSYS is performance',
              evidence='Original driver accuracy/source gate; actual NCU kernel name/report and offline SASS retained, no invented cubin equality')
    if not args.run and not args.check_only:print(json.dumps(plan,indent=2));return
    metrics,availability=available_metrics(args);command=command_for(args,out,metrics)
    plan.update(metrics=metrics,availability=availability,command=command)
    if args.check_only:print(json.dumps(dict(status='PASS_SAVED_CATALOG_CPU_CHECK',GPU_launches=0,plan=plan),indent=2));return
    assert sys.platform.startswith('linux') and not out.exists()
    gate=json.loads(args.accuracy_gate.read_text());assert gate['status']=='PASS'
    driver=REPO/'comparison_b300/bench_lpfa4.py';assert sha(driver)==gate['driver_sha256']
    out.mkdir(parents=True);old=P.parent/'ldred_model_20261127';sys.path.insert(0,str(old))
    from run_ablation import gpu_state,process_identity
    from run_keep_score_load_nop import clock_state
    from prepare_ordinary_counter_run import read_raw_csv
    record=dict(status='STARTING',plan=plan,driver_sha256=sha(driver),accuracy_sha256=sha(args.accuracy_gate),
                wrapper_sha256=sha(Path(__file__)),hook_sha256=sha(P/'lp_capture_hook_resident.py'),
                monitor_sha256=sha(P/'idle_resident_monitor.py'))
    save(out/'status.json',record);monitor=ResidentMonitor(out,gpu_state,clock_state).start();proc=None
    try:
        monitor.wait_start_gap()
        env=dict(os.environ)
        for key in ['PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT']:env.pop(key,None)
        # Do not set CUTE/CUTLASS keep/export environment overrides: preserve
        # the passing accuracy metadata and extract evidence from this report.
        with (out/'run.log').open('w') as log:
            log.write('COMMAND '+json.dumps(command)+'\n');log.flush()
            proc=subprocess.Popen(command,stdout=log,stderr=subprocess.STDOUT,env=env,start_new_session=True)
            monitor.owner=proc.pid;identity=process_identity(proc.pid)
            if identity:monitor.known[proc.pid]=identity['start_ticks']
            began=time.monotonic();record.update(status='RUNNING',pid=proc.pid);save(out/'status.json',record)
            while proc.poll() is None:
                announced=[int(x) for x in re.findall(r'(\d+)\s+passes?\b',(out/'run.log').read_text())]
                assert not announced or max(announced)<=5,'NCU announced >5 passes; reject/stop own capture'
                assert time.monotonic()-began<args.timeout,'NCU watchdog timeout'
                time.sleep(.1)
        assert proc.returncode==0,'NCU/driver failed; preserve log'
        # Allow the read-only pmon query in flight to finish; no GPU work here.
        monitor.close()
        run=json.loads((out/'run.json').read_text())
        assert run['status']=='CAPTURE_COMPLETE_NEEDS_KERNEL_COUNT_AUDIT' and run['captured_forward_calls']==1 and run['post_capture_last_output_finite']
        events={row['event']:row['monotonic_ns'] for row in map(json.loads,(out/'capture_events.jsonl').read_text().splitlines())}
        observation=assess(monitor.samples,events['capture_start_after'],events['capture_stop_before'])
        with (out/'ncu_export.log').open('w') as export_log,(out/'capture.csv').open('w') as csv:
            subprocess.run([NCU,'--config-file','off','--import',str(out/'capture.ncu-rep'),'--page','raw','--csv','--print-units','base'],stdout=csv,stderr=export_log,check=True)
        values,units=read_raw_csv(out/'capture.csv');passes=integer(values['profiler__replayer_passes'])
        assert 1<=passes<=5 and 'flash' in values['Kernel Name'].lower()
        for metric in metrics:assert metric in values and math.isfinite(float(values[metric].replace(',','')))
        with (out/'kernel_sass.txt').open('w') as sass,(out/'ncu_sass_export.log').open('w') as errors:
            sass_export=subprocess.run([NCU,'--config-file','off','--import',str(out/'capture.ncu-rep'),'--page','source','--print-source','sass'],stdout=sass,stderr=errors)
        sass_text=(out/'kernel_sass.txt').read_text()
        assert 'GLOBALTIMER' not in sass_text.upper(),'Unexpected timer code in captured LP kernel evidence'
        useful=4*40*args.sequence*args.sequence*128;actual_ops=integer(values[OPS]) if OPS in metrics else None
        result=dict(status='RECORDED_SINGLE_LP_COUNTER_CAPTURE',shape=[1,40,args.sequence,128],arm=args.arm,passes=passes,
                    metric_pack=args.metric_pack,memory_group=args.memory_group if args.metric_pack=='memory' else None,availability=availability,
                    actual_kernel_name=values['Kernel Name'],metrics={m:values[m] for m in metrics},units={m:units[m] for m in metrics},
                    effective_flops=useful,hardware_fp8_ops=actual_ops,hardware_tensor_instructions=integer(values[INST]) if INST in metrics else None,
                    hardware_to_effective_ops_ratio=actual_ops/useful if actual_ops is not None else None,
                    raw_tmem_reads=values.get(READ),raw_tmem_writes=values.get(WRITE),
                    report_sha256=sha(out/'capture.ncu-rep'),sass_export_returncode=sass_export.returncode,
                    sass_export_nonempty=bool(sass_text.strip()),exact_cubin_identity_verified=False,observation=observation,
                    diagnostic_duration_only=True,post_capture_output_finite=True,
                    limitation='One selected NCU launch and kernel replay, not clean performance. Hardware ops reported as measured; no borrowed C++ padded-work assertion. TC active is activity, not useful-FLOP efficiency. Raw TMEM units are not rescaled.')
        save(out/'result.json',result);record.update(status='RECORDED_SINGLE_LP_COUNTER_CAPTURE',result=result)
        print(json.dumps(result,indent=2),flush=True)
    except BaseException as error:
        if proc is not None and proc.poll() is None:
            os.killpg(proc.pid,signal.SIGTERM)
            try:proc.wait(timeout=10)
            except subprocess.TimeoutExpired:os.killpg(proc.pid,signal.SIGKILL);proc.wait()
        record.update(status='STOPPED',reason=repr(error));raise
    finally:
        monitor.close();save(out/'status.json',record)

if __name__=='__main__':main()
