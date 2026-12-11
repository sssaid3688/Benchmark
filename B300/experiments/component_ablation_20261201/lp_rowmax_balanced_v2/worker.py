"""GPU worker for exact binary max variants of the unchanged native compiled source."""
import argparse,importlib.util,json,os,subprocess,sys
from collections import Counter
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from prepare import ARMS,validate,sha,save
from extract_lp_ncu_cubin import extract
from prepare_recompiled_corr_policy import parse_sections,encode,opcode
from run_lp_sw32_smoke import tensor_hash
REPO=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')
def run(a):
    source=validate(H/'overlay_v1');pm=json.loads((H/'artifacts_v1/manifest.json').read_text());df=json.loads((H/'dataflow.json').read_text())
    assert pm['status']=='PASS_ROWMAX_BINARY_MATRIX_CPU' and df['status']=='PASS_ROWMAX_DATAFLOW'
    assert df['patch_manifest_sha256']==sha(H/'artifacts_v1/manifest.json') and pm['source_manifest_sha256']==sha(H/'overlay_v1/manifest.json')
    v=next(v for v in pm['variants'] if (v['arm'],v['policy'])==(a.arm,a.policy));cp=H/'artifacts_v1'/v['file'];assert sha(cp)==v['sha256']
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    assert not any(k.startswith(('LP_FA4','FLASH_ATTENTION','FA_','CUTE_','CUTLASS_')) for k in os.environ)
    assert not any(k=='lp_fa4' or k.startswith('lp_fa4.') for k in sys.modules)
    root=H/'overlay_v1';sys.path.insert(0,str(root));sys.dont_write_bytecode=True
    spec=importlib.util.spec_from_file_location('score_common_runtime_bench',REPO/'comparison_b300/bench_lpfa4.py');bench=importlib.util.module_from_spec(spec);spec.loader.exec_module(bench)
    opts=argparse.Namespace(repo=REPO,heads=40,seed=a.seed,distribution='normal')
    r=dict(status='STARTING',shape=[1,40,a.sequence,128],arm=a.arm,policy=a.policy,phase=a.phase,seed=a.seed,
        source_manifest_sha256=sha(H/'overlay_v1/manifest.json'),patch_manifest_sha256=sha(H/'artifacts_v1/manifest.json'),dataflow_sha256=sha(H/'dataflow.json'),worker_sha256=sha(__file__),
        metadata=bench.metadata(opts),correct_FA_claim=False,globaltimer=False,no_clock_changes=True)
    save(a.out_dir/'run.json',r);cache=None;compiled=None
    try:
        import torch
        import cutlass.cute as cute
        import lp_fa4.cute.interface as interface
        import lp_fa4.cute.cache_utils as cache_utils
        assert not cache_utils.CUTE_DSL_CACHE_ENABLED
        torch.set_grad_enabled(False);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False;torch.cuda.set_device(0)
        original,meta,operands=bench.prepare(torch,opts,a.sequence);fn=bench.callable_for('mxfp8_broadcast_b1',original,meta,operands)
        cache=interface._flash_attn_fwd.compile_cache;assert not cache.cache
        raw_output=fn().clone();torch.cuda.synchronize();assert bool(torch.isfinite(raw_output).all()) and len(cache.cache)==1
        key,compiled=next(iter(cache.cache.items()));obj=a.out_dir/'compiled.o';compiled.export_to_c(object_file_path=str(obj),function_name='lp_forward')
        host=obj.read_bytes();raw,details=extract(host);(a.out_dir/'compiled.cubin').write_bytes(raw)
        assert sha(a.out_dir/'compiled.cubin')==pm['parent_cubin_sha256'],'Current shape must recompile to the common audited binary'
        selected=cp.read_bytes();assert host.count(raw)==1;at=host.index(raw);so=a.out_dir/'selected.o';so.write_bytes(host[:at]+selected+host[at+len(raw):])
        changed=[i for i,(x,y) in enumerate(zip(raw,selected)) if x!=y];assert changed==v['changed_bytes']
        assert [i for i,(x,y) in enumerate(zip(host,so.read_bytes())) if x!=y]==[at+i for i in changed]
        sp=a.out_dir/'selected.cubin';sp.write_bytes(selected)
        ss=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(sp)],text=True);(a.out_dir/'selected.sass').write_text(ss)
        funcs=parse_sections(ss);assert len(funcs)==1;name,body=next(iter(funcs.items()));assert __import__('hashlib').sha256(encode(body)).hexdigest()==v['function_sha256']
        res=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-resource-usage',str(sp)],text=True);(a.out_dir/'resources.txt').write_text(res);assert res==pm['resources']
        counts=Counter(opcode(x) for x in body);assert 'STACK:0' in res and not any(k.startswith(('LDL','STL')) for k in counts) and counts['UTCQMMA']==48
        module=cute.runtime.load_module(str(so),enable_tvm_ffi=True);cache.cache[key]=getattr(module,'lp_forward')
        output=fn().clone();torch.cuda.synchronize();repeat=fn().clone();torch.cuda.synchronize()
        assert bool(torch.isfinite(output).all()) and bool(torch.equal(output,repeat))
        if a.phase=='smoke':
            for _ in range(19):repeat=fn();torch.cuda.synchronize();assert bool(torch.equal(output,repeat))
            r['repeat_stress_calls']=20;r['inputs']={n:tensor_hash(torch,t) for n,t in zip(('Q','K','V'),original)};r['output_digest']=tensor_hash(torch,output)
            delta=output.float()-raw_output.float()
            r['against_native_same_quantized_input']=dict(max_abs=float(delta.abs().max()),rmse=float(delta.square().mean().sqrt()),bitwise_equal=bool(torch.equal(output,raw_output)))
        # Identical reference launch and retained output footprint for every arm.
        phase='smoke' if a.phase in ('smoke','identity') else 'perf'
        suffix='_seed13' if a.seed else ''
        if a.arm=='max_keep':reference_object=so
        else:
            ref=H/f'{phase}_max_keep_{a.policy}_{a.sequence}{suffix}_v1/worker'
            rr=json.loads((ref/'run.json').read_text());assert rr['finite'] and rr['repeat_bitwise_equal']
            assert rr['source_manifest_sha256']==r['source_manifest_sha256'] and rr['worker_sha256']==sha(__file__)
            assert rr['shape']==r['shape'] and rr['seed']==a.seed and rr['policy']==a.policy
            assert sha(ref/'selected.o')==rr['selected_object_sha256']
            reference_object=ref/'selected.o';r['common_control_record_sha256']=sha(ref/'run.json')
        reference_module=cute.runtime.load_module(str(reference_object),enable_tvm_ffi=True)
        selected_fn=cache.cache[key];cache.cache[key]=getattr(reference_module,'lp_forward')
        try:reference=fn().clone();torch.cuda.synchronize()
        finally:cache.cache[key]=selected_fn
        r['same_common_control']=bool(torch.equal(output,reference));assert r['same_common_control']
        r['reference_forward_calls']=1
        r['validation_live_allocation_bytes']=torch.cuda.memory_allocated()
        r['validation_reserved_bytes']=torch.cuda.memory_reserved()
        loaded={}
        for n,m in sys.modules.items():
            if (n=='lp_fa4' or n.startswith('lp_fa4.')) and getattr(m,'__file__',None):
                f=Path(m.__file__).resolve();assert f.is_relative_to(root.resolve());rel=f.relative_to(root/'lp_fa4').as_posix();assert sha(f)==source['files'][rel];loaded[n]=dict(path=str(f),sha256=sha(f))
        r.update(finite=True,repeat_bitwise_equal=True,compiled_cubin_sha256=pm['parent_cubin_sha256'],selected_cubin_sha256=sha(sp),selected_object_sha256=sha(so),
            function=name,opcode_counts=dict(counts),resources=res,patch_changed_bytes=changed,loaded_sources=loaded,extraction=details)
        if a.phase=='smoke':r['status']='PASS_ROWMAX_SMOKE'
        else:
            gate=json.loads((H/'gate.json').read_text());assert gate['worker_sha256']==sha(__file__) and gate['cases'][a.arm+'/'+a.policy]['selected_cubin_sha256']==sha(sp)
            for _ in range(10):fn()
            torch.cuda.synchronize();r.update(status='CAPTURE_PENDING',warmup=10,captured_forward_calls=2,capture_entry_live_allocation_bytes=torch.cuda.memory_allocated(),capture_entry_reserved_bytes=torch.cuda.memory_reserved());save(a.out_dir/'run.json',r)
            rt=torch.cuda.cudart();rt.cudaProfilerStart()
            try:
                for _ in range(2):last=fn()
                torch.cuda.synchronize()
            finally:rt.cudaProfilerStop()
            r.update(status='CAPTURE_COMPLETE',post_capture_same=bool(torch.equal(output,last)));assert r['post_capture_same']
    except BaseException as e:r.update(status='STOPPED_RETAINED',error=repr(e));raise
    finally:
        if cache is not None and compiled is not None:cache.cache[key]=compiled
        save(a.out_dir/'run.json',r)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--phase',choices=['smoke','identity','perf','counters'],required=True);p.add_argument('--arm',choices=ARMS,required=True);p.add_argument('--policy',choices=['native','skip','execute'],required=True)
    p.add_argument('--sequence',type=int,choices=[8065,8193,170100,510300],required=True);p.add_argument('--seed',type=int,choices=[0,13],default=0);p.add_argument('--out-dir',type=Path,required=True);a=p.parse_args();assert sys.platform.startswith('linux');run(a)
