"""Independent H40 LP O-correction policies: default CPU plan, root schedules --run.

Every process compiles its own shape/launcher, exports AOT, and requires the
complete original cubin before replacing only its two audited guard bytes.
The original accuracy gate covers baseline only. New smoke/identity gates bind
the precise patched cubin and this driver; skip is a math-breaking diagnostic.
"""
import argparse
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import statistics
import subprocess
import sys

from prepare_lp_correction_patch import canonical,parse_ncu,parse_sections,encode
from prepare_recompiled_corr_policy import sha,write_json

P=Path(__file__).resolve().parent
REPO=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')
NCU='/opt/nvidia/nsight-compute/2025.3.1/ncu'
POLICIES=('native','skip','execute')


def artifacts(path):
    complete=json.loads((path/'export.complete.json').read_text())
    assert complete['status']=='EXACT_LOADED_BASELINE_EXPORTED_AND_TWO_GUARDS_PATCHED'
    assert complete['unmodified_AOT_roundtrip_bitwise_equal']
    mp=path/'policies/patch_manifest.json';m=json.loads(mp.read_text())
    assert sha(mp.read_bytes())==complete['patch_manifest_sha256']
    assert m['status']=='EXACT_TWO_GUARD_PATCH_CPU_PASS_RUNTIME_PENDING'
    assert len(m['variants'])==3
    variants={v['policy']:v for v in m['variants']};assert set(variants)==set(POLICIES)
    native=Path(variants['native']['cubin']).read_bytes()
    assert sha(native)==m['baseline_cubin_sha256']==complete['baseline_cubin_sha256']
    for name,v in variants.items():
        raw=Path(v['cubin']).read_bytes();assert sha(raw)==v['sha256']
        assert len(raw)==len(native) and v['guard_count']==2 and v['resources_identical'] and v['all_non_guard_bytes_identical']
        changes=[i for i,(x,y) in enumerate(zip(native,raw)) if x!=y]
        assert changes==v['changed_bytes'] and len(changes)==(0 if name=='native' else 2)
    provenance=dict(driver_sha256=sha(Path(__file__).read_bytes()),patch_manifest_sha256=sha(mp.read_bytes()),
        export_complete_sha256=sha((path/'export.complete.json').read_bytes()),baseline_cubin_sha256=sha(native),
        policies={n:v['sha256'] for n,v in variants.items()},shape_family=dict(b=1,h=40,d=128),
        original_loaded_function_sha256=m['loaded_function_sha256'])
    return m,variants,provenance


def gate(path,kind,policy,provenance):
    data=json.loads(path.read_text())
    assert data['status']==kind and data['policy']==policy and data['provenance']==provenance
    assert data['sequence']==8193 and data['finite']
    if policy in ('native','execute'):assert data['bitwise_equal_to_baseline']
    if kind=='PASS_EXACT_PATCHED_LOADED_IDENTITY':
        assert sha(Path(data['ncu_report']).read_bytes())==data['report_sha256']
        assert data['selected_source_matches_expected'] and data['exact_full_function_occurrences']==1
    return dict(path=str(path),sha256=sha(path.read_bytes()))


def digest(torch,tensor):
    raw=tensor.detach().contiguous().view(torch.uint8).reshape(-1)
    h=hashlib.sha256()
    for first in range(0,raw.numel(),16*1024*1024):h.update(raw[first:first+16*1024*1024].cpu().numpy().tobytes())
    return dict(bytes=raw.numel(),sha256=h.hexdigest())


def load_bench(repo):
    spec=importlib.util.spec_from_file_location('lp_guard_original_bench',repo/'comparison_b300/bench_lpfa4.py')
    bench=importlib.util.module_from_spec(spec);spec.loader.exec_module(bench);return bench


def worker(a):
    out=a.out_dir.resolve();assert not out.exists();out.mkdir(parents=True)
    m,variants,provenance=artifacts(a.artifacts)
    assert not any(k.startswith(('CUTE_','CUTLASS_','LP_FA4','FLASH_ATTENTION','FA_')) for k in os.environ)
    bench=load_bench(a.repo)
    options=argparse.Namespace(repo=a.repo,heads=40,seed=0,distribution='normal',
        arm='mxfp8_broadcast_b1',accuracy_gate=a.baseline_accuracy_gate)
    original_record=bench.metadata(options)
    import torch
    import cutlass.cute as cute
    import lp_fa4.cute.interface as interface
    original_record['installed_sources']=bench.installed_sources()
    original_record['source_sha256']={k:v['sha256'] for k,v in original_record['installed_sources'].items()}
    original_gate=bench.validate_gate(options,original_record)
    record=dict(status='STARTING',phase=a.phase,policy=a.policy,sequence=a.sequence,provenance=provenance,
        baseline_metadata=original_record,baseline_accuracy_gate=original_gate,
        interpretation='skip deliberately changes FA math; native/execute must be bitwise baseline. Original accuracy gate is baseline evidence only.')
    torch.set_grad_enabled(False);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False
    torch.cuda.set_device(0);cache=None;key=None;compiled=None;module=None
    try:
        original,meta,operands=bench.prepare(torch,options,a.sequence)
        fn=bench.callable_for('mxfp8_broadcast_b1',original,meta,operands)
        cache=interface._flash_attn_fwd.compile_cache;assert not cache.cache
        baseline=fn().clone();torch.cuda.synchronize();assert bool(torch.isfinite(baseline).all())
        assert len(cache.cache)==1;key,compiled=next(iter(cache.cache.items()))
        obj=out/'original_current_shape.o';compiled.export_to_c(object_file_path=str(obj),function_name='lp_forward')
        original_cubin=Path(variants['native']['cubin']).read_bytes();payload=Path(variants[a.policy]['cubin']).read_bytes()
        host=obj.read_bytes();assert host.count(original_cubin)==1,'Current-shape AOT must embed complete exact baseline cubin once'
        position=host.index(original_cubin);patched=host[:position]+payload+host[position+len(original_cubin):]
        assert len(host)==len(patched)
        changed=[i for i,(x,y) in enumerate(zip(host,patched)) if x!=y]
        assert changed==[position+i for i in variants[a.policy]['changed_bytes']]
        selected=out/'selected_current_shape.o';selected.write_bytes(patched)
        record.update(current_shape_original_object_sha256=sha(host),selected_object_sha256=sha(patched),
            exact_original_cubin_occurrences_in_current_shape_object=1,host_changed_bytes=changed,
            selected_cubin_sha256=sha(payload),cache_key_repr=repr(key),host_launcher_metadata_unchanged=True)
        write_json(out/'run.json',record)
        module=cute.runtime.load_module(str(selected),enable_tvm_ffi=True)
        cache.cache[key]=getattr(module,'lp_forward')
        output=fn();torch.cuda.synchronize();assert bool(torch.isfinite(output).all())
        equal=bool(torch.equal(output,baseline))
        if a.policy!='skip':assert equal,'Forced execute/native changed baseline output'
        record.update(finite=True,bitwise_equal_to_baseline=equal,output_shape=list(output.shape),output_dtype=str(output.dtype))
        if a.phase=='smoke':
            assert a.sequence==8193
            record['quality_against_baseline']=bench.quality(torch,output,baseline)
            record['output_digest']=digest(torch,output)
            repeated=fn();torch.cuda.synchronize();assert bool(torch.equal(output,repeated))
            record.update(status='PASS_PATCHED_POLICY_SMOKE',repeat_bitwise_equal=True,
                baseline_output_digest=digest(torch,baseline),numerically_correct_FA_claim=a.policy!='skip')
        else:
            for _ in range(10 if a.phase=='perf' else 0):output=fn()
            torch.cuda.synchronize()
            count=2 if a.phase=='perf' else 1
            record.update(status='CAPTURE_PENDING',warmup=10 if a.phase=='perf' else 0,captured_forward_calls=count,
                setup_forwards_outside_warmup=2,effective_flops=4*40*a.sequence*a.sequence*128,
                metric='NSYS individual main-kernel GPU duration only; NCU identity has diagnostic time only')
            write_json(out/'run.json',record)
            cudart=torch.cuda.cudart();cudart.cudaProfilerStart()
            try:
                for _ in range(count):output=fn()
                torch.cuda.synchronize()
            finally:cudart.cudaProfilerStop()
            assert bool(torch.isfinite(output).all())
            if a.policy!='skip':assert bool(torch.equal(output,baseline))
            record.update(status='CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT',post_capture_finite=True,
                post_capture_bitwise_equal_to_baseline=bool(torch.equal(output,baseline)))
            if a.phase=='identity':record['output_digest']=digest(torch,output)
        write_json(out/'run.json',record)
        print(json.dumps({k:record[k] for k in ('status','policy','sequence','finite','bitwise_equal_to_baseline')}),flush=True)
    except BaseException as error:
        record.update(status='STOPPED_RETAINED_ARTIFACTS',error=repr(error));raise
    finally:
        if cache is not None and key is not None and compiled is not None:cache.cache[key]=compiled
        write_json(out/'run.json',record)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',action='store_true');p.add_argument('--check-only',action='store_true')
    p.add_argument('--worker',action='store_true',help=argparse.SUPPRESS)
    p.add_argument('--phase',choices=('smoke','identity','perf'),required=True)
    p.add_argument('--policy',choices=POLICIES,required=True)
    p.add_argument('--sequence',type=int,choices=(8193,170100,510300),default=8193)
    p.add_argument('--repo',type=Path,default=REPO)
    p.add_argument('--artifacts',type=Path,default=P/'lp_guard_artifacts_q8193_v1')
    p.add_argument('--baseline-accuracy-gate',type=Path,default=P/'lp_accuracy_opportunistic_v1/accuracy.json')
    p.add_argument('--smoke-gate',type=Path);p.add_argument('--identity-gate',type=Path)
    p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--timeout',type=float,default=1200)
    p.add_argument('--gap-timeout',type=float,default=60)
    p.add_argument('--nsys',default='/usr/local/bin/nsys');p.add_argument('--ncu',default=NCU)
    p.add_argument('--cuobjdump',default='/usr/local/cuda/bin/cuobjdump')
    a=p.parse_args()
    assert (a.phase=='perf')==(a.sequence in (170100,510300)),'smoke/identity use 8193; performance uses requested H40 large shapes'
    assert 0<a.timeout<=1800 and 0<a.gap_timeout<=120
    assert not (a.run and a.check_only)
    if a.check_only:
        m,variants,provenance=artifacts(a.artifacts)
        print(json.dumps(dict(status='PASS_CPU_ARTIFACTS',GPU_launches=0,provenance=provenance),indent=2));return
    if not a.run:
        print(json.dumps(dict(status='PLAN_ONLY_NO_GPU',phase=a.phase,policy=a.policy,shape=[1,40,a.sequence,128],
            warmup=10 if a.phase=='perf' else 0,samples=2 if a.phase=='perf' else 1,
            current_shape_full_cubin_match_required=True,clock_changes=False,globaltimer=False,
            skip_is_math_breaking=True,observed_gap_only=True),indent=2));return
    assert sys.platform.startswith('linux')
    m,variants,provenance=artifacts(a.artifacts)
    smoke_path=a.smoke_gate or P/f'lp_guard_smoke_{a.policy}_v1/smoke.json'
    identity_path=a.identity_gate or P/f'lp_guard_identity_{a.policy}_v1/identity.json'
    smoke=gate(smoke_path,'PASS_PATCHED_POLICY_SMOKE',a.policy,provenance) if a.phase!='smoke' else None
    identity=gate(identity_path,'PASS_EXACT_PATCHED_LOADED_IDENTITY',a.policy,provenance) if a.phase=='perf' else None
    if a.worker:worker(a);return
    out=a.out_dir.resolve();assert not out.exists();out.mkdir(parents=True)
    sys.path.insert(0,str(P.parent/'ldred_model_20261127'))
    from run_own_h40_opportunistic import monitored
    env=dict(os.environ)
    for key in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(key,None)
    command=[str(a.repo/'.venv-cu13/bin/python'),'-u',str(Path(__file__).resolve()),'--run','--worker',
        '--phase',a.phase,'--policy',a.policy,'--sequence',str(a.sequence),'--repo',str(a.repo),
        '--artifacts',str(a.artifacts.resolve()),'--baseline-accuracy-gate',str(a.baseline_accuracy_gate.resolve()),
        '--out-dir',str(out/'worker')]
    if smoke:command+=['--smoke-gate',str(smoke_path.resolve())]
    if identity:command+=['--identity-gate',str(identity_path.resolve())]
    prefix=out/'profile/capture'
    if a.phase=='perf':command=[a.nsys,'profile','--trace=cuda','--sample=none','--cpuctxsw=none',
        '--capture-range=cudaProfilerApi','--capture-range-end=stop','--force-overwrite=false','-o',str(prefix)]+command
    if a.phase=='identity':command=[a.ncu,'--config-file','off','--clock-control','none','--cache-control','none',
        '--profile-from-start','off','--replay-mode','kernel','--kernel-name-base','demangled',
        '--kernel-name','regex:.*FlashAttentionForwardSm100.*','--launch-count','1','--metrics',
        'gpu__time_duration.sum,sm__cycles_elapsed.avg','--export',str(prefix)]+command
    status=dict(status='STARTING',phase=a.phase,policy=a.policy,sequence=a.sequence,provenance=provenance,
        smoke_gate=smoke,identity_gate=identity,clock_control='none',pipeline_boost_state='omitted')
    write_json(out/'status.json',status)
    try:
        log,observation=monitored(command,out/'profile',env,a.gap_timeout,a.timeout)
        result=json.loads((out/'worker/run.json').read_text())
        assert result['provenance']==provenance and result['finite']
        result.update(observation=observation,run_json=str(out/'worker/run.json'),run_json_sha256=sha((out/'worker/run.json').read_bytes()),
            log_sha256=sha(log.read_bytes()),clean_best=False,smoke_gate=smoke,identity_gate=identity)
        if a.phase=='smoke':
            assert result['status']=='PASS_PATCHED_POLICY_SMOKE';write_json(out/'smoke.json',result)
        elif a.phase=='identity':
            assert result['status']=='CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT'
            report=prefix.with_suffix('.ncu-rep');raw=report.read_bytes()
            decoded=parse_sections(subprocess.check_output([a.cuobjdump,'--dump-sass',variants[a.policy]['cubin']],text=True))
            body=decoded[m['loaded_function']];words=encode(body);assert raw.count(words)==1
            source=subprocess.check_output([a.ncu,'--config-file','off','--import',str(report),
                '--page','source','--print-source','sass'],text=True)
            (out/'selected_kernel_sass.txt').write_text(source)
            actual,_=parse_ncu(source)
            assert [canonical(x['asm']) for x in actual]==[canonical(x['asm']) for x in body], 'Selected profiled kernel is not the expected policy'
            sm=json.loads(smoke_path.read_text());assert result['output_digest']==sm['output_digest']
            result.update(status='PASS_EXACT_PATCHED_LOADED_IDENTITY',ncu_report=str(report),report_sha256=sha(raw),
                exact_full_function_occurrences=1,function_sha256=sha(words),selected_source_matches_expected=True,
                profiler_output_matches_smoke=True,diagnostic_timing_only=True)
            write_json(out/'identity.json',result)
        else:
            assert result['status']=='CAPTURE_COMPLETE_NEEDS_PROFILER_AUDIT' and result['captured_forward_calls']==2
            db=prefix.with_suffix('.sqlite')
            with (out/'nsys_export.log').open('w') as stream:
                subprocess.run([a.nsys,'export','--type=sqlite','--output',str(db),str(prefix.with_suffix('.nsys-rep'))],stdout=stream,stderr=subprocess.STDOUT,check=True)
            import sqlite3
            with sqlite3.connect(f'file:{db.as_posix()}?mode=ro',uri=True) as con:
                names=dict(con.execute('select id,value from StringIds'))
                rows=list(con.execute('select start,end,demangledName from CUPTI_ACTIVITY_KIND_KERNEL order by start'))
            assert len(rows)==2 and len({r[2] for r in rows})==1
            assert all('FlashAttentionForwardSm100' in names[r[2]] and r[1]>r[0] for r in rows)
            times=[(r[1]-r[0])/1e6 for r in rows]
            assert all(math.isfinite(t) and t>0 for t in times)
            labels=set(observation['labels'])
            acceptable={'NO_FOREIGN_GPU_PROCESS_OBSERVED_IN_PROFILED_PROCESS','CONFIGURED_CLOCK_POWER_STABLE_IN_SAMPLES'}
            eligible=labels==acceptable and not observation.get('boundary_query_foreign',[])
            result.update(status='RECORDED_SHORT_POLICY_PERFORMANCE',samples_ms=times,best_ms=min(times),median_ms=statistics.median(times),
                best_tflops=4*40*a.sequence*a.sequence*128/(min(times)*1e9),kernel=names[rows[0][2]],
                eligible_for_observed_gap_comparison=eligible,sqlite_sha256=sha(db.read_bytes()),
                raw_kernel_records=[dict(start_ns=x,end_ns=y,name=names[n]) for x,y,n in rows])
            write_json(out/'result.json',result)
        status.update(status=result['status']);print(json.dumps({k:result[k] for k in ('status','policy','sequence')},indent=2),flush=True)
    except BaseException as error:status.update(status='STOPPED_RETAINED_ARTIFACTS',error=repr(error));raise
    finally:write_json(out/'status.json',status)


if __name__=='__main__':main()
