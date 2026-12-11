"""GPU worker for persistent-register score-load isolation and exact O guards."""
import argparse
from collections import Counter
import importlib.util,json,os,subprocess,sys
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from prepare import validate,sha,save,ARMS
from extract_lp_ncu_cubin import extract
from prepare_lp_correction_patch import parse_sections,encode,controls,audit_guards
from prepare_recompiled_corr_policy import opcode
from run_lp_sw32_smoke import tensor_hash
REPO=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')

def run(a):
    manifest=validate(H/'overlay_v1');assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    assert not any(k.startswith(('LP_FA4','FLASH_ATTENTION','FA_','CUTE_','CUTLASS_')) for k in os.environ)
    assert not any(k=='lp_fa4' or k.startswith('lp_fa4.') for k in sys.modules)
    root=H/'overlay_v1'/a.arm;sys.path.insert(0,str(root));sys.dont_write_bytecode=True
    spec=importlib.util.spec_from_file_location('score_register_original_bench',REPO/'comparison_b300/bench_lpfa4.py')
    bench=importlib.util.module_from_spec(spec);spec.loader.exec_module(bench)
    opts=argparse.Namespace(repo=REPO,heads=40,seed=a.seed,distribution='normal')
    r=dict(status='STARTING',shape=[1,40,a.sequence,128],arm=a.arm,policy=a.policy,phase=a.phase,seed=a.seed,
        source_manifest_sha256=sha(H/'overlay_v1/manifest.json'),worker_sha256=sha(__file__),metadata=bench.metadata(opts),
        correct_FA_claim=False,globaltimer=False,no_clock_changes=True)
    save(a.out_dir/'run.json',r);cache=None;compiled=None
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
        baseline=fn().clone();torch.cuda.synchronize();assert len(cache.cache)==1
        key,compiled=next(iter(cache.cache.items()));obj=a.out_dir/'compiled.o';compiled.export_to_c(object_file_path=str(obj),function_name='lp_forward')
        host=obj.read_bytes();raw,details=extract(host);cp=a.out_dir/'compiled.cubin';cp.write_bytes(raw)
        sass=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(cp)],text=True);(a.out_dir/'compiled.sass').write_text(sass)
        funcs=parse_sections(sass);assert len(funcs)==1;name,body=next(iter(funcs.items()));words=encode(body)
        assert raw.count(words)==host.count(raw)==1
        audit=audit_guards(body) if a.sequence>=8065 else None
        assert a.policy=='native' or audit is not None
        modified=bytearray(raw);selected_body=[dict(x) for x in body];offset=raw.index(words);changes=[]
        if a.policy!='native':
            for g in audit['guards']:
                x=selected_body[g['guard_pc']//16];before=dict(x)
                x['lo']=(x['lo']&~(15<<12))|((7 if a.policy=='skip' else 15)<<12)
                x['asm']=('' if a.policy=='skip' else '@!PT ')+f"BRA 0x{g['target_pc']:x}"
                assert controls(x)==controls(before)
                modified[offset+x['pc']:offset+x['pc']+8]=x['lo'].to_bytes(8,'little')
                changes.append(offset+x['pc']+1)
        modified=bytes(modified);assert [i for i,(x,y) in enumerate(zip(raw,modified)) if x!=y]==changes
        pos=host.index(raw);selected_host=host[:pos]+modified+host[pos+len(raw):]
        assert len(selected_host)==len(host) and [i for i,(x,y) in enumerate(zip(host,selected_host)) if x!=y]==[pos+i for i in changes]
        sp=a.out_dir/'selected.cubin';sp.write_bytes(modified);so=a.out_dir/'selected.o';so.write_bytes(selected_host)
        ss=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(sp)],text=True);(a.out_dir/'selected.sass').write_text(ss)
        assert parse_sections(ss)=={name:selected_body}
        res=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-resource-usage',str(sp)],text=True);(a.out_dir/'resources.txt').write_text(res)
        counts=dict(Counter(opcode(x) for x in selected_body))
        assert 'STACK:0' in res and 'LOCAL:0' in res and not counts.get('LDL') and not counts.get('STL')
        if a.sequence>=8065:assert counts['UTCQMMA']==48 and counts.get('LDTM.STAT.x32.MAX.F32',0)==0
        if a.phase!='smoke':
            gate=json.loads((H/'gate.json').read_text());assert gate['status']=='PASS_SCORE_REGISTER_GATES'
            assert gate['worker_sha256']==sha(__file__) and gate['source_manifest_sha256']==r['source_manifest_sha256']
            expected=gate['cases'][a.arm+'/'+a.policy]
            assert sha(cp)==expected['compiled_cubin_sha256'] and sha(sp)==expected['selected_cubin_sha256']
        module=cute.runtime.load_module(str(so),enable_tvm_ffi=True);cache.cache[key]=getattr(module,'lp_forward')
        output=fn().clone();torch.cuda.synchronize();repeat=fn().clone();torch.cuda.synchronize()
        finite=bool(torch.isfinite(output).all());same=bool(torch.equal(output,repeat));aot_same=bool(torch.equal(output,baseline))
        assert finite and same
        assert aot_same
        if a.phase=='smoke':
            for _ in range(19):
                repeat=fn();torch.cuda.synchronize();assert bool(torch.equal(output,repeat))
            r['repeat_stress_calls']=20
            r['inputs']={n:tensor_hash(torch,t) for n,t in zip(('Q','K','V'),original)}
            r['output_digest']=tensor_hash(torch,output);r['baseline_digest']=tensor_hash(torch,baseline)
            if False:
                golden=bench.reference(torch,*original,chunk=128);r['quality']=bench.quality(torch,output,golden);assert r['quality']['pass'];del golden
        loaded={}
        for n,m in sys.modules.items():
            if (n=='lp_fa4' or n.startswith('lp_fa4.')) and getattr(m,'__file__',None):
                f=Path(m.__file__).resolve();assert f.is_relative_to(root.resolve())
                rel=f.relative_to(root/'lp_fa4').as_posix();assert sha(f)==manifest['arms'][a.arm]['files'][rel];loaded[n]=dict(path=str(f),sha256=sha(f))
        if a.phase=='smoke' and a.arm=='reload' and a.sequence==8193 and a.seed==0:
            parent_manifest=json.loads((P/'lp_source_guard_artifacts_v1/manifest.json').read_text())
            parent_record=json.loads(Path(parent_manifest['parents']['oneadd_keep_loads']['worker_json']).read_text())
            r['matches_parent_oneadd_digest']=tensor_hash(torch,output)==parent_record['output']
            assert r['matches_parent_oneadd_digest']
        r.update(finite=finite,repeat_bitwise_equal=same,AOT_or_execute_bitwise_equal=aot_same,compiled_cubin_sha256=sha(cp),selected_cubin_sha256=sha(sp),
                 selected_object_sha256=sha(so),function=name,opcode_counts=counts,resources=res,patch_changed_bytes=changes,guard_audit=audit,loaded_sources=loaded,extraction=details)
        if a.phase=='smoke':r['status']='PASS_SCORE_REGISTER_SMOKE'
        else:
            for _ in range(10):fn()
            torch.cuda.synchronize();r.update(status='CAPTURE_PENDING',warmup=10,captured_forward_calls=2);save(a.out_dir/'run.json',r)
            rt=torch.cuda.cudart();rt.cudaProfilerStart()
            try:
                for _ in range(2):selected=fn()
                torch.cuda.synchronize()
            finally:rt.cudaProfilerStop()
            r.update(status='CAPTURE_COMPLETE',post_capture_same=bool(torch.equal(output,selected)))
            assert r['post_capture_same']
    except BaseException as e:r.update(status='STOPPED_RETAINED',error=repr(e));raise
    finally:
        if cache is not None and compiled is not None:cache.cache[key]=compiled
        save(a.out_dir/'run.json',r)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--phase',choices=['smoke','identity','perf','counters'],required=True);p.add_argument('--arm',choices=ARMS,required=True)
    p.add_argument('--policy',choices=['native','skip','execute'],required=True);p.add_argument('--sequence',type=int,choices=[127,257,8065,8193,170100,510300],required=True)
    p.add_argument('--seed',type=int,choices=[0,1,13],default=0);p.add_argument('--out-dir',type=Path,required=True);a=p.parse_args()
    assert sys.platform.startswith('linux') and (a.phase=='smoke' or a.seed==0);run(a)
