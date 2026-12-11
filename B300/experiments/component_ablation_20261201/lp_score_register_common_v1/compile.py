"""Observed-gap bounded compilation capture; not a performance measurement."""
import argparse,importlib.util,json,os,subprocess,sys
from collections import Counter
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent;sys.path.insert(0,str(P))
from prepare import validate,sha,save
from resident_gap import monitored
from extract_lp_ncu_cubin import extract
from prepare_recompiled_corr_policy import parse_sections,opcode
REPO=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')
p=argparse.ArgumentParser();p.add_argument('--run',action='store_true');p.add_argument('--worker',action='store_true');p.add_argument('--out-dir',type=Path,required=True);a=p.parse_args()
if not(a.run or a.worker):print(vars(a));raise SystemExit
if a.worker:
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True);m=validate(H/'overlay_v1')
    root=H/'overlay_v1';sys.path.insert(0,str(root));sys.dont_write_bytecode=True
    spec=importlib.util.spec_from_file_location('score_common_bench',REPO/'comparison_b300/bench_lpfa4.py');bench=importlib.util.module_from_spec(spec);spec.loader.exec_module(bench)
    import torch
    import lp_fa4.cute.interface as interface
    import lp_fa4.cute.cache_utils as cache_utils
    assert not cache_utils.CUTE_DSL_CACHE_ENABLED
    torch.set_grad_enabled(False);torch.cuda.set_device(0)
    options=argparse.Namespace(repo=REPO,heads=40,seed=0,distribution='normal')
    original,meta,operands=bench.prepare(torch,options,8193);fn=bench.callable_for('mxfp8_broadcast_b1',original,meta,operands)
    value=fn();torch.cuda.synchronize();assert len(interface._flash_attn_fwd.compile_cache.cache)==1
    compiled=next(iter(interface._flash_attn_fwd.compile_cache.cache.values()))
    obj=a.out_dir/'compiled.o';compiled.export_to_c(object_file_path=str(obj),function_name='lp_forward')
    raw,details=extract(obj.read_bytes());cp=a.out_dir/'compiled.cubin';cp.write_bytes(raw)
    sass=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-sass',str(cp)],text=True);(a.out_dir/'compiled.sass').write_text(sass)
    resources=subprocess.check_output(['/usr/local/cuda/bin/cuobjdump','--dump-resource-usage',str(cp)],text=True);(a.out_dir/'resources.txt').write_text(resources)
    b=next(iter(parse_sections(sass).values()));counts=Counter(opcode(x) for x in b)
    result=dict(status='COMPILE_CAPTURED_NOT_PERFORMANCE',shape=[1,40,8193,128],finite=bool(torch.isfinite(value).all()),
        cubin_sha256=sha(cp),object_sha256=sha(obj),source_manifest_sha256=sha(root/'manifest.json'),compiler_driver_sha256=sha(__file__),
        opcode_counts=dict(counts),resources=resources,no_spill='STACK:0' in resources and not any(k.startswith(('LDL','STL')) for k in counts),metadata=bench.metadata(options),
        smid_slots=[x for x in b if 'SR_SMID' in x['asm']],extraction=details)
    save(a.out_dir/'result.json',result);print(json.dumps({k:result[k] for k in ('status','cubin_sha256','finite','no_spill','smid_slots')}))
else:
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    env=dict(os.environ)
    for n in ('PYTHONPATH','CUDA_FORCE_PTX_JIT','CUDA_DISABLE_PTX_JIT'):env.pop(n,None)
    cmd=[str(REPO/'.venv-cu13/bin/python'),'-u',str(H/'compile.py'),'--worker','--out-dir',str(a.out_dir/'worker')]
    log,obs=monitored(cmd,a.out_dir/'profile',env,120,600);r=json.loads((a.out_dir/'worker/result.json').read_text())
    r.update(observation=obs,log_sha256=sha(log));save(a.out_dir/'result.json',r);print(json.dumps({k:r[k] for k in ('status','finite','no_spill','smid_slots')}))
