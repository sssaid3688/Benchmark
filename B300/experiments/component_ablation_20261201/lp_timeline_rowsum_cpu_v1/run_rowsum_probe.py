"""Independent matched v2 row-sum diagnostic gate/capture; plan by default.

Never profile globaltimer kernels with NCU. Freeze changes final normalization.
"""
import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import sys

HERE=Path(__file__).resolve().parent
P=HERE.parent
REPO=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')
V2=P/'lp_timeline_probe_cpu_v2'

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def save(path,value):Path(path).write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')
def load(name,path):
    spec=importlib.util.spec_from_file_location(name,path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module);return module

def artifacts(directory):
    path=directory/'manifest.json';m=json.loads(path.read_text())
    assert m['status']=='PASS_CPU_EXACT_V2_ROWSUM_ARTIFACTS_RUNTIME_PENDING'
    variants={(v['sequence'],v['variant'],v['sum_mode']):v for v in m['variants']}
    assert set(variants)=={(s,v,m) for s in [8193,170100,510300] for v in ['off','probe'] for m in ['keep','freeze']}
    for v in variants.values():
        assert Path(v['cubin']).name==v['cubin'] and Path(v['object']).name==v['object']
        assert sha(directory/v['cubin'])==v['cubin_sha256']
        assert sha(directory/v['object'])==v['object_sha256']
        assert v['unchanged_control_fields'] and v['resources_identical'] and v['unchanged_other_bytes']
        assert len(v['target_pcs'])==66
        assert v['opcode_delta']==({'FADD2':-64,'FMUL':-1,'FADD':-1,'NOP':66} if v['sum_mode']=='freeze' else {})
    return m,variants

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--run',action='store_true');ap.add_argument('--check-only',action='store_true')
    ap.add_argument('--mode',choices=['smoke','capture'],default='smoke')
    ap.add_argument('--sequence',type=int,choices=[8193,170100,510300],default=8193)
    ap.add_argument('--variant',choices=['off','probe'],default='probe')
    ap.add_argument('--sum-mode',choices=['keep','freeze'],default='keep')
    ap.add_argument('--samples',type=int,choices=[1,2,3],default=2)
    ap.add_argument('--artifacts',type=Path,default=HERE/'artifacts_v1')
    ap.add_argument('--gate',type=Path,default=HERE/'smoke_v1/result.json')
    ap.add_argument('--out-dir',type=Path,required=True)
    ap.add_argument('--repo',type=Path,default=REPO)
    a=ap.parse_args()
    assert (a.mode=='smoke' and a.sequence==8193) or (a.mode=='capture' and a.sequence in [170100,510300])
    plan=dict(mode=a.mode,shape=[1,40,a.sequence,128],variant=a.variant,sum_mode=a.sum_mode,
              warmup=10 if a.mode=='capture' else 0,samples=a.samples if a.mode=='capture' else 0,
              original_v2_source_unchanged=True,independent_gate=True,NCU_forbidden=True,
              freeze_is_normalization_ablation_not_correct_FA=True,GPU_run=a.run)
    if not a.run and not a.check_only:print(json.dumps(plan,indent=2));return
    manifest,variants=artifacts(a.artifacts)
    oldgatepath=Path(manifest['original_v2_gate']['path'])
    assert sha(oldgatepath)==manifest['original_v2_gate']['sha256']
    oldgate=json.loads(oldgatepath.read_text());assert oldgate['status']=='PASS'
    assert sha(V2/'run_probe.py')==manifest['original_v2_driver_sha256']
    assert sha(V2/'decode_probe.py')==manifest['original_v2_decoder_sha256']
    overlay=V2/'overlay';overlaymanifest=json.loads((overlay/'manifest.json').read_text())
    for name,value in overlaymanifest['patched_sha256'].items():assert sha(overlay/'lp_fa4/cute'/name)==value
    assert overlaymanifest['patched_sha256']==oldgate['identity']['overlay_sha256']
    basepath=a.repo/'comparison_b300/bench_lpfa4.py'
    assert sha(basepath)==oldgate['identity']['original_helper_sha256']
    identity=dict(driver_sha256=sha(__file__),manifest_sha256=sha(a.artifacts/'manifest.json'),
                  old_v2_gate_sha256=sha(oldgatepath),original_v2_driver_sha256=sha(V2/'run_probe.py'),
                  decoder_sha256=sha(V2/'decode_probe.py'),overlay_sha256=overlaymanifest['patched_sha256'],
                  helper_sha256=sha(basepath),input=dict(seed=0,distribution='normal',heads=40,dim=128))
    if a.check_only:print(json.dumps(dict(status='PASS_CPU_ARTIFACTS',identity=identity,GPU_launches=0),indent=2));return
    assert sys.platform.startswith('linux')
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    os.environ['CUTE_DSL_KEEP']='ptx,cubin';os.environ['CUTE_DSL_DUMP_DIR']=str(a.out_dir/'jit_artifacts')
    sys.path.insert(0,str(overlay.resolve()));sys.path.insert(0,str(P))
    import torch
    import cutlass.cute as cute
    from lp_fa4.cute import mxfp8_flash_attn_varlen_forward,interface
    from extract_lp_ncu_cubin import extract
    base=load('lp_rowsum_original_helpers',basepath)
    v2=load('lp_rowsum_v2_helpers',V2/'run_probe.py')
    decoder=load('lp_rowsum_v2_decoder',V2/'decode_probe.py')
    identity['packages']={n:importlib.metadata.version(n) for n in base.PACKAGES}
    identity['source_paths']=base.installed_sources()
    assert identity['packages']==oldgate['identity']['packages']
    assert identity['source_paths']==oldgate['identity']['source_paths']
    torch.set_grad_enabled(False);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False
    a.heads,a.seed,a.distribution=40,0,'normal'
    record=dict(status='STARTED',identity=identity,plan=plan,rows=[],
                interpretation='Only keep retains FA normalization; freeze is a diagnostic. No NCU identity claim.',
                actual_loaded_SASS_profiled=False)
    save(a.out_dir/'result.json',record)
    if a.mode=='capture':
        gate=json.loads(a.gate.read_text())
        assert gate['status']=='PASS_INDEPENDENT_ROWSUM_PROBE_SMOKE' and gate['identity']==identity
        assert len(gate['rows'])==4 and all(r['pass'] for r in gate['rows'])
        assert gate['keep_off_probe_equal'] and gate['freeze_off_probe_equal']
        record['gate']=dict(path=str(a.gate),sha256=sha(a.gate))
    original,meta,operands=base.prepare(torch,a,a.sequence)
    probe=torch.zeros(80,dtype=torch.int64,device='cuda')
    cache=interface._flash_attn_fwd.compile_cache.cache
    assert not cache
    owners=[]
    def fn(enabled):
        return mxfp8_flash_attn_varlen_forward(*operands,meta,meta,broadcast_q=True,return_lse=False,
                                              probe_tensor=probe,probe_enabled=enabled)[0]
    def setup(variant):
        enabled=variant=='probe';before=set(cache)
        baseline=fn(enabled).clone();torch.cuda.synchronize()
        keys=set(cache)-before;assert len(keys)==1;key=next(iter(keys));compiled=cache[key]
        path=a.out_dir/f's{a.sequence}_{variant}_compiled.o'
        compiled.export_to_c(object_file_path=str(path),function_name='lp_forward')
        host=path.read_bytes();native,evidence=extract(host)
        keep=variants[a.sequence,variant,'keep']
        assert hashlib.sha256(native).hexdigest()==keep['original_cubin_sha256']==keep['cubin_sha256']
        assert host.count(native)==1
        return key,compiled,baseline,host,native
    def install(key,variant,mode,host,native):
        value=variants[a.sequence,variant,mode];selected=(a.artifacts/value['cubin']).read_bytes()
        assert len(selected)==len(native)
        changes=[i for i,(x,y) in enumerate(zip(native,selected)) if x!=y]
        assert changes==value['changed_cubin_bytes']
        start=host.index(native);modified=host[:start]+selected+host[start+len(native):]
        assert [i for i,(x,y) in enumerate(zip(host,modified)) if x!=y]==[start+i for i in changes]
        path=a.out_dir/f's{a.sequence}_{variant}_{mode}_installed.o';path.write_bytes(modified)
        module=cute.runtime.load_module(str(path),enable_tvm_ffi=True);owners.append(module)
        cache[key]=getattr(module,'lp_forward')
        return dict(object=str(path),sha256=sha(path),cubin_sha256=value['cubin_sha256'],
                    full_function_sha256=value['function_sha256'],current_shape_native_cubin_exact=True,
                    all_other_host_bytes_unchanged=True)
    if a.mode=='smoke':
        expected=base.reference(torch,*original,chunk=128)
        outputs={}
        for variant in ['off','probe']:
            key,compiled,baseline,host,native=setup(variant)
            try:
                for mode in ['keep','freeze']:
                    installed=install(key,variant,mode,host,native)
                    probe.zero_();output=fn(variant=='probe').clone();torch.cuda.synchronize()
                    sample=v2.sample_json(probe,a.sequence,variant=='probe');sample['sum_mode']=mode
                    _,validation=decoder.decode(sample)
                    repeat=fn(variant=='probe').clone();torch.cuda.synchronize()
                    finite=bool(torch.isfinite(output).all()) and bool(torch.isfinite(repeat).all())
                    equal=bool(torch.equal(output,baseline));repeated=bool(torch.equal(output,repeat))
                    quality=base.quality(torch,output,expected) if mode=='keep' else None
                    row=dict(variant=variant,sum_mode=mode,finite=finite,repeat_bitwise_equal=repeated,
                             bitwise_equal_to_original=equal,quality=quality,probe_validation=validation,
                             installed=installed,correct_FA_claim=mode=='keep')
                    row['pass']=finite and repeated and validation['pass'] and (mode=='freeze' or (equal and quality['pass']))
                    outputs[variant,mode]=output
                    record['rows'].append(row);save(a.out_dir/f'{variant}_{mode}_probe.json',sample)
                    save(a.out_dir/'result.json',record)
                    print(json.dumps(dict(variant=variant,sum_mode=mode,pass_gate=row['pass'])),flush=True)
            finally:cache[key]=compiled
        record['keep_off_probe_equal']=bool(torch.equal(outputs['off','keep'],outputs['probe','keep']))
        record['freeze_off_probe_equal']=bool(torch.equal(outputs['off','freeze'],outputs['probe','freeze']))
        passed=all(r['pass'] for r in record['rows']) and record['keep_off_probe_equal'] and record['freeze_off_probe_equal']
        record['status']='PASS_INDEPENDENT_ROWSUM_PROBE_SMOKE' if passed else 'FAIL'
    else:
        key,compiled,baseline,host,native=setup(a.variant)
        try:
            installed=install(key,a.variant,a.sum_mode,host,native)
            enabled=a.variant=='probe'
            for _ in range(10):output=fn(enabled)
            torch.cuda.synchronize();assert bool(torch.isfinite(output).all())
            if a.sum_mode=='keep':assert torch.equal(output,baseline)
            probe.zero_();torch.cuda.synchronize()
            cudart=torch.cuda.cudart();cudart.cudaProfilerStart()
            try:
                for _ in range(a.samples):output=fn(enabled)
                torch.cuda.synchronize()
            finally:cudart.cudaProfilerStop()
            finite=bool(torch.isfinite(output).all())
            if a.sum_mode=='keep':assert torch.equal(output,baseline)
            sample=v2.sample_json(probe,a.sequence,enabled);sample['sum_mode']=a.sum_mode
            _,validation=decoder.decode(sample);save(a.out_dir/'probe.json',sample)
            record.update(installed=installed,post_capture_output_finite=finite,probe_validation=validation,
                          captured_calls=a.samples,probe_is_last_launch_only=True,correct_FA_claim=a.sum_mode=='keep',
                          status='PASS' if finite and validation['pass'] else 'FAIL')
        finally:cache[key]=compiled
    save(a.out_dir/'result.json',record)
    print(json.dumps(dict(status=record['status'],out_dir=str(a.out_dir))),flush=True)
    if record['status']=='FAIL':raise RuntimeError('Independent row-sum probe gate failed')

if __name__=='__main__':main()
