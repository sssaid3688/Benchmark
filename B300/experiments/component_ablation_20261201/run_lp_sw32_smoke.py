"""Independent source hw32/sw32 correctness and AOT export. CPU plan by default.

Root schedules --run. Each arm/shape starts a separate monitored process, using
unchanged quantization and deterministic inputs. No clocks or installed files
are changed; old accuracy gates are neither reused nor rewritten.
"""
import argparse
import collections
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from prepare_lp_sw32_overlay import validate,sha,save
from extract_lp_ncu_cubin import extract

P=Path(__file__).resolve().parent
REPO=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')

def tensor_hash(torch,t):
    import hashlib
    raw=t.detach().contiguous().view(torch.uint8).reshape(-1);h=hashlib.sha256()
    for start in range(0,raw.numel(),4*1024*1024):h.update(raw[start:start+4*1024*1024].cpu().numpy().tobytes())
    return dict(bytes=raw.numel(),sha256=h.hexdigest())

def worker(a):
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    m=validate(a.overlay);import_root=(a.overlay/a.arm).resolve()
    assert not any(k.startswith(('LP_FA4','FLASH_ATTENTION','FA_','CUTE_','CUTLASS_')) for k in os.environ)
    assert not any(k=='lp_fa4' or k.startswith('lp_fa4.') for k in sys.modules)
    sys.dont_write_bytecode=True;sys.path.insert(0,str(import_root))
    spec=importlib.util.spec_from_file_location('lp_sw32_original_bench',a.repo/'comparison_b300/bench_lpfa4.py')
    bench=importlib.util.module_from_spec(spec);spec.loader.exec_module(bench)
    opt=argparse.Namespace(repo=a.repo,heads=40,seed=0,distribution='normal')
    rec=dict(status='STARTING',arm=a.arm,sequence=a.sequence,b=1,h=40,d=128,driver_sha256=sha(Path(__file__).read_bytes()),
        overlay_manifest_sha256=sha((a.overlay/'manifest.json').read_bytes()),metadata=bench.metadata(opt),
        old_accuracy_gate_reused=False,source_overlay=str(import_root),globaltimer=False)
    save(a.out_dir/'status.json',rec)
    try:
        import torch
        import cutlass.cute as cute
        import lp_fa4.cute.interface as interface
        import lp_fa4.cute.cache_utils as cache_utils
        assert cache_utils.CUTE_DSL_CACHE_ENABLED is False
        loaded={name:Path(mod.__file__).resolve() for name,mod in sys.modules.items() if name.startswith('lp_fa4') and getattr(mod,'__file__',None)}
        for name,f in loaded.items():
            assert f.is_relative_to(import_root), (name,str(f))
            relative=f.relative_to(import_root/'lp_fa4').as_posix()
            assert sha(f.read_bytes())==m['arms'][a.arm]['files'][relative]
        rec['loaded_sources']={name:dict(path=str(f),sha256=sha(f.read_bytes())) for name,f in loaded.items()}
        torch.set_grad_enabled(False);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False
        torch.cuda.set_device(0)
        original,meta,operands=bench.prepare(torch,opt,a.sequence)
        rec['inputs']={n:tensor_hash(torch,t) for n,t in zip(('Q_bf16','K_bf16','V_bf16'),original)}
        for n,operand,orientation in zip(('Q','K','V'),operands,('hdim','hdim','seq')):
            for attr in (orientation,orientation+'_scale'):rec['inputs'][n+'_'+attr]=tensor_hash(torch,getattr(operand,attr))
        rec['operand_layout']=bench.operand_layout(operands)
        cache=interface._flash_attn_fwd.compile_cache;assert not cache.cache
        fn=bench.callable_for('mxfp8_broadcast_b1',original,meta,operands)
        out=fn().clone();torch.cuda.synchronize();repeat=fn();torch.cuda.synchronize()
        rec.update(finite=bool(torch.isfinite(out).all()),repeat_bitwise_equal=bool(torch.equal(out,repeat)),output=tensor_hash(torch,out),output_shape=list(out.shape),output_dtype=str(out.dtype))
        assert rec['finite'] and rec['repeat_bitwise_equal'] and tuple(out.shape)==tuple(original[0].shape)
        assert len(cache.cache)==1;key,compiled=next(iter(cache.cache.items()))
        obj=a.out_dir/'compiled.o';compiled.export_to_c(object_file_path=str(obj),function_name='lp_forward')
        cubin,details=extract(obj.read_bytes());(a.out_dir/'compiled.cubin').write_bytes(cubin)
        dis=subprocess.check_output([a.cuobjdump,'--dump-sass',str(a.out_dir/'compiled.cubin')],text=True)
        (a.out_dir/'compiled.sass').write_text(dis)
        resources=subprocess.check_output([a.cuobjdump,'--dump-resource-usage',str(a.out_dir/'compiled.cubin')],text=True)
        (a.out_dir/'resources.txt').write_text(resources)
        instructions=re.findall(r'/\*[0-9a-f]+\*/\s+(?:@!?\w+\s+)?([A-Z][A-Za-z0-9_.]*)\s',dis)
        counts=dict(collections.Counter(instructions)); red=sum(v for k,v in counts.items() if k.startswith('LDTM') and '.STAT' in k)
        rec.update(cubin_sha256=sha(cubin),extracted_ELF=details,host_object_sha256=sha(obj.read_bytes()),sass_sha256=sha(dis.encode()),opcode_counts=counts,LDRED_static=red)
        assert any(k.startswith('UTCQMMA') for k in counts) and any(k.startswith('MUFU') for k in counts)
        if a.arm=='sw32':assert red==0 and any(k.startswith('FMNMX') for k in counts), 'Software max and no LD.RED required'
        if a.arm=='hw32' and a.sequence==8193:assert red==4,'Pinned long-loop hardware baseline must contain four LD.RED sites'
        module=cute.runtime.load_module(str(obj),enable_tvm_ffi=True);cache.cache[key]=getattr(module,'lp_forward')
        roundtrip=fn();torch.cuda.synchronize();rec['AOT_roundtrip_bitwise_equal']=bool(torch.equal(out,roundtrip));assert rec['AOT_roundtrip_bitwise_equal']
        cache.cache[key]=compiled
        ref=bench.reference(torch,*original,chunk=128)
        rec['against_original_bf16_FP32_golden']=bench.quality(torch,out,ref)
        assert rec['against_original_bf16_FP32_golden']['pass']
        raw=out.detach().contiguous().view(torch.uint8).reshape(-1)
        with (a.out_dir/'output.bf16').open('wb') as f:
            for first in range(0,raw.numel(),4*1024*1024):f.write(raw[first:first+4*1024*1024].cpu().numpy().tobytes())
        assert sha((a.out_dir/'output.bf16').read_bytes())==rec['output']['sha256']
        rec.update(status='PASS_SOURCE_ARM_SMOKE_AOT_EXPORTED',actual_loaded_NCU_identity_pending=True,
            performance_claim=False,interpretation='Correctness and exported compiled artifact only; NCU actual-loaded identity, long-shape resources/counters and timings are separate gates.')
        save(a.out_dir/'worker.json',rec)
    except BaseException as error:rec.update(status='STOPPED_RETAINED_ARTIFACTS',error=repr(error));raise
    finally:save(a.out_dir/'status.json',rec)

def compare_cpu(hw,sw):
    import numpy as np
    a=json.loads((hw/'worker.json').read_text());b=json.loads((sw/'worker.json').read_text())
    assert a['status']==b['status']=='PASS_SOURCE_ARM_SMOKE_AOT_EXPORTED'
    assert a['inputs']==b['inputs'] and a['operand_layout']==b['operand_layout']
    assert a['output_shape']==b['output_shape'] and a['output_dtype']==b['output_dtype']=='torch.bfloat16'
    raw_a=np.memmap(hw/'output.bf16',dtype='<u2',mode='r');raw_b=np.memmap(sw/'output.bf16',dtype='<u2',mode='r');assert raw_a.shape==raw_b.shape
    squares=signal=0.;maxabs=0.;different=0
    for first in range(0,len(raw_a),1024*1024):
        x=(raw_a[first:first+1024*1024].astype(np.uint32)<<16).view(np.float32).astype(np.float64)
        y=(raw_b[first:first+1024*1024].astype(np.uint32)<<16).view(np.float32).astype(np.float64)
        diff=x-y;different+=int(np.count_nonzero(raw_a[first:first+len(x)]!=raw_b[first:first+len(x)]))
        maxabs=max(maxabs,float(np.abs(diff).max()));squares+=float(np.dot(diff,diff));signal+=float(np.dot(x,x))
    row=dict(sequence=a['sequence'],same_input_hashes=True,bitwise_equal=a['output']==b['output'],different_elements=different,
        max_abs=maxabs,relative_l2=(squares/max(signal,1e-300))**.5,hw32_cubin_sha256=a['cubin_sha256'],sw32_cubin_sha256=b['cubin_sha256'],
        hw32_LDRED=a['LDRED_static'],sw32_LDRED=b['LDRED_static'],hw32_golden=a['against_original_bf16_FP32_golden'],sw32_golden=b['against_original_bf16_FP32_golden'])
    assert row['bitwise_equal']==(different==0)
    return row

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',action='store_true');p.add_argument('--worker',action='store_true')
    p.add_argument('--repo',type=Path,default=REPO);p.add_argument('--overlay',type=Path,default=P/'lp_sw32_overlay_v1')
    p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--arm',choices=('hw32','sw32'),default='sw32')
    p.add_argument('--sequence',type=int,choices=(127,129,257,8193),default=8193);p.add_argument('--sequences',type=int,nargs='+',default=[8193])
    p.add_argument('--cuobjdump',default='/usr/local/cuda/bin/cuobjdump');p.add_argument('--gap-timeout',type=float,default=60);p.add_argument('--timeout',type=float,default=1800)
    a=p.parse_args();assert set(a.sequences).issubset({127,129,257,8193}) and len(a.sequences)==len(set(a.sequences))
    if not a.run and not a.worker:
        print(json.dumps(dict(status='PLAN_ONLY_NO_GPU',arms=['hw32','sw32'],sequences=a.sequences,b=1,h=40,d=128,per_arm='three attention calls, FP32 golden; independent process and AOT export',clock_changes=False,old_gates_reused=False,performance=False),indent=2));return
    assert sys.platform.startswith('linux')
    if a.worker:worker(a);return
    assert not a.out_dir.exists();validate(a.overlay);a.out_dir.mkdir(parents=True)
    from run_own_h40_opportunistic import monitored,OLD
    sys.path.insert(0,str(OLD))
    rec=dict(status='STARTING',driver_sha256=sha(Path(__file__).read_bytes()),overlay_manifest_sha256=sha((a.overlay/'manifest.json').read_bytes()),rows=[],runs=[],whole_exclusive_window=False)
    save(a.out_dir/'status.json',rec)
    try:
        for q in a.sequences:
            for arm in ('hw32','sw32'):
                output=a.out_dir/f'q{q}_{arm}'
                command=[sys.executable,str(Path(__file__).resolve()),'--worker','--repo',str(a.repo),'--overlay',str(a.overlay.resolve()),'--arm',arm,'--sequence',str(q),'--out-dir',str(output.resolve()),'--cuobjdump',a.cuobjdump]
                log,assessment=monitored(command,a.out_dir/f'q{q}_{arm}_monitor',dict(os.environ),a.gap_timeout,a.timeout)
                rec['runs'].append(dict(sequence=q,arm=arm,worker_json=str(output/'worker.json'),worker_sha256=sha((output/'worker.json').read_bytes()),log=str(log),log_sha256=sha(log.read_bytes()),assessment=assessment));save(a.out_dir/'status.json',rec)
            row=compare_cpu(a.out_dir/f'q{q}_hw32',a.out_dir/f'q{q}_sw32');rec['rows'].append(row);save(a.out_dir/'status.json',rec)
            assert row['bitwise_equal'],'Record exact mismatch and stop; inspect differences before declaring sw32 equivalence'
        rec.update(status='PASS_SW32_CORRECTNESS_SAME_QUANTIZED_INPUTS',required_full_suite_complete=set(a.sequences)=={127,129,257,8193},
            NCU_loaded_identity_pending=True,performance_ready=False)
        save(a.out_dir/'smoke.json',rec);print(json.dumps(rec,indent=2))
    except BaseException as error:rec.update(status='STOPPED_RETAINED_ARTIFACTS',error=repr(error));raise
    finally:save(a.out_dir/'status.json',rec)

if __name__=='__main__':main()
