"""Independent matched-sw32/oneadd source diagnostic and AOT export. CPU plan by default.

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

from prepare_lp_sw32_overlay import sha,save
from prepare_lp_oneadd_source_overlay import validate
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
    parent_gate=json.loads(a.sw32_smoke.read_text())
    assert parent_gate['status']=='PASS_SW32_CORRECTNESS_SAME_QUANTIZED_INPUTS'
    assert parent_gate['overlay_manifest_sha256']==m['sw32_parent_manifest_sha256']
    parent_rows=[r for r in parent_gate['runs'] if r['arm']=='sw32' and r['sequence']==a.sequence]
    assert len(parent_rows)==1
    prior_path=Path(parent_rows[0]['worker_json']);assert sha(prior_path.read_bytes())==parent_rows[0]['worker_sha256']
    prior=json.loads(prior_path.read_text());assert prior['status']=='PASS_SOURCE_ARM_SMOKE_AOT_EXPORTED'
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
        assert rec['inputs']==prior['inputs'] and rec['operand_layout']==prior['operand_layout']
        rec['sw32_parent_smoke']=dict(path=str(a.sw32_smoke),sha256=sha(a.sw32_smoke.read_bytes()),worker_sha256=sha(prior_path.read_bytes()))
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
        if a.arm=='matched_sw32_native':
            assert rec['cubin_sha256']==prior['cubin_sha256'] and rec['output']==prior['output'], 'Matched source control must retain prior complete SW32 cubin and output'
        assert any(k.startswith('UTCQMMA') for k in counts) and any(k.startswith('MUFU') for k in counts)
        if a.arm in ('matched_sw32_native','oneadd_keep_loads'):assert red==0 and any(k.startswith('FMNMX') for k in counts), 'Software max and no LD.RED required'
        module=cute.runtime.load_module(str(obj),enable_tvm_ffi=True);cache.cache[key]=getattr(module,'lp_forward')
        roundtrip=fn();torch.cuda.synchronize();rec['AOT_roundtrip_bitwise_equal']=bool(torch.equal(out,roundtrip));assert rec['AOT_roundtrip_bitwise_equal']
        cache.cache[key]=compiled
        ref=bench.reference(torch,*original,chunk=128)
        rec['against_original_bf16_FP32_golden']=bench.quality(torch,out,ref)
        if a.arm=='matched_sw32_native':assert rec['against_original_bf16_FP32_golden']['pass']
        raw=out.detach().contiguous().view(torch.uint8).reshape(-1)
        with (a.out_dir/'output.bf16').open('wb') as f:
            for first in range(0,raw.numel(),4*1024*1024):f.write(raw[first:first+4*1024*1024].cpu().numpy().tobytes())
        assert sha((a.out_dir/'output.bf16').read_bytes())==rec['output']['sha256']
        rec.update(status='PASS_ONEADD_SOURCE_DIAGNOSTIC_AOT_EXPORTED',actual_loaded_NCU_identity_pending=True,
            performance_claim=False,interpretation='oneadd intentionally changes FA math; finite/repeat and exported compiled artifact are diagnostic only. New NCU actual-loaded identity, O policies, counters and timings remain separate gates.')
        save(a.out_dir/'worker.json',rec)
    except BaseException as error:rec.update(status='STOPPED_RETAINED_ARTIFACTS',error=repr(error));raise
    finally:save(a.out_dir/'status.json',rec)

def compare_cpu(hw,sw):
    import numpy as np
    a=json.loads((hw/'worker.json').read_text());b=json.loads((sw/'worker.json').read_text())
    assert a['status']==b['status']=='PASS_ONEADD_SOURCE_DIAGNOSTIC_AOT_EXPORTED'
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
        max_abs=maxabs,relative_l2=(squares/max(signal,1e-300))**.5,matched_sw32_cubin_sha256=a['cubin_sha256'],oneadd_cubin_sha256=b['cubin_sha256'],
        matched_sw32_LDRED=a['LDRED_static'],oneadd_LDRED=b['LDRED_static'],matched_sw32_golden=a['against_original_bf16_FP32_golden'],oneadd_golden=b['against_original_bf16_FP32_golden'])
    assert row['bitwise_equal']==(different==0)
    return row

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',action='store_true');p.add_argument('--worker',action='store_true')
    p.add_argument('--sw32-smoke',type=Path,required=True)
    p.add_argument('--repo',type=Path,default=REPO);p.add_argument('--overlay',type=Path,default=P/'lp_oneadd_source_overlay_v1')
    p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--arm',choices=('matched_sw32_native','oneadd_keep_loads'),default='oneadd_keep_loads')
    p.add_argument('--sequence',type=int,choices=(8193,),default=8193);p.add_argument('--sequences',type=int,nargs='+',default=[8193])
    p.add_argument('--cuobjdump',default='/usr/local/cuda/bin/cuobjdump');p.add_argument('--gap-timeout',type=float,default=60);p.add_argument('--timeout',type=float,default=1800)
    a=p.parse_args();assert set(a.sequences)=={8193} and len(a.sequences)==len(set(a.sequences))
    if not a.run and not a.worker:
        print(json.dumps(dict(status='PLAN_ONLY_NO_GPU',arms=['matched_sw32_native','oneadd_keep_loads'],sequences=a.sequences,b=1,h=40,d=128,per_arm='three attention calls, FP32 golden; independent process and AOT export',clock_changes=False,old_gates_reused=False,performance=False),indent=2));return
    assert sys.platform.startswith('linux')
    if a.worker:worker(a);return
    assert not a.out_dir.exists();validate(a.overlay);a.out_dir.mkdir(parents=True)
    from run_own_h40_opportunistic import monitored,OLD
    sys.path.insert(0,str(OLD))
    rec=dict(status='STARTING',driver_sha256=sha(Path(__file__).read_bytes()),overlay_manifest_sha256=sha((a.overlay/'manifest.json').read_bytes()),rows=[],runs=[],whole_exclusive_window=False)
    save(a.out_dir/'status.json',rec)
    try:
        for q in a.sequences:
            for arm in ('matched_sw32_native','oneadd_keep_loads'):
                output=a.out_dir/f'q{q}_{arm}'
                command=[sys.executable,str(Path(__file__).resolve()),'--worker','--repo',str(a.repo),'--overlay',str(a.overlay.resolve()),'--arm',arm,'--sequence',str(q),'--out-dir',str(output.resolve()),'--cuobjdump',a.cuobjdump,'--sw32-smoke',str(a.sw32_smoke.resolve())]
                log,assessment=monitored(command,a.out_dir/f'q{q}_{arm}_monitor',dict(os.environ),a.gap_timeout,a.timeout)
                rec['runs'].append(dict(sequence=q,arm=arm,worker_json=str(output/'worker.json'),worker_sha256=sha((output/'worker.json').read_bytes()),log=str(log),log_sha256=sha(log.read_bytes()),assessment=assessment));save(a.out_dir/'status.json',rec)
            row=compare_cpu(a.out_dir/f'q{q}_matched_sw32_native',a.out_dir/f'q{q}_oneadd_keep_loads');rec['rows'].append(row);save(a.out_dir/'status.json',rec)
            # This arm intentionally changes the math. Finite/repeat/identity
            # and same inputs are gates; FA equality is recorded, not required.
            native=json.loads((a.out_dir/f'q{q}_matched_sw32_native/worker.json').read_text())
            diag=json.loads((a.out_dir/f'q{q}_oneadd_keep_loads/worker.json').read_text())
            assert native['opcode_counts'].get('LDTM.x32',0)==diag['opcode_counts'].get('LDTM.x32',0)>=8
            assert native['opcode_counts'].get('UTCQMMA',0)==diag['opcode_counts'].get('UTCQMMA',0)>0
            assert diag['opcode_counts'].get('MUFU.EX2',0)<native['opcode_counts'].get('MUFU.EX2',0)
            assert sum(diag['opcode_counts'].get(k,0) for k in ('FADD','FADD32I'))>=128, '128 scalar per-score additions must survive'
            rec['rows'][-1]['static_structure_checks_pass']=True
            save(a.out_dir/'status.json',rec)
        rec.update(status='PASS_ONEADD_SOURCE_DIAGNOSTIC_SAME_QUANTIZED_INPUTS',correct_FA_claim=False,
            NCU_loaded_identity_pending=True,performance_ready=False)
        save(a.out_dir/'smoke.json',rec);print(json.dumps(rec,indent=2))
    except BaseException as error:rec.update(status='STOPPED_RETAINED_ARTIFACTS',error=repr(error));raise
    finally:save(a.out_dir/'status.json',rec)

if __name__=='__main__':main()
