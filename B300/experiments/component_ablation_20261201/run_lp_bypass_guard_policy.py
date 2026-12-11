"""Independent broader constant-P bypass x exact O-guard runtime; root schedules --run.

The installed package and earlier frozen runners/gates remain unchanged.
Source correctness is separate from deliberately altered oneadd/skip math.
"""
import argparse
import importlib.util
import json
import math
import os
from pathlib import Path
import sqlite3
import statistics
import subprocess
import sys

from prepare_lp_sw32_overlay import sha,save
from prepare_lp_bypass_guard_patch import validate as validate_overlay
from extract_lp_ncu_cubin import extract
from prepare_lp_correction_patch import parse_sections,encode,controls,audit_guards
from run_lp_sw32_smoke import tensor_hash
from run_lp_sw32_runtime import ncu_audit,REPO,NCU

P=Path(__file__).resolve().parent
PARENTS=('oneadd_keep_loads','oneadd_zero_bypass_score')
POLICIES=('skip','execute')

def catalog(a):
    mp=a.artifacts/'manifest.json';m=json.loads(mp.read_text())
    assert m['status']=='CPU_BYPASS_GUARDS_EXACT_PATCH_PASS_RUNTIME_PENDING'
    source_smoke=Path(m['source_smoke']);assert sha(source_smoke.read_bytes())==m['source_smoke_sha256']
    source=json.loads(source_smoke.read_text());assert source['status']=='PASS_BYPASS_SOURCE_DIAGNOSTIC_SAME_QUANTIZED_INPUTS'
    root=Path(m['source_overlay']);overlay=validate_overlay(root)
    assert sha((root/'manifest.json').read_bytes())==m['source_overlay_manifest_sha256']==source['overlay_manifest_sha256']
    assert source['driver_sha256']==sha((P/'lp_bypass_score_cpu_v1/run_smoke.py').read_bytes())
    assert m['broader_constant_P_diagnostic'] and m['strict_ADD_pack_retained'] is False
    assert source['strict_static_add_pack_shape_retained'] is False and source['same_inputs']
    assert set(m['parents'])==set(PARENTS)
    variants={(x['parent_arm'],x['policy']):x for x in m['variants']}
    assert set(variants)=={(parent,policy) for parent in PARENTS for policy in ('native','skip','execute')}
    all_functions={}
    for name,parent in m['parents'].items():
        wp=Path(parent['worker_json']);assert sha(wp.read_bytes())==parent['worker_sha256']
        worker=json.loads(wp.read_text());assert worker['status']=='PASS_BYPASS_SOURCE_DIAGNOSTIC_AOT_EXPORTED'
        assert worker['opcode_counts'].get('UTCQMMA')==48 and worker['shape']==[1,40,8193,128]
        assert worker['arm']==name and worker['finite'] and worker['repeat_bitwise_equal'] and worker['AOT_roundtrip_bitwise_equal']
        assert worker['manifest_sha256']==m['source_overlay_manifest_sha256']
        native=Path(parent['cubin']).read_bytes();assert sha(native)==parent['sha256']==worker['cubin_sha256']
        functions=parse_sections((wp.parent/'compiled.sass').read_text());assert len(functions)==1
        fn=parent['loaded_function'];body=functions[fn];words=encode(body)
        assert sha(words)==parent['function_sha256'] and native.count(words)==1
        checked=audit_guards(body);assert checked==parent['audit']
        all_functions[name]=(worker,fn,body)
        start=native.index(words)
        for policy,nibble in (('native',None),('skip',7),('execute',15)):
            v=variants[name,policy];raw=Path(v['cubin']).read_bytes();assert sha(raw)==v['sha256']
            assert v['resources_identical'] and v['all_non_guard_bytes_identical'] and len(raw)==len(native)
            expected=bytearray(native);copied=[dict(x) for x in body]
            for g in checked['guards'] if nibble is not None else []:
                item=copied[g['guard_pc']//16];before=dict(item)
                item['lo']=(item['lo']&~(15<<12))|(nibble<<12)
                item['asm']=('' if policy=='skip' else '@!PT ')+f"BRA 0x{g['target_pc']:x}"
                assert controls(item)==controls(before)
                expected[start+item['pc']:start+item['pc']+8]=item['lo'].to_bytes(8,'little')
            assert bytes(expected)==raw
            delta=[i for i,(x,y) in enumerate(zip(native,raw)) if x!=y]
            assert delta==v['changed_bytes'] and len(delta)==(0 if policy=='native' else 2)
            assert v['full_function_sha256'][fn]==sha(encode(copied))
    parent=m['parents'][a.parent_arm];prior,function,parent_body=all_functions[a.parent_arm];value=variants[a.parent_arm,a.policy]
    selected_body=[dict(x) for x in parent_body]
    for g in parent['audit']['guards']:
        x=selected_body[g['guard_pc']//16];x['lo']=(x['lo']&~(15<<12))|((7 if a.policy=='skip' else 15)<<12)
        x['asm']=('' if a.policy=='skip' else '@!PT ')+f"BRA 0x{g['target_pc']:x}"
    prov=dict(driver_sha256=sha(Path(__file__).read_bytes()),patch_manifest_sha256=sha(mp.read_bytes()),source_smoke_sha256=m['source_smoke_sha256'],
        source_overlay_manifest_sha256=m['source_overlay_manifest_sha256'],parent_arm=a.parent_arm,policy=a.policy,
        parent_worker_sha256=parent['worker_sha256'],parent_cubin_sha256=parent['sha256'],selected_cubin_sha256=value['sha256'],
        function=function,function_sha256=sha(encode(selected_body)),shape_family=[1,40,'S',128],
        helpers={name:sha((P/name).read_bytes()) for name in ('prepare_lp_bypass_guard_patch.py','lp_bypass_score_cpu_v1/prepare_overlay.py','lp_bypass_score_cpu_v1/run_smoke.py','run_lp_sw32_runtime.py','run_own_h40_opportunistic.py')})
    return m,overlay,root,prior,parent,value,selected_body,prov

def gate(path,status,prov):
    r=json.loads(path.read_text());assert r['status']==status and r['provenance']==prov
    assert r['sequence']==8193 and r['finite'] and r['repeat_bitwise_equal']
    assert r['bitwise_equal_to_source_baseline']
    if status=='PASS_BYPASS_GUARD_EXACT_LOADED_IDENTITY':
        assert r['actual_full_function_bytes_match'] and r['selected_source_matches'] and r['output_matches_smoke']
        assert sha(Path(r['ncu_report']).read_bytes())==r['report_sha256']
    return dict(path=str(path),sha256=sha(path.read_bytes()))

def worker(a):
    m,overlay,source_root,prior,parent,value,body,prov=catalog(a)
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    assert not any(k.startswith(('LP_FA4','FLASH_ATTENTION','FA_','CUTE_','CUTLASS_')) for k in os.environ)
    assert not any(k=='lp_fa4' or k.startswith('lp_fa4.') for k in sys.modules)
    root=(source_root/a.parent_arm).resolve();sys.path.insert(0,str(root));sys.dont_write_bytecode=True
    spec=importlib.util.spec_from_file_location('lp_source_guard_original_bench',a.repo/'comparison_b300/bench_lpfa4.py')
    bench=importlib.util.module_from_spec(spec);spec.loader.exec_module(bench)
    options=argparse.Namespace(repo=a.repo,heads=40,seed=0,distribution='normal')
    metadata=bench.metadata(options);assert metadata==prior['metadata']
    r=dict(status='STARTING',phase=a.phase,sequence=a.sequence,parent_arm=a.parent_arm,policy=a.policy,provenance=prov,metadata=metadata,
        correct_FA_claim=False,broader_constant_P_diagnostic=True,strict_ADD_pack_retained=False,globaltimer=False,
        interpretation='Both arms change FA math. Bypass v1 is broader constant-P work removal: steady score loads, scalar adds and most conversion disappear. It is not a pure score-load ablation or correct FA.')
    save(a.out_dir/'run.json',r);cache=None;compiled=None;key=None
    try:
        import torch
        import cutlass.cute as cute
        import lp_fa4.cute.interface as interface
        import lp_fa4.cute.cache_utils as cache_utils
        assert not cache_utils.CUTE_DSL_CACHE_ENABLED
        torch.set_grad_enabled(False);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False;torch.cuda.set_device(0)
        original,meta,operands=bench.prepare(torch,options,a.sequence);fn=bench.callable_for('mxfp8_broadcast_b1',original,meta,operands)
        cache=interface._flash_attn_fwd.compile_cache;assert not cache.cache
        baseline=fn().clone();torch.cuda.synchronize();assert bool(torch.isfinite(baseline).all())
        assert tuple(baseline.shape)==(a.sequence,40,128) and len(cache.cache)==1
        key,compiled=next(iter(cache.cache.items()));obj=a.out_dir/'source_current_shape.o';compiled.export_to_c(object_file_path=str(obj),function_name='lp_forward')
        actual,details=extract(obj.read_bytes());expected=Path(parent['cubin']).read_bytes()
        (a.out_dir/'source_current_shape.cubin').write_bytes(actual)
        r.update(current_shape_original_cubin_sha256=sha(actual),expected_source_cubin_sha256=sha(expected),current_shape_ELF=details)
        save(a.out_dir/'run.json',r);assert actual==expected,'Fresh current-shape source cubin must fully match audited source parent'
        native_host=obj.read_bytes();selected=Path(value['cubin']).read_bytes();assert native_host.count(expected)==1
        at=native_host.index(expected);patched=native_host[:at]+selected+native_host[at+len(expected):]
        assert len(patched)==len(native_host)
        assert [i for i,(x,y) in enumerate(zip(native_host,patched)) if x!=y]==[at+i for i in value['changed_bytes']]
        patched_obj=a.out_dir/'selected_current_shape.o';patched_obj.write_bytes(patched)
        module=cute.runtime.load_module(str(patched_obj),enable_tvm_ffi=True);cache.cache[key]=getattr(module,'lp_forward')
        output=fn().clone();torch.cuda.synchronize();repeat=fn();torch.cuda.synchronize()
        r.update(finite=bool(torch.isfinite(output).all()),repeat_bitwise_equal=bool(torch.equal(output,repeat)),bitwise_equal_to_source_baseline=bool(torch.equal(output,baseline)),
            selected_current_shape_object_sha256=sha(patched),selected_cubin_sha256=sha(selected),changed_host_bytes=[at+i for i in value['changed_bytes']])
        assert r['finite'] and r['repeat_bitwise_equal']
        assert r['bitwise_equal_to_source_baseline']
        loaded={}
        for name,mod in sys.modules.items():
            if (name=='lp_fa4' or name.startswith('lp_fa4.')) and getattr(mod,'__file__',None):
                f=Path(mod.__file__).resolve();assert f.is_relative_to(root)
                rel=f.relative_to(root/'lp_fa4').as_posix();digest=sha(f.read_bytes());assert digest==overlay['arms'][a.parent_arm]['files'][rel]
                loaded[name]=dict(path=str(f),sha256=digest)
        r['loaded_sources_after_compile']=loaded
        if a.phase in ('smoke','identity'):
            r['source_baseline_digest']=tensor_hash(torch,baseline);assert r['source_baseline_digest']==prior['output']
            r['output_digest']=tensor_hash(torch,output)
            r['against_source_baseline']=bench.quality(torch,output,baseline)
        if a.phase=='smoke':r['status']='PASS_BYPASS_GUARD_POLICY_SMOKE'
        else:
            warmup=0 if a.phase=='identity' else 10
            for _ in range(warmup):output=fn()
            torch.cuda.synchronize();count=1 if a.phase=='identity' else 2
            r.update(status='CAPTURE_PENDING',warmup=warmup,captured_forward_calls=count,setup_forwards_outside_warmup=3)
            save(a.out_dir/'run.json',r);runtime=torch.cuda.cudart();runtime.cudaProfilerStart()
            try:
                for _ in range(count):output=fn()
                torch.cuda.synchronize()
            finally:runtime.cudaProfilerStop()
            r.update(status='CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT',post_capture_finite=bool(torch.isfinite(output).all()),post_capture_same_as_setup=bool(torch.equal(output,repeat)))
            assert r['post_capture_finite'] and r['post_capture_same_as_setup']
            if a.phase=='identity':r['output_digest']=tensor_hash(torch,output)
    except BaseException as error:r.update(status='STOPPED_RETAINED_EVIDENCE',error=repr(error));raise
    finally:
        if cache is not None and compiled is not None:cache.cache[key]=compiled
        save(a.out_dir/'run.json',r)

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--run',action='store_true');ap.add_argument('--worker',action='store_true');ap.add_argument('--check-only',action='store_true')
    ap.add_argument('--phase',choices=('smoke','identity','perf','counters'),required=True);ap.add_argument('--parent-arm',choices=PARENTS,required=True);ap.add_argument('--policy',choices=POLICIES,required=True)
    ap.add_argument('--sequence',type=int,choices=(8193,170100,510300),default=8193);ap.add_argument('--repo',type=Path,default=REPO)
    ap.add_argument('--artifacts',type=Path,default=P/'lp_bypass_guard_artifacts_v1');ap.add_argument('--smoke-gate',type=Path);ap.add_argument('--identity-gate',type=Path)
    ap.add_argument('--out-dir',type=Path,required=True);ap.add_argument('--nsys',default='/usr/local/bin/nsys');ap.add_argument('--ncu',default=NCU)
    ap.add_argument('--gap-timeout',type=float,default=60);ap.add_argument('--timeout',type=float,default=1500)
    a=ap.parse_args();assert (a.phase in ('smoke','identity'))==(a.sequence==8193);assert not(a.run and a.check_only)
    assert 0<a.gap_timeout<=120 and 0<a.timeout<=1800
    if a.smoke_gate is None:a.smoke_gate=P/f'lp_bypass_guard_smoke_{a.parent_arm}_{a.policy}_v1/smoke.json'
    if a.identity_gate is None:a.identity_gate=P/f'lp_bypass_guard_identity_{a.parent_arm}_{a.policy}_v1/identity.json'
    if not a.run and not a.worker and not a.check_only:
        print(json.dumps(dict(status='PLAN_ONLY_NO_GPU',phase=a.phase,parent_arm=a.parent_arm,policy=a.policy,shape=[1,40,a.sequence,128],warmup=10 if a.phase in ('perf','counters') else 0,
            old_gates_reused=False,clock_changes=False,globaltimer=False,exact_current_shape_cubin_and_two_guard_bytes=True),indent=2));return
    m,overlay,root,prior,parent,value,body,prov=catalog(a)
    smoke=gate(a.smoke_gate,'PASS_BYPASS_GUARD_POLICY_SMOKE',prov) if a.phase!='smoke' else None
    identity=gate(a.identity_gate,'PASS_BYPASS_GUARD_EXACT_LOADED_IDENTITY',prov) if a.phase in ('perf','counters') else None
    if a.check_only:print(json.dumps(dict(status='CPU_EXACT_BYPASS_GUARD_ARTIFACTS_PASS',provenance=prov,smoke=smoke,identity=identity,GPU_launches=0),indent=2));return
    assert sys.platform.startswith('linux')
    if a.worker:worker(a);return
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True);a.out_dir=a.out_dir.resolve()
    sys.path.insert(0,str(P.parent/'ldred_model_20261127'));from run_own_h40_opportunistic import monitored
    from run_combo_counters import METRICS,OPS,INST,READ,WRITE,integer
    cmd=[str(a.repo/'.venv-cu13/bin/python'),'-u',str(Path(__file__).resolve()),'--worker','--phase',a.phase,'--parent-arm',a.parent_arm,'--policy',a.policy,'--sequence',str(a.sequence),
        '--repo',str(a.repo),'--artifacts',str(a.artifacts.resolve()),'--smoke-gate',str(a.smoke_gate.resolve()),'--identity-gate',str(a.identity_gate.resolve()),'--out-dir',str(a.out_dir/'worker')]
    prefix=a.out_dir/'profile/capture';metrics=METRICS if a.phase=='counters' else ['gpu__time_duration.sum','sm__cycles_elapsed.avg']
    if a.phase=='perf':cmd=[a.nsys,'profile','--trace=cuda','--sample=none','--cpuctxsw=none','--capture-range=cudaProfilerApi','--capture-range-end=stop','--force-overwrite=false','-o',str(prefix)]+cmd
    elif a.phase in ('identity','counters'):cmd=[a.ncu,'--config-file','off','--clock-control','none','--cache-control','none','--profile-from-start','off','--replay-mode','kernel','--kernel-name-base','demangled','--kernel-name','regex:.*FlashAttentionForwardSm100.*','--launch-count','1','--metrics',','.join(metrics),'--export',str(prefix)]+cmd
    record=dict(status='STARTING',phase=a.phase,provenance=prov,command=cmd,smoke_gate=smoke,identity_gate=identity,whole_exclusive_window=False,clock_control='none',pipeline_boost_state='omitted')
    save(a.out_dir/'status.json',record)
    try:
        env=dict(os.environ)
        for key in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(key,None)
        log,obs=monitored(cmd,a.out_dir/'profile',env,a.gap_timeout,a.timeout)
        result=json.loads((a.out_dir/'worker/run.json').read_text());assert result['provenance']==prov and result['finite'] and result['repeat_bitwise_equal']
        result.update(observation=obs,log_sha256=sha(log.read_bytes()),worker_json_sha256=sha((a.out_dir/'worker/run.json').read_bytes()),smoke_gate=smoke,identity_gate=identity,clean_best=False)
        eligible=set(obs['labels'])=={'NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS','CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES'} and not obs.get('boundary_query_foreign',[])
        result['eligible_for_observed_gap_comparison']=eligible
        if a.phase=='smoke':
            assert result['status']=='PASS_BYPASS_GUARD_POLICY_SMOKE';save(a.out_dir/'smoke.json',result)
        elif a.phase=='perf':
            assert result['status']=='CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT' and result['captured_forward_calls']==2
            db=prefix.with_suffix('.sqlite')
            with (a.out_dir/'nsys_export.log').open('w') as f:subprocess.run([a.nsys,'export','--type=sqlite','--output',str(db),str(prefix.with_suffix('.nsys-rep'))],stdout=f,stderr=subprocess.STDOUT,check=True)
            with sqlite3.connect(f'file:{db.as_posix()}?mode=ro',uri=True) as con:
                names=dict(con.execute('SELECT id,value FROM StringIds'));rows=con.execute('SELECT start,end,demangledName,gridX,gridY,gridZ,blockX,blockY,blockZ,registersPerThread,staticSharedMemory,dynamicSharedMemory FROM CUPTI_ACTIVITY_KIND_KERNEL ORDER BY start').fetchall()
            assert len(rows)==2 and all('FlashAttentionForwardSm100' in names[r[2]] and r[1]>r[0] for r in rows)
            assert len({tuple(r[2:]) for r in rows})==1
            assert all(list(r[3:9])==[148,1,1,512,1,1] and list(r[10:12])==[0,190464] for r in rows)
            times=[(r[1]-r[0])/1e6 for r in rows]
            result.update(status='RECORDED_BYPASS_GUARD_SHORT_PERFORMANCE',samples_ms=times,observed_best_ms=min(times),best_ms=min(times) if eligible else None,median_ms=statistics.median(times),sqlite=str(db),sqlite_sha256=sha(db.read_bytes()),raw_kernel_records=[list(r) for r in rows],timing='Only two NSYS main-kernel GPU durations; setup and ten warmups excluded; diagnostic arms are not correct-FA throughput.')
            save(a.out_dir/'result.json',result)
        else:
            assert result['status']=='CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT'
            values,units=ncu_audit(a,prefix,body,result)
            assert all(x in values and math.isfinite(float(values[x].replace(',',''))) for x in metrics)
            passes=integer(values['profiler__replayer_passes']);assert 1<=passes<=5
            result.update(metrics={x:values[x] for x in metrics},units={x:units[x] for x in metrics},replay_passes=passes,diagnostic_timing_only=True)
            if a.phase=='identity':
                sm=json.loads(a.smoke_gate.read_text());assert result['output_digest']==sm['output_digest']
                result.update(status='PASS_BYPASS_GUARD_EXACT_LOADED_IDENTITY',output_matches_smoke=True);save(a.out_dir/'identity.json',result)
            else:
                c=40*((a.sequence+255)//256);n=(a.sequence+127)//128;w=c*n
                assert integer(values[OPS])==4*w*256*128*128 and integer(values[INST])==16*w
                seconds=float(values['gpu__time_duration.sum'].replace(',',''))*{'ns':1e-9,'nsecond':1e-9,'us':1e-6,'usecond':1e-6,'second':1.}[units['gpu__time_duration.sum']]
                result.update(status='RECORDED_BYPASS_GUARD_EXACT_COUNTERS',expected_actual_FP8_ops=4*w*256*128*128,expected_tensor_instructions=16*w,logical_double_Q_tiles=c,KV_steps=n,
                    raw_tmem_reads=integer(values[READ]),raw_tmem_writes=integer(values[WRITE]),average_SM_cycles_over_duration_MHz=float(values['sm__cycles_elapsed.avg'].replace(',',''))/seconds/1e6,
                    tmem_interpretation='Raw LDT/STT counts. Bypass intentionally removes steady score reads plus scalar add and most pack work; P stores and QK/PV dynamic MMA work must be checked independently. No pure-load-cost claim.')
                save(a.out_dir/'result.json',result)
        record['status']=result['status'];print(json.dumps(dict(status=result['status'],parent_arm=a.parent_arm,policy=a.policy,sequence=a.sequence)),flush=True)
    except BaseException as error:record.update(status='STOPPED_RETAINED_EVIDENCE',error=repr(error));raise
    finally:save(a.out_dir/'status.json',record)

if __name__=='__main__':main()
