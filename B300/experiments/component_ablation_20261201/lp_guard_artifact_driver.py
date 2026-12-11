"""Independent LP broadcast-B1 AOT export and two-guard artifact preparation.

Default plan only. --run is scheduled by root: one ordinary baseline forward,
CPU TVM-FFI AOT export/patch, then one unmodified AOT forward for roundtrip.
No upstream edits, cache-directory edits, KEEP override, or clock change.
"""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from extract_lp_ncu_cubin import extract
from prepare_recompiled_corr_policy import sha,write_json

P=Path(__file__).resolve().parent
REPO=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',action='store_true');p.add_argument('--repo',type=Path,default=REPO)
    p.add_argument('--sequence',type=int,choices=(8193,170100,510300),default=8193)
    p.add_argument('--out-dir',type=Path,required=True)
    p.add_argument('--ncu-report',type=Path,default=P/'lp_ncu_broadcast_170100_v2/capture.ncu-rep')
    p.add_argument('--ncu-sass',type=Path,default=P/'lp_ncu_broadcast_170100_v2/kernel_sass.txt')
    p.add_argument('--cuobjdump',default='/usr/local/cuda/bin/cuobjdump')
    a=p.parse_args()
    if not a.run:
        print(json.dumps(dict(status='PLAN_ONLY_NO_GPU',h=40,b=1,d=128,sequence=a.sequence,
            forwards=2,export_api='compiled.export_to_c(..., function_name=lp_forward)',
            load_api='cute.runtime.load_module(...,enable_tvm_ffi=True)',
            original_loaded_cubin_exact_match_required=True,NCU_invoked=False,upstream_edits=False,
            environment_overrides=False,outputs=['original.o','baseline.cubin','policies/native.o','policies/skip.o','policies/execute.o']),indent=2));return
    assert sys.platform.startswith('linux') and not a.out_dir.exists()
    assert not any(k.startswith(('CUTE_','CUTLASS_','LP_FA4','FLASH_ATTENTION','FA_')) for k in os.environ), 'Use the original baseline environment; record any intentional new environment separately'
    out=a.out_dir.resolve();out.mkdir(parents=True)
    driver=a.repo/'comparison_b300/bench_lpfa4.py'
    spec=importlib.util.spec_from_file_location('lp_original_bench_for_guard_export',driver)
    bench=importlib.util.module_from_spec(spec);spec.loader.exec_module(bench)
    options=argparse.Namespace(repo=a.repo,heads=40,seed=0,distribution='normal')
    record=dict(status='STARTING_INDEPENDENT_EXPORT_EXPERIMENT',experimental_driver_sha256=sha(Path(__file__).read_bytes()),
        original_driver_sha256=sha(driver.read_bytes()),baseline_metadata=bench.metadata(options),
        b=1,h=40,d=128,sequence=a.sequence,baseline_arm='mxfp8_broadcast_b1',
        original_accuracy_gate_rewritten=False,created_unix=time.time(),GPU_forwards_expected=2)
    write_json(out/'status.json',record)
    cache=None;key=None;compiled=None;modules=[]
    try:
        # Imports and CUDA work occur only after root's explicit --run.
        import torch
        import cutlass.cute as cute
        import lp_fa4.cute.interface as interface
        torch.set_grad_enabled(False);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False
        torch.cuda.set_device(0)
        record['installed_sources']=bench.installed_sources()
        root=Path(interface.__file__).parent
        record['all_cute_sources_sha256']={f.name:sha(f.read_bytes()) for f in sorted(root.glob('*.py'))}
        original,meta,operands=bench.prepare(torch,options,a.sequence)
        fn=bench.callable_for('mxfp8_broadcast_b1',original,meta,operands)
        cache=interface._flash_attn_fwd.compile_cache
        assert hasattr(cache,'cache') and not cache.cache, 'Independent fresh process expected; do not alter existing compile cache'
        baseline=fn().clone();torch.cuda.synchronize()
        assert bool(torch.isfinite(baseline).all())
        assert len(cache.cache)==1
        key,compiled=next(iter(cache.cache.items()))
        assert hasattr(compiled,'export_to_c'), 'Need the compiled TVM-FFI object, not a preloaded function'
        obj=out/'original.o';compiled.export_to_c(object_file_path=str(obj),function_name='lp_forward')
        native_cubin,extraction=extract(a.ncu_report.read_bytes())
        (out/'baseline.cubin').write_bytes(native_cubin)
        write_json(out/'ncu_extraction.json',dict(extraction,cubin_sha256=sha(native_cubin),ncu_report_sha256=sha(a.ncu_report.read_bytes())))
        embedded=obj.read_bytes().count(native_cubin)
        record.update(compiled_object_type=type(compiled).__module__+'.'+type(compiled).__name__,
            cache_key_repr=repr(key),original_host_object_sha256=sha(obj.read_bytes()),
            baseline_cubin_sha256=sha(native_cubin),original_cubin_occurrences_in_host_object=embedded)
        write_json(out/'status.json',record)
        assert embedded==1, 'Exported host object does not contain the complete exact NCU baseline cubin once; preserve files for CPU comparison'
        subprocess.run([sys.executable,str(P/'prepare_lp_correction_patch.py'),'--ncu-sass',str(a.ncu_sass),
            '--cubin',str(out/'baseline.cubin'),'--ncu-report',str(a.ncu_report),'--host-object',str(obj),
            '--out-dir',str(out/'policies'),'--cuobjdump',a.cuobjdump,'--write'],check=True)
        # Exact public route already used by LP's persistent cache. Change only
        # the in-memory dict entry, avoiding JITPersistentCache.__setitem__.
        module=cute.runtime.load_module(str(out/'policies/native.o'),enable_tvm_ffi=True);modules.append(module)
        cache.cache[key]=getattr(module,'lp_forward')
        roundtrip=fn();torch.cuda.synchronize()
        assert tuple(roundtrip.shape)==tuple(baseline.shape) and roundtrip.dtype==baseline.dtype
        assert bool(torch.isfinite(roundtrip).all()) and bool(torch.equal(roundtrip,baseline)), 'Unmodified AOT roundtrip changed output'
        cache.cache[key]=compiled
        record.update(status='EXACT_LOADED_BASELINE_EXPORTED_AND_TWO_GUARDS_PATCHED',
            unmodified_AOT_roundtrip_bitwise_equal=True,output_shape=list(baseline.shape),output_dtype=str(baseline.dtype),
            patch_manifest=str(out/'policies/patch_manifest.json'),patch_manifest_sha256=sha((out/'policies/patch_manifest.json').read_bytes()),
            patched_skip_execute_runtime_validated=False,
            interpretation='Two device guard-byte artifacts prepared with unchanged host metadata; only original AOT runtime was tested. Patched policies need their own subsequent correctness/loaded-module/performance gates.')
        write_json(out/'export.complete.json',record)
        print(json.dumps(dict(status=record['status'],out=str(out),sequence=a.sequence,patch_manifest=record['patch_manifest']),indent=2),flush=True)
    except BaseException as error:
        record.update(status='STOPPED_RETAINED_ARTIFACTS',error=repr(error));raise
    finally:
        if cache is not None and key is not None and compiled is not None:cache.cache[key]=compiled
        write_json(out/'status.json',record)


if __name__=='__main__':main()
