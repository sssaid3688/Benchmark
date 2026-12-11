"""Complete native-FA QK0 completion-wait placement experiment; no GPU work without --run/--worker."""
import argparse
from collections import Counter
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys

HERE=Path(__file__).resolve().parent
P=HERE.parent
sys.path.insert(0,str(P))
from prepare import validate,sha,save,ARMS
from extract_lp_ncu_cubin import extract
from prepare_recompiled_corr_policy import parse_sections,encode,opcode
from run_lp_sw32_smoke import tensor_hash
from run_lp_sw32_runtime import ncu_audit,REPO,NCU
from run_combo_counters import METRICS,OPS,INST,READ,WRITE,integer

SHAPES=(127,129,257,8065,8193)
OLD_MANIFEST=P/'lp_sw32_smoke_full_v1/smoke.json'
OLD_SHA='f6cecb1ee39b90fbbe4cb1edd24c59188e79a67508148c93c1cfaa419097229e'

def provenance(a):
    manifest=validate(a.overlay)
    assert sha(OLD_MANIFEST.read_bytes())==OLD_SHA
    gate=json.loads(OLD_MANIFEST.read_text())
    assert gate['status']=='PASS_SW32_CORRECTNESS_SAME_QUANTIZED_INPUTS' and gate['required_full_suite_complete']
    assert gate['driver_sha256']==sha((P/'run_lp_sw32_smoke.py').read_bytes())
    row=next(r for r in gate['runs'] if r['arm']=='hw32' and r['sequence']==8193)
    wp=Path(row['worker_json']);assert sha(wp.read_bytes())==row['worker_sha256']
    prior=json.loads(wp.read_text());assert prior['finite'] and prior['repeat_bitwise_equal'] and prior['AOT_roundtrip_bitwise_equal'] and prior['against_original_bf16_FP32_golden']['pass']
    raw=(wp.parent/'compiled.cubin').read_bytes()
    assert sha(raw)==prior['cubin_sha256']=='1fa1d5c2e94186237a40fe87f438dc0cc5d409871be87ed132bc046ec3ef4145'
    parent=dict(cubin=str(wp.parent/'compiled.cubin'),sha256=sha(raw),worker_json=str(wp))
    selected=dict(parent,changed_bytes=[])
    prov=dict(driver_sha256=sha(Path(__file__).read_bytes()),overlay_manifest_sha256=sha((a.overlay/'manifest.json').read_bytes()),
              prepare_sha256=sha((HERE/'prepare.py').read_bytes()),old_manifest_sha256=OLD_SHA,
              resident_monitor_sha256=sha((HERE/'resident_gap.py').read_bytes()),helpers={n:sha((P/n).read_bytes()) for n in ('run_lp_sw32_runtime.py','idle_resident_monitor.py','extract_lp_ncu_cubin.py')})
    return manifest,parent,selected,prov

def smoke_gate(a,prov):
    g=json.loads(a.smoke_gate.read_text())
    assert g['status']=='PASS_NATIVE_WAIT_ALL_SHAPES_AND_STATIC_GATE' and g['provenance']==prov
    for row in g['workers']:
        f=Path(row['path']);assert sha(f.read_bytes())==row['sha256']
        x=json.loads(f.read_text());assert x['finite'] and x['repeat_bitwise_equal'] and x['control_bitwise_equal'] and x['against_original_bf16_FP32_golden']['pass']
    return g

def worker(a):
    manifest,parent,selected,prov=provenance(a)
    gate=smoke_gate(a,prov) if a.phase!='smoke' else None
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    assert not any(k.startswith(('LP_FA4','FLASH_ATTENTION','FA_','CUTE_','CUTLASS_')) for k in os.environ)
    assert not any(k=='lp_fa4' or k.startswith('lp_fa4.') for k in sys.modules)
    root=(a.overlay/a.arm).resolve();sys.path.insert(0,str(root));sys.dont_write_bytecode=True
    spec=importlib.util.spec_from_file_location('lp_stats_original_bench',a.repo/'comparison_b300/bench_lpfa4.py')
    bench=importlib.util.module_from_spec(spec);spec.loader.exec_module(bench)
    opts=argparse.Namespace(repo=a.repo,heads=40,seed=a.seed,distribution='normal')
    rec=dict(status='STARTING',shape=[1,40,a.sequence,128],arm=a.arm,phase=a.phase,provenance=prov,
             metadata=bench.metadata(opts),seed=a.seed,correct_FA_math_preserved=True,clock_changes=False,globaltimer=False)
    prior=json.loads(Path(parent['worker_json']).read_text());expected_metadata=json.loads(json.dumps(prior['metadata']));expected_metadata['input']['seed']=a.seed;assert rec['metadata']==expected_metadata
    save(a.out_dir/'run.json',rec)
    cache=None;key=None;compiled=None
    try:
        import torch
        import cutlass.cute as cute
        import lp_fa4.cute.interface as interface
        import lp_fa4.cute.cache_utils as cache_utils
        assert not cache_utils.CUTE_DSL_CACHE_ENABLED
        torch.set_grad_enabled(False);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False;torch.cuda.set_device(0)
        original,meta,operands=bench.prepare(torch,opts,a.sequence)
        fn=bench.callable_for('mxfp8_broadcast_b1',original,meta,operands)
        cache=interface._flash_attn_fwd.compile_cache;assert not cache.cache
        initial=fn().clone();torch.cuda.synchronize();assert len(cache.cache)==1
        key,compiled=next(iter(cache.cache.items()));obj=a.out_dir/'compiled.o'
        compiled.export_to_c(object_file_path=str(obj),function_name='lp_forward')
        host=obj.read_bytes();raw,details=extract(host)
        (a.out_dir/'compiled.cubin').write_bytes(raw)
        if a.arm=='control' and (a.phase!='smoke' or a.sequence==8193):
            assert raw==Path(parent['cubin']).read_bytes()
            patched=Path(selected['cubin']).read_bytes();assert host.count(raw)==1
            at=host.index(raw);selected_host=host[:at]+patched+host[at+len(raw):]
            assert [i-at for i,(x,y) in enumerate(zip(host,selected_host)) if x!=y]==selected['changed_bytes']
        else:patched=raw;selected_host=host
        # Small smoke shapes may select q_stage=1 or another scheduler
        # specialization. They are paired against their own source control;
        # performance/identity still require the exact audited q8193 binary.
        if gate:assert sha(raw)==gate['compiled_cubin_sha256'][a.arm]['8193'], 'Fresh shape complete cubin mismatch'
        (a.out_dir/'selected.cubin').write_bytes(patched);selected_obj=a.out_dir/'selected.o';selected_obj.write_bytes(selected_host)
        sass=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(a.out_dir/'selected.cubin')],text=True)
        resources=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-resource-usage',str(a.out_dir/'selected.cubin')],text=True)
        (a.out_dir/'selected.sass').write_text(sass);(a.out_dir/'resources.txt').write_text(resources)
        funcs=parse_sections(sass);assert len(funcs)==1;name,body=next(iter(funcs.items()));counts=dict(Counter(opcode(x) for x in body))
        assert counts.get('UTCQMMA',0)>0 and not counts.get('LDL') and not counts.get('STL')
        if a.sequence>=8193:assert counts.get('UTCQMMA')==48
        assert 'STACK:0' in resources
        module=cute.runtime.load_module(str(selected_obj),enable_tvm_ffi=True);selected_fn=getattr(module,'lp_forward');cache.cache[key]=selected_fn
        output=fn().clone();torch.cuda.synchronize();repeat=fn().clone();torch.cuda.synchronize()
        if a.phase=='smoke':
            for _ in range(19):
                repeat=fn().clone();torch.cuda.synchronize();assert bool(torch.equal(output,repeat)), 'Repeated output changed'
            rec['repeat_stress_calls']=20
        if a.arm=='control':reference=initial
        else:
            control_record=json.loads(a.control_object.with_name('run.json').read_text())
            assert control_record['shape']==rec['shape'] and control_record['arm']=='control'
            assert control_record['provenance']==prov and control_record['control_bitwise_equal']
            if a.phase!='smoke' or a.sequence==8193:assert control_record['selected_cubin_sha256']==selected['sha256']
            assert sha(a.control_object.read_bytes())==control_record['selected_object_sha256']
            control_module=cute.runtime.load_module(str(a.control_object),enable_tvm_ffi=True)
            cache.cache[key]=getattr(control_module,'lp_forward');reference=fn().clone();torch.cuda.synchronize();cache.cache[key]=selected_fn
        rec.update(finite=bool(torch.isfinite(output).all()),repeat_bitwise_equal=bool(torch.equal(output,repeat)),control_bitwise_equal=bool(torch.equal(output,reference)),
                   compiled_cubin_sha256=sha(raw),selected_cubin_sha256=sha(patched),selected_object_sha256=sha(selected_host),
                   function=name,function_sha256=sha(encode(body)),opcode_counts=counts,resources=resources,extraction=details)
        save(a.out_dir/'run.json',rec)
        assert rec['finite'] and rec['repeat_bitwise_equal'] and rec['control_bitwise_equal']
        loaded={}
        for n,mod in sys.modules.items():
            if (n=='lp_fa4' or n.startswith('lp_fa4.')) and getattr(mod,'__file__',None):
                f=Path(mod.__file__).resolve();assert f.is_relative_to(root)
                rel=f.relative_to(root/'lp_fa4').as_posix();digest=sha(f.read_bytes());assert digest==manifest['arms'][a.arm]['files'][rel]
                loaded[n]=dict(path=str(f),sha256=digest)
        rec['loaded_sources']=loaded
        if a.phase=='smoke':
            golden=bench.reference(torch,*original,chunk=128)
            rec['against_original_bf16_FP32_golden']=bench.quality(torch,output,golden)
            assert rec['against_original_bf16_FP32_golden']['pass']
            del golden
            rec['inputs']={n:tensor_hash(torch,t) for n,t in zip(('Q_bf16','K_bf16','V_bf16'),original)}
            for n,operand,orientation in zip(('Q','K','V'),operands,('hdim','hdim','seq')):
                for attr in (orientation,orientation+'_scale'):rec['inputs'][n+'_'+attr]=tensor_hash(torch,getattr(operand,attr))
            rec['output_digest']=tensor_hash(torch,output);rec['status']='PASS_NATIVE_WAIT_SHAPE_OUTPUT'
            if a.arm=='control' and a.sequence==8193 and a.seed==0:assert rec['output_digest']==prior['output']
        else:
            warm=0 if a.phase=='identity' else 10
            for _ in range(warm):output=fn()
            torch.cuda.synchronize();count=1 if a.phase=='identity' else 2
            rec.update(status='CAPTURE_PENDING',warmup=warm,captured_calls=count);save(a.out_dir/'run.json',rec)
            rt=torch.cuda.cudart();rt.cudaProfilerStart()
            try:
                for _ in range(count):output=fn()
                torch.cuda.synchronize()
            finally:rt.cudaProfilerStop()
            rec.update(status='CAPTURE_COMPLETE',post_capture_same=bool(torch.equal(output,repeat)))
            assert rec['post_capture_same']
    except BaseException as e:rec.update(status='STOPPED_RETAINED',error=repr(e));raise
    finally:
        if cache is not None and compiled is not None:cache.cache[key]=compiled
        save(a.out_dir/'run.json',rec)

def execute_one(a,arm,q,out,control_obj=None):
    b=argparse.Namespace(**vars(a));b.arm=arm;b.sequence=q;b.out_dir=out
    assert not out.exists();out.mkdir(parents=True)
    cmd=[str(a.repo/'.venv-cu13/bin/python'),'-u',str(Path(__file__).resolve()),'--worker','--phase',a.phase,'--arm',arm,'--sequence',str(q),'--seed',str(a.seed),
         '--overlay',str(a.overlay),'--smoke-gate',str(a.smoke_gate),'--out-dir',str(out/'worker')]
    if control_obj:cmd+=['--control-object',str(control_obj)]
    prefix=out/'profile/capture'
    metrics=METRICS if a.phase=='counters' else ['gpu__time_duration.sum','sm__cycles_elapsed.avg']
    if a.phase=='perf':cmd=[a.nsys,'profile','--trace=cuda','--sample=none','--cpuctxsw=none','--capture-range=cudaProfilerApi','--capture-range-end=stop','--force-overwrite=false','-o',str(prefix)]+cmd
    if a.phase in ('identity','counters'):cmd=[a.ncu,'--config-file','off','--clock-control','none','--cache-control','none','--profile-from-start','off','--replay-mode','kernel','--kernel-name-base','demangled','--kernel-name','regex:.*FlashAttentionForwardSm100.*','--launch-count','1','--metrics',','.join(metrics),'--export',str(prefix)]+cmd
    sys.path.insert(0,str(P.parent/'ldred_model_20261127'));from resident_gap import monitored
    env=dict(os.environ)
    for k in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(k,None)
    log,obs=monitored(cmd,out/'profile',env,a.gap_timeout,a.timeout)
    r=json.loads((out/'worker/run.json').read_text());assert r['finite'] and r['control_bitwise_equal'] and r['repeat_bitwise_equal']
    eligible=set(obs['labels'])=={'NO_FOREIGN_ACTIVITY_OBSERVED_IN_SAMPLES'} and len(obs['configured_clock_power'])==1
    r.update(observation=obs,eligible=eligible,worker_json_sha256=sha((out/'worker/run.json').read_bytes()),log_sha256=sha(log.read_bytes()))
    if a.phase=='perf':
        db=prefix.with_suffix('.sqlite')
        with (out/'export.log').open('w') as f:subprocess.run([a.nsys,'export','--type=sqlite','--output',str(db),str(prefix.with_suffix('.nsys-rep'))],check=True,stdout=f,stderr=subprocess.STDOUT)
        with sqlite3.connect(f'file:{db.as_posix()}?mode=ro',uri=True) as con:
            names=dict(con.execute('select id,value from StringIds'))
            rows=con.execute('select start,end,demangledName,gridX,gridY,gridZ,blockX,blockY,blockZ,staticSharedMemory,dynamicSharedMemory from CUPTI_ACTIVITY_KIND_KERNEL order by start').fetchall()
        assert len(rows)==2 and all('FlashAttentionForwardSm100' in names[x[2]] and tuple(x[3:])==(148,1,1,512,1,1,0,190464) for x in rows)
        r.update(samples_ms=[(x[1]-x[0])/1e6 for x in rows],sqlite_sha256=sha(db.read_bytes()),kernel_records=rows)
        r['observed_best_ms']=min(r['samples_ms']);r['best_ms']=r['observed_best_ms'] if eligible else None
    elif a.phase in ('identity','counters'):
        body=parse_sections((out/'worker/selected.sass').read_text())[r['function']]
        values,units=ncu_audit(b,prefix,body,r)
        assert all(k in values and math.isfinite(float(values[k].replace(',',''))) for k in metrics)
        r.update(metrics={k:values[k] for k in metrics},units={k:units[k] for k in metrics},replay_passes=integer(values['profiler__replayer_passes']))
        assert 1<=r['replay_passes']<=5
        if a.phase=='counters':
            w=40*((q+255)//256)*((q+127)//128)
            assert integer(values[OPS])==4*w*256*128*128 and integer(values[INST])==16*w
            seconds=float(values['gpu__time_duration.sum'].replace(',',''))*{'ns':1e-9,'nsecond':1e-9,'us':1e-6,'usecond':1e-6,'second':1}[units['gpu__time_duration.sum']]
            cycles=float(values['sm__cycles_elapsed.avg'].replace(',',''));r.update(MHz=cycles/seconds/1e6,cycles_per_W=cycles*148/w,raw_reads=integer(values[READ]),raw_writes=integer(values[WRITE]))
    r['status']='PASS_NATIVE_WAIT_'+a.phase.upper();save(out/'result.json',r)
    print(json.dumps(dict(status=r['status'],arm=arm,sequence=q,eligible=eligible,samples_ms=r.get('samples_ms'))),flush=True)
    return r

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--run',action='store_true');ap.add_argument('--worker',action='store_true')
    ap.add_argument('--phase',choices=('smoke','identity','perf','counters'),required=True);ap.add_argument('--arm',choices=ARMS,default='control')
    ap.add_argument('--sequence',type=int,choices=SHAPES+(170100,510300),default=8193)
    ap.add_argument('--repo',type=Path,default=REPO);ap.add_argument('--overlay',type=Path,default=HERE/'overlay_v1')
    ap.add_argument('--smoke-gate',type=Path,default=HERE/'smoke_v1/gate.json');ap.add_argument('--control-object',type=Path)
    ap.add_argument('--seed',type=int,choices=(0,1,13),default=0)
    ap.add_argument('--out-dir',type=Path,required=True);ap.add_argument('--nsys',default='/usr/local/bin/nsys');ap.add_argument('--ncu',default=NCU)
    ap.add_argument('--gap-timeout',type=float,default=60);ap.add_argument('--timeout',type=float,default=1200)
    a=ap.parse_args();assert 0<a.gap_timeout<=120 and 0<a.timeout<=1800
    if not(a.run or a.worker):print(json.dumps(dict(status='PLAN_ONLY',GPU_launches=0,phase=a.phase,shape=[1,40,a.sequence,128])));return
    assert sys.platform.startswith('linux')
    assert a.phase=='smoke' or a.seed==0
    if a.worker:worker(a);return
    manifest,parent,selected,prov=provenance(a)
    if a.phase=='smoke':
        assert not a.out_dir.exists();a.out_dir.mkdir(parents=True);runs=[]
        for seed in (0,1,13):
            a.seed=seed
            for q in SHAPES:
                ctrl=a.out_dir/f'control_{q}_seed{seed}/worker/selected.o'
                for arm in ARMS:
                    out=a.out_dir/f'{arm}_{q}_seed{seed}';r=execute_one(a,arm,q,out,ctrl if arm!='control' else None);runs.append((out,r))
        compiled={};rows=[]
        for seed in (0,1,13):
            for q in SHAPES:
                pair=[r for _,r in runs if r['shape'][2]==q and r['seed']==seed];assert len(pair)==2
                assert pair[0]['inputs']==pair[1]['inputs'] and pair[0]['output_digest']==pair[1]['output_digest']
                for arm in ARMS:
                    r=next(r for r in pair if r['arm']==arm)
                    assert r['repeat_stress_calls']==20 and r['against_original_bf16_FP32_golden']['pass']
                    if arm not in compiled:compiled[arm]={}
                    if str(q) in compiled[arm]:assert compiled[arm][str(q)]==r['compiled_cubin_sha256']
                    compiled[arm][str(q)]=r['compiled_cubin_sha256']
                baseline,treatment=[next(r for r in pair if r['arm']==arm) for arm in ARMS]
                for op in ('UTCQMMA','UTCCP.T.S.4x32dp128bit','UTMALDG.3D','UTMASTG.4D','UTCBAR','STTM.x8'):
                    assert baseline['opcode_counts'].get(op)==treatment['opcode_counts'].get(op),(q,op)
                assert baseline['against_original_bf16_FP32_golden']['pass'] and treatment['against_original_bf16_FP32_golden']['pass']
                assert baseline['opcode_counts'].get('LDTM.STAT.x32.MAX.F32',0)==treatment['opcode_counts'].get('LDTM.STAT.x32.MAX.F32',0)
                rows.append(dict(sequence=q,seed=seed,bitwise_equal=True,same_inputs=True,repeat_stress_calls=20))
        assert all(compiled[arm]['8065']==compiled[arm]['8193'] for arm in ARMS)
        g=dict(status='PASS_NATIVE_WAIT_ALL_SHAPES_AND_STATIC_GATE',provenance=prov,rows=rows,compiled_cubin_sha256=compiled,
               workers=[dict(path=str(out/'worker/run.json'),sha256=sha((out/'worker/run.json').read_bytes())) for out,_ in runs],
               caveat='Only the steady QK0 observer wait moves from before PV1 to after PV1 and before QK1. All named notifications, both full waits, commits, phase flips, TMA releases and math are retained. Source recompilation may change scheduling.')
        save(a.out_dir/'gate.json',g);print(g['status'],flush=True)
    else:
        smoke_gate(a,prov)
        if a.phase in ('perf','counters'):
            f=HERE/f'identity_{a.arm}_v1/result.json';identity=json.loads(f.read_text())
            assert identity['status']=='PASS_NATIVE_WAIT_IDENTITY' and identity['provenance']==prov and identity['actual_full_function_bytes_match'] and identity['selected_source_matches']
            assert sha(Path(identity['ncu_report']).read_bytes())==identity['report_sha256']
        if a.arm=='defer_qk0_wait' and a.control_object is None:a.control_object=a.smoke_gate.parent/f'control_{a.sequence}_seed0/worker/selected.o'
        execute_one(a,a.arm,a.sequence,a.out_dir,a.control_object)

if __name__=='__main__':main()
