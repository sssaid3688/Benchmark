"""Four-parent MMA probe; explicit --run required. Never modifies source kernels."""
import argparse
from collections import Counter
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys

HERE=Path(__file__).resolve().parent
P=HERE.parent
REPO=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')
HELPER_SHA='c0e27e96be6bdf82eab6a91a2f153b932e06d8e7058aa598c50017097b56b1d2'
ARMS=('native_control','native_defer_qk0_wait','diagnostic_control','diagnostic_defer_qk0_wait')
EVENTS=['QK0_commit','P1O1_acquire_before','P1O1_acquire_after','PV1_and_deferred_wait_done','p0_named_barrier_done','QK1_wait_done']
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def save(p,x): Path(p).write_text(json.dumps(x,indent=2,allow_nan=False)+'\n')

def decode(probe,q,enabled):
    n=(q+127)//128;v=probe.cpu().tolist();expected=enabled and n>=32
    assert len(v)==96 and all(type(x)==int and 0<=x<2**63 for x in v)
    windows=[[8,16],[n-16,n-8]]
    if expected:
        for w in range(2):
            last=0
            for i in range(8):
                row=v[(w*8+i)*6:(w*8+i+1)*6]
                assert row==sorted(row) and row[0]>last, (w,i,row,last)
                last=row[-1]
    else:assert not any(v)
    return dict(schema='mma_single_lane_2x8x6_v3',shape=[1,40,q,128],probe=v,
                mode='probe' if enabled else 'off',capture_expected=expected,windows=windows,events=EVENTS,
                selected=dict(cta=0,m_block=0,head=0,batch=0,tid=384),
                semantics='New QK j=i+1; PV consumes j-1. Program/wait spans, not asynchronous MMA execution duration.',
                validation='PASS_ALL_SLOTS_ORDERED' if expected else 'PASS_INACTIVE_ALL_ZERO')

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run',action='store_true')
    ap.add_argument('--arm',choices=ARMS,required=True);ap.add_argument('--mode',choices=['smoke','capture'],required=True)
    ap.add_argument('--sequence',type=int,choices=[127,8065,8193,170100,510300],required=True)
    ap.add_argument('--variant',choices=['off','probe'],default='probe');ap.add_argument('--out-dir',type=Path,required=True)
    ap.add_argument('--gate',type=Path);a=ap.parse_args()
    if not a.run:print(vars(a));return
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    assert not any(k.startswith(('LP_FA4','FLASH_ATTENTION','FA_','CUTE_','CUTLASS_')) for k in os.environ)
    manifest_path=HERE/'overlay_v1/manifest.json';manifest=json.loads(manifest_path.read_text())
    root=HERE/'overlay_v1'/a.arm
    files={f.relative_to(root/'lp_fa4').as_posix():sha(f) for f in (root/'lp_fa4').rglob('*.py')}
    assert files==manifest['arms'][a.arm]['files']
    basepath=REPO/'comparison_b300/bench_lpfa4.py';assert sha(basepath)==HELPER_SHA
    identity=dict(driver_sha256=sha(__file__),manifest_sha256=sha(manifest_path),arm=a.arm,helper_sha256=HELPER_SHA)
    if a.mode=='capture':
        assert a.gate
        gate=json.loads(a.gate.read_text());assert gate['status']=='PASS' and gate['identity']==identity
        assert gate['shape']==[1,40,8193,128] and gate['off_on_bitwise_equal']
    sys.path.insert(0,str(P));sys.path.insert(0,str(root));sys.dont_write_bytecode=True
    from extract_lp_ncu_cubin import extract
    from prepare_recompiled_corr_policy import parse_sections,encode,opcode
    spec=importlib.util.spec_from_file_location('mma_probe_bench_helpers',basepath)
    bench=importlib.util.module_from_spec(spec);spec.loader.exec_module(bench)
    import torch
    from lp_fa4.cute import mxfp8_flash_attn_varlen_forward,interface
    import lp_fa4.cute.cache_utils as cache_utils
    assert not cache_utils.CUTE_DSL_CACHE_ENABLED
    torch.set_grad_enabled(False);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False
    opts=argparse.Namespace(repo=REPO,heads=40,seed=0,distribution='normal')
    rec=dict(status='STARTED',identity=identity,shape=[1,40,a.sequence,128],mode=a.mode,variant=a.variant,
             native_FA_math=a.arm.startswith('native'),metadata=bench.metadata(opts),no_clock_changes=True)
    save(a.out_dir/'result.json',rec)
    try:
        original,meta,operands=bench.prepare(torch,opts,a.sequence)
        probe=torch.zeros(96,dtype=torch.int64,device='cuda')
        def fn(flag):return mxfp8_flash_attn_varlen_forward(*operands,meta,meta,broadcast_q=True,return_lse=False,
                                                          probe_tensor=probe,probe_enabled=flag)[0]
        def initial_export(flag):
            cache=interface._flash_attn_fwd.compile_cache.cache;before=set(cache)
            out=fn(flag).clone();torch.cuda.synchronize();new=set(cache)-before;assert len(new)==1
            name='probe' if flag else 'off';obj=a.out_dir/(name+'.o')
            cache[next(iter(new))].export_to_c(object_file_path=str(obj),function_name='lp_forward')
            raw,details=extract(obj.read_bytes());cubin=a.out_dir/(name+'.cubin');cubin.write_bytes(raw)
            sass=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(cubin)],text=True)
            resources=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-resource-usage',str(cubin)],text=True)
            (a.out_dir/(name+'.sass')).write_text(sass);(a.out_dir/(name+'.resources')).write_text(resources)
            funcs=parse_sections(sass);assert len(funcs)==1;kernel,body=next(iter(funcs.items()))
            counts=dict(Counter(opcode(x) for x in body))
            assert not counts.get('LDL') and not counts.get('STL') and 'STACK:0' in resources
            if a.sequence>=8193:assert counts.get('UTCQMMA')==48
            data=dict(cubin_sha256=sha(cubin),object_sha256=sha(obj),function_sha256=hashlib.sha256(encode(body)).hexdigest(),
                      opcode_counts=counts,resources=resources,extraction=details)
            return out,data
        off,off_info=initial_export(False);off_probe=decode(probe,a.sequence,False)
        rec['off_binary']=off_info;save(a.out_dir/'off_probe.json',off_probe)
        enabled=a.variant=='probe'
        if a.mode=='smoke' or enabled:
            probe.zero_();on,on_info=initial_export(True);on_probe=decode(probe,a.sequence,True)
            rec.update(probe_binary=on_info,off_on_bitwise_equal=bool(torch.equal(off,on)))
            save(a.out_dir/'on_initial_probe.json',on_probe);assert rec['off_on_bitwise_equal']
        else:rec['off_on_bitwise_equal']=None
        if a.mode=='smoke':
            for _ in range(20):
                y=fn(True);torch.cuda.synchronize();assert bool(torch.equal(y,off))
                decode(probe,a.sequence,True)
            rec.update(repeat_bitwise_equal=True,repeat_calls=20,finite=bool(torch.isfinite(on).all()))
            if a.arm.startswith('native'):
                golden=bench.reference(torch,*original,chunk=128);quality=bench.quality(torch,on,golden)
                rec['original_bf16_fp32_quality']=quality;assert quality['pass']
            rec['status']='PASS';save(a.out_dir/'probe.json',decode(probe,a.sequence,True))
        else:
            for _ in range(10):y=fn(enabled)
            torch.cuda.synchronize();assert bool(torch.equal(y,off)) and bool(torch.isfinite(y).all())
            probe.zero_();torch.cuda.synchronize()
            rec.update(status='CAPTURE_PENDING',warmup=10,captured_calls=2)
            save(a.out_dir/'result.json',rec)
            rt=torch.cuda.cudart();rt.cudaProfilerStart()
            try:
                for _ in range(2):y=fn(enabled)
                torch.cuda.synchronize()
            finally:rt.cudaProfilerStop()
            data=decode(probe,a.sequence,enabled);save(a.out_dir/'probe.json',data)
            rec.update(status='PASS',post_capture_same=bool(torch.equal(y,off)),probe_last_launch_only=True,
                       gate_sha256=sha(a.gate),finite=bool(torch.isfinite(y).all()))
            assert rec['post_capture_same']
        assert rec['finite']
        rec['loaded_sources']={}
        for name,module in sys.modules.items():
            if (name=='lp_fa4' or name.startswith('lp_fa4.')) and getattr(module,'__file__',None):
                f=Path(module.__file__).resolve();assert f.is_relative_to(root.resolve())
                assert sha(f)==files[f.relative_to(root/'lp_fa4').as_posix()]
                rec['loaded_sources'][name]=sha(f)
    except BaseException as e:rec.update(status='STOPPED_RETAINED',error=repr(e));raise
    finally:save(a.out_dir/'result.json',rec)
    print(json.dumps(dict(status=rec['status'],arm=a.arm,sequence=a.sequence,variant=a.variant)),flush=True)

if __name__=='__main__':main()
