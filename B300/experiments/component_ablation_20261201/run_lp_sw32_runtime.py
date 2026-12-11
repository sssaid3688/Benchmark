"""Independent correct-math hw32/sw32 loaded identity, NSYS timing and counters.

Default is CPU plan only. Root alone schedules --run. Every shape is compiled
fresh from its hashed overlay, exported, required to match that arm's complete
q8193 cubin, and AOT-reloaded before capture. No original gates are reused.
"""
import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import statistics
import subprocess
import sys

from prepare_lp_sw32_overlay import validate,sha,save
from extract_lp_ncu_cubin import extract
from prepare_lp_correction_patch import parse_sections,parse_ncu,canonical,encode
from run_lp_sw32_smoke import tensor_hash

P=Path(__file__).resolve().parent
REPO=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'

def catalog(a):
    manifest=validate(a.overlay);smoke=json.loads(a.smoke_gate.read_text())
    assert smoke['status']=='PASS_SW32_CORRECTNESS_SAME_QUANTIZED_INPUTS' and smoke['required_full_suite_complete']
    assert smoke['overlay_manifest_sha256']==sha((a.overlay/'manifest.json').read_bytes())
    assert smoke['driver_sha256']==sha((P/'run_lp_sw32_smoke.py').read_bytes())
    assert {r['sequence'] for r in smoke['rows']}=={127,129,257,8193} and len(smoke['rows'])==4
    for row in smoke['rows']:
        assert row['bitwise_equal'] and row['same_input_hashes'] and row['different_elements']==0
        assert row['hw32_golden']['pass'] and row['sw32_golden']['pass']
    records={}
    for run in smoke['runs']:
        path=Path(run['worker_json']);assert sha(path.read_bytes())==run['worker_sha256']
        data=json.loads(path.read_text());assert data['status']=='PASS_SOURCE_ARM_SMOKE_AOT_EXPORTED'
        assert data['overlay_manifest_sha256']==smoke['overlay_manifest_sha256'] and data['driver_sha256']==smoke['driver_sha256']
        assert data['finite'] and data['repeat_bitwise_equal'] and data['AOT_roundtrip_bitwise_equal'] and data['against_original_bf16_FP32_golden']['pass']
        assert sha(Path(run['log']).read_bytes())==run['log_sha256']
        records[run['arm'],run['sequence']]=(path,data)
    assert set(records)=={(arm,q) for arm in ('hw32','sw32') for q in (127,129,257,8193)}
    path,selected=records[a.arm,8193];cubin=path.parent/'compiled.cubin'
    raw=cubin.read_bytes();assert sha(raw)==selected['cubin_sha256']
    _,details=extract(raw);assert details['text_sections']==selected['extracted_ELF']['text_sections']
    assert len(details['text_sections'])==1
    section=details['text_sections'][0];function=section['section'].removeprefix('.text.')
    body=parse_sections((path.parent/'compiled.sass').read_text())[function]
    words=encode(body);assert sha(words)==section['sha256']
    assert raw[section['offset']:section['offset']+section['bytes']]==words
    prov=dict(driver_sha256=sha(Path(__file__).read_bytes()),source_overlay_manifest_sha256=smoke['overlay_manifest_sha256'],
        smoke_gate_sha256=sha(a.smoke_gate.read_bytes()),smoke_driver_sha256=smoke['driver_sha256'],
        selected_q8193_worker_sha256=sha(path.read_bytes()),selected_cubin_sha256=sha(raw),
        function=function,function_sha256=sha(words),arm=a.arm,shape_family=[1,40,'S',128],
        helper_sha256={name:sha((P/name).read_bytes()) for name in ('prepare_lp_sw32_overlay.py','extract_lp_ncu_cubin.py','prepare_lp_correction_patch.py','run_own_h40_opportunistic.py')})
    return manifest,selected,cubin,body,prov

def check_identity(path,prov):
    d=json.loads(path.read_text())
    assert d['status']=='PASS_SW32_EXACT_LOADED_IDENTITY' and d['provenance']==prov
    assert d['actual_full_function_bytes_match'] and d['selected_source_matches'] and d['output_matches_smoke']
    assert sha(Path(d['ncu_report']).read_bytes())==d['report_sha256']
    return dict(path=str(path),sha256=sha(path.read_bytes()))

def worker(a):
    manifest,prior,cubin,body,prov=catalog(a)
    if a.phase!='identity':check_identity(a.identity_gate,prov)
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    assert not any(k.startswith(('LP_FA4','FLASH_ATTENTION','FA_','CUTE_','CUTLASS_')) for k in os.environ)
    assert not any(k=='lp_fa4' or k.startswith('lp_fa4.') for k in sys.modules)
    root=(a.overlay/a.arm).resolve();sys.path.insert(0,str(root));sys.dont_write_bytecode=True
    spec=importlib.util.spec_from_file_location('lp_sw32_runtime_original_bench',a.repo/'comparison_b300/bench_lpfa4.py')
    bench=importlib.util.module_from_spec(spec);spec.loader.exec_module(bench)
    options=argparse.Namespace(repo=a.repo,heads=40,seed=0,distribution='normal')
    metadata=bench.metadata(options);assert metadata==prior['metadata']
    record=dict(status='STARTING',phase=a.phase,sequence=a.sequence,arm=a.arm,provenance=prov,metadata=metadata,
        source_overlay=str(root),old_gates_reused=False,globaltimer=False)
    save(a.out_dir/'run.json',record)
    cache=None;key=None;compiled=None
    try:
        import torch
        import cutlass.cute as cute
        import lp_fa4.cute.interface as interface
        import lp_fa4.cute.cache_utils as cache_utils
        assert not cache_utils.CUTE_DSL_CACHE_ENABLED
        torch.set_grad_enabled(False);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False;torch.cuda.set_device(0)
        original,meta,operands=bench.prepare(torch,options,a.sequence)
        fn=bench.callable_for('mxfp8_broadcast_b1',original,meta,operands)
        cache=interface._flash_attn_fwd.compile_cache;assert not cache.cache
        baseline=fn().clone();torch.cuda.synchronize();assert bool(torch.isfinite(baseline).all())
        assert tuple(baseline.shape)==(a.sequence,40,128) and len(cache.cache)==1
        key,compiled=next(iter(cache.cache.items()));obj=a.out_dir/'current_shape.o'
        compiled.export_to_c(object_file_path=str(obj),function_name='lp_forward')
        actual,extraction=extract(obj.read_bytes());expected=cubin.read_bytes()
        (a.out_dir/'current_shape.cubin').write_bytes(actual)
        record.update(current_shape_cubin_sha256=sha(actual),current_shape_object_sha256=sha(obj.read_bytes()),
            expected_q8193_cubin_sha256=sha(expected),current_shape_ELF=extraction)
        save(a.out_dir/'run.json',record)
        assert actual==expected,'Current-shape complete cubin differs: retain and inspect; do not silently load q8193 launch metadata'
        module=cute.runtime.load_module(str(obj),enable_tvm_ffi=True);cache.cache[key]=getattr(module,'lp_forward')
        selected=fn();torch.cuda.synchronize();assert bool(torch.equal(selected,baseline))
        loaded={}
        for name,mod in sys.modules.items():
            if (name=='lp_fa4' or name.startswith('lp_fa4.')) and getattr(mod,'__file__',None):
                f=Path(mod.__file__).resolve();assert f.is_relative_to(root)
                relative=f.relative_to(root/'lp_fa4').as_posix();actual_sha=sha(f.read_bytes())
                assert actual_sha==manifest['arms'][a.arm]['files'][relative];loaded[name]=dict(path=str(f),sha256=actual_sha)
        record.update(loaded_sources_after_compile=loaded,finite=True,AOT_roundtrip_bitwise_equal=True)
        if a.phase=='identity':
            record['output_digest']=tensor_hash(torch,selected);assert record['output_digest']==prior['output']
        warmup=0 if a.phase=='identity' else 10
        for _ in range(warmup):selected=fn()
        torch.cuda.synchronize()
        count=1 if a.phase=='identity' else 2
        record.update(status='CAPTURE_PENDING',warmup=warmup,captured_forward_calls=count,setup_forwards_outside_warmup=2)
        save(a.out_dir/'run.json',record)
        cudart=torch.cuda.cudart();cudart.cudaProfilerStart()
        try:
            for _ in range(count):selected=fn()
            torch.cuda.synchronize()
        finally:cudart.cudaProfilerStop()
        record.update(status='CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT',post_capture_finite=bool(torch.isfinite(selected).all()),post_capture_bitwise_equal_to_baseline=bool(torch.equal(selected,baseline)))
        assert record['post_capture_finite'] and record['post_capture_bitwise_equal_to_baseline']
        if a.phase=='identity':
            record['output_digest']=tensor_hash(torch,selected);assert record['output_digest']==prior['output']
    except BaseException as error:record.update(status='STOPPED_RETAINED_ARTIFACTS',error=repr(error));raise
    finally:
        if cache is not None and compiled is not None:cache.cache[key]=compiled
        save(a.out_dir/'run.json',record)

def ncu_audit(a,prefix,body,result):
    report=prefix.with_suffix('.ncu-rep');raw=report.read_bytes();words=encode(body)
    assert raw.count(words)==1,'Complete selected function must occur exactly once in actual report'
    source=subprocess.check_output([a.ncu,'--config-file','off','--import',str(report),'--page','source','--print-source','sass'],text=True)
    (a.out_dir/'kernel_sass.txt').write_text(source)
    actual,_=parse_ncu(source)
    assert [canonical(x['asm']) for x in actual]==[canonical(x['asm']) for x in body]
    assert 'GLOBALTIMER' not in source.upper()
    result.update(ncu_report=str(report),report_sha256=sha(raw),actual_full_function_bytes_match=True,selected_source_matches=True,function_sha256=sha(words))
    with (a.out_dir/'capture.csv').open('w') as f,(a.out_dir/'export.log').open('w') as e:
        subprocess.run([a.ncu,'--config-file','off','--import',str(report),'--page','raw','--csv','--print-units','base'],stdout=f,stderr=e,check=True)
    from prepare_ordinary_counter_run import read_raw_csv
    values,units=read_raw_csv(a.out_dir/'capture.csv')
    return values,units

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--run',action='store_true');ap.add_argument('--worker',action='store_true');ap.add_argument('--check-only',action='store_true')
    ap.add_argument('--phase',choices=('identity','perf','counters'),required=True);ap.add_argument('--arm',choices=('hw32','sw32'),required=True)
    ap.add_argument('--sequence',type=int,choices=(8193,170100,510300),default=8193);ap.add_argument('--repo',type=Path,default=REPO)
    ap.add_argument('--overlay',type=Path,default=P/'lp_sw32_overlay_v1');ap.add_argument('--smoke-gate',type=Path,default=P/'lp_sw32_smoke_full_v1/smoke.json')
    ap.add_argument('--identity-gate',type=Path);ap.add_argument('--out-dir',type=Path,required=True)
    ap.add_argument('--nsys',default='/usr/local/bin/nsys');ap.add_argument('--ncu',default=NCU);ap.add_argument('--gap-timeout',type=float,default=60);ap.add_argument('--timeout',type=float,default=1500)
    a=ap.parse_args();assert (a.phase=='identity')==(a.sequence==8193);assert not(a.run and a.check_only)
    assert 0<a.gap_timeout<=120 and 0<a.timeout<=1800
    if a.identity_gate is None:a.identity_gate=P/f'lp_sw32_identity_{a.arm}_v1/identity.json'
    if not a.run and not a.check_only and not a.worker:
        print(json.dumps(dict(status='PLAN_ONLY_NO_GPU',phase=a.phase,arm=a.arm,shape=[1,40,a.sequence,128],
            warmup=0 if a.phase=='identity' else 10,capture_calls=1 if a.phase=='identity' else 2,NCU_selected_launches=1 if a.phase!='perf' else 0,
            clock_changes=False,full_current_shape_cubin_match_required=True,old_gates_reused=False,globaltimer=False),indent=2));return
    manifest,prior,cubin,body,prov=catalog(a)
    identity=check_identity(a.identity_gate,prov) if a.phase!='identity' else None
    if a.check_only:
        print(json.dumps(dict(status='CPU_SOURCE_AND_SMOKE_GATE_PASS',provenance=prov,identity_gate=identity,GPU_launches=0),indent=2));return
    assert sys.platform.startswith('linux')
    if a.worker:worker(a);return
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True);a.out_dir=a.out_dir.resolve()
    sys.path.insert(0,str(P.parent/'ldred_model_20261127'))
    from run_own_h40_opportunistic import monitored
    from run_combo_counters import METRICS,OPS,INST,READ,WRITE,integer
    command=[str(a.repo/'.venv-cu13/bin/python'),'-u',str(Path(__file__).resolve()),'--worker','--phase',a.phase,'--arm',a.arm,'--sequence',str(a.sequence),
        '--repo',str(a.repo),'--overlay',str(a.overlay.resolve()),'--smoke-gate',str(a.smoke_gate.resolve()),'--identity-gate',str(a.identity_gate.resolve()),'--out-dir',str(a.out_dir/'worker')]
    prefix=a.out_dir/'profile/capture'
    metrics=METRICS if a.phase=='counters' else ['gpu__time_duration.sum','sm__cycles_elapsed.avg']
    if a.phase=='perf':command=[a.nsys,'profile','--trace=cuda','--sample=none','--cpuctxsw=none','--capture-range=cudaProfilerApi','--capture-range-end=stop','--force-overwrite=false','-o',str(prefix)]+command
    else:command=[a.ncu,'--config-file','off','--clock-control','none','--cache-control','none','--profile-from-start','off','--replay-mode','kernel','--kernel-name-base','demangled','--kernel-name','regex:.*FlashAttentionForwardSm100.*','--launch-count','1','--metrics',','.join(metrics),'--export',str(prefix)]+command
    record=dict(status='STARTING',provenance=prov,phase=a.phase,arm=a.arm,sequence=a.sequence,command=command,identity_gate=identity,clock_control='none',pipeline_boost_state='omitted',whole_exclusive_window=False)
    save(a.out_dir/'status.json',record)
    try:
        env=dict(os.environ)
        for key in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(key,None)
        log,obs=monitored(command,a.out_dir/'profile',env,a.gap_timeout,a.timeout)
        result=json.loads((a.out_dir/'worker/run.json').read_text());assert result['provenance']==prov
        assert result['status']=='CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT' and result['post_capture_finite'] and result['post_capture_bitwise_equal_to_baseline']
        result.update(observation=obs,worker_json_sha256=sha((a.out_dir/'worker/run.json').read_bytes()),log_sha256=sha(log.read_bytes()),clean_best=False,identity_gate=identity)
        acceptable={'NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS','CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES'}
        eligible=set(obs['labels'])==acceptable and not obs.get('boundary_query_foreign',[])
        result['eligible_for_observed_gap_comparison']=eligible
        if a.phase=='perf':
            db=prefix.with_suffix('.sqlite')
            with (a.out_dir/'nsys_export.log').open('w') as f:subprocess.run([a.nsys,'export','--type=sqlite','--output',str(db),str(prefix.with_suffix('.nsys-rep'))],stdout=f,stderr=subprocess.STDOUT,check=True)
            with sqlite3.connect(f'file:{db.as_posix()}?mode=ro',uri=True) as con:
                names=dict(con.execute('SELECT id,value FROM StringIds'))
                rows=con.execute('SELECT start,end,demangledName,gridX,gridY,gridZ,blockX,blockY,blockZ,registersPerThread,staticSharedMemory,dynamicSharedMemory FROM CUPTI_ACTIVITY_KIND_KERNEL ORDER BY start').fetchall()
            assert len(rows)==2 and all('FlashAttentionForwardSm100' in names[r[2]] and r[1]>r[0] for r in rows)
            assert len({tuple(r[2:]) for r in rows})==1
            assert all(list(r[3:9])==[148,1,1,512,1,1] and list(r[10:12])==[0,190464] for r in rows),'Explicitly audit changed launch resources before proceeding'
            times=[(r[1]-r[0])/1e6 for r in rows]
            result.update(status='RECORDED_SW32_SHORT_MAIN_KERNEL_PERFORMANCE',samples_ms=times,observed_best_ms=min(times),best_ms=min(times) if eligible else None,median_ms=statistics.median(times),
                effective_dense_FA_tflops_at_observed_best=4*40*a.sequence*a.sequence*128/(min(times)*1e9),sqlite=str(db),sqlite_sha256=sha(db.read_bytes()),kernel=names[rows[0][2]],raw_kernel_records=[list(r) for r in rows],timing='Only two NSYS GPU main-kernel durations. Ten warmups, setup, host loop and waits excluded.')
            save(a.out_dir/'result.json',result)
        else:
            values,units=ncu_audit(a,prefix,body,result)
            assert all(x in values and math.isfinite(float(values[x].replace(',',''))) for x in metrics)
            passes=integer(values['profiler__replayer_passes']);assert 1<=passes<=5
            result.update(metrics={x:values[x] for x in metrics},units={x:units[x] for x in metrics},replay_passes=passes,diagnostic_timing_only=True)
            if a.phase=='identity':
                assert result['output_digest']==prior['output'];result.update(status='PASS_SW32_EXACT_LOADED_IDENTITY',output_matches_smoke=True)
                save(a.out_dir/'identity.json',result)
            else:
                c=40*((a.sequence+255)//256);n=(a.sequence+127)//128;w=c*n
                assert integer(values[OPS])==4*w*256*128*128 and integer(values[INST])==16*w
                seconds=float(values['gpu__time_duration.sum'].replace(',',''))*{'ns':1e-9,'nsecond':1e-9,'us':1e-6,'usecond':1e-6,'second':1.}[units['gpu__time_duration.sum']]
                result.update(status='RECORDED_SW32_EXACT_LOADED_COUNTERS',logical_double_Q_tiles=c,KV_steps=n,expected_actual_FP8_ops=4*w*256*128*128,expected_tensor_instructions=16*w,
                    raw_tmem_reads=integer(values[READ]),raw_tmem_writes=integer(values[WRITE]),average_SM_cycles_over_duration_MHz=float(values['sm__cycles_elapsed.avg'].replace(',',''))/seconds/1e6,
                    tmem_interpretation='Raw LDT/STT counters, no unverified physical-byte conversion. Native O correction count can vary with data; compare hw32/sw32 only after same-input correctness and exact dynamic work audits.')
                save(a.out_dir/'result.json',result)
        record['status']=result['status'];print(json.dumps(dict(status=result['status'],arm=a.arm,sequence=a.sequence)),flush=True)
    except BaseException as error:record.update(status='STOPPED_RETAINED_EVIDENCE',error=repr(error));raise
    finally:save(a.out_dir/'status.json',record)

if __name__=='__main__':main()
