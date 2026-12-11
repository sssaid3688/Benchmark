"""Independent score-bypass smoke/AOT export; GPU only under explicit --run."""
import argparse
from collections import Counter
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys

HERE=Path(__file__).resolve().parent
P=HERE.parent
sys.path.insert(0,str(P))
from prepare_overlay import validate,ARMS
from prepare_lp_sw32_overlay import sha,save
from extract_lp_ncu_cubin import extract
from prepare_recompiled_corr_policy import parse_sections,encode,opcode
from run_lp_oneadd_source_smoke import tensor_hash

REPO=Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')
PARENT_CUBIN='bb8909ceaf8a8d629af6d08d825f2f93e3d84f637b97c8e901197fcd3494efad'

def loop_structure(sass):
    sections=parse_sections(sass);assert len(sections)==1
    name,xs=next(iter(sections.items()));loops=[]
    for end in xs:
        # Uniform loop backedges only: ordinary BRA also includes distant
        # out-of-line wait returns, which are not lexical program loops.
        if opcode(end)!='BRA.U':continue
        m=re.search(r'0x([0-9a-f]+)$',end['asm'])
        if not m:continue
        start=int(m[1],16)
        if start>=end['pc']:continue
        region=[x for x in xs if start<=x['pc']<=end['pc']]
        ops=Counter(opcode(x) for x in region)
        if ops['STTM.x8']==4 and ops['UTCQMMA']==0:
            adds=[x for x in region if opcode(x) in ('FADD','FADD32I')]
            loops.append(dict(start_pc=start,backedge_pc=end['pc'],opcode_counts=dict(ops),
                scalar_add_count=len(adds),scalar_add_immediates_one=sum(bool(re.search(r', (?:1|1\.0)$',x['asm'])) for x in adds),
                score_LDTM_x32=ops['LDTM.x32'],FP8_pack=ops['F2FP.SATFINITE.E4M3.F32.PACK_AB_MERGE_C'],
                P_STTM_x8=ops['STTM.x8'],SYNCS_TRYWAIT=sum(v for k,v in ops.items() if 'SYNCS.PHASECHK' in k),
                BAR_ARV=ops['BAR.ARV'],region=region))
    return dict(function=name,function_sha256=sha(encode(xs)),softmax_loop_candidates=loops,
                full_opcode_counts=dict(Counter(opcode(x) for x in xs)))

def worker(a):
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    m=validate(a.overlay);root=(a.overlay/a.arm).resolve()
    assert not any(k.startswith(('LP_FA4','FLASH_ATTENTION','FA_','CUTE_','CUTLASS_')) for k in os.environ)
    assert not any(k=='lp_fa4' or k.startswith('lp_fa4.') for k in sys.modules)
    sys.dont_write_bytecode=True;sys.path.insert(0,str(root))
    spec=importlib.util.spec_from_file_location('lp_bypass_original_bench',a.repo/'comparison_b300/bench_lpfa4.py')
    bench=importlib.util.module_from_spec(spec);spec.loader.exec_module(bench)
    options=argparse.Namespace(repo=a.repo,heads=40,seed=0,distribution='normal')
    gate=json.loads(a.oneadd_smoke.read_text())
    assert gate['status']=='PASS_ONEADD_SOURCE_DIAGNOSTIC_SAME_QUANTIZED_INPUTS'
    assert gate['overlay_manifest_sha256']==m['oneadd_parent_manifest_sha256']
    prior_rows=[r for r in gate['runs'] if r['arm']=='oneadd_keep_loads' and r['sequence']==8193]
    assert len(prior_rows)==1
    prior_path=Path(prior_rows[0]['worker_json']);assert sha(prior_path.read_bytes())==prior_rows[0]['worker_sha256']
    prior=json.loads(prior_path.read_text());assert prior['status']=='PASS_ONEADD_SOURCE_DIAGNOSTIC_AOT_EXPORTED'
    assert prior['cubin_sha256']==PARENT_CUBIN
    rec=dict(status='STARTING',arm=a.arm,shape=[1,40,8193,128],driver_sha256=sha(Path(__file__).read_bytes()),
        manifest_sha256=sha((a.overlay/'manifest.json').read_bytes()),metadata=bench.metadata(options),
        parent_gate_sha256=sha(a.oneadd_smoke.read_bytes()),parent_worker_sha256=sha(prior_path.read_bytes()),
        correct_FA_claim=False,performance_ready=False,actual_loaded_NCU_identity_pending=True,globaltimer=False)
    save(a.out_dir/'status.json',rec)
    try:
        import torch
        import cutlass.cute as cute
        import lp_fa4.cute.interface as interface
        import lp_fa4.cute.cache_utils as cache_utils
        assert cache_utils.CUTE_DSL_CACHE_ENABLED is False
        loaded={n:Path(mod.__file__).resolve() for n,mod in sys.modules.items() if n.startswith('lp_fa4') and getattr(mod,'__file__',None)}
        for name,f in loaded.items():
            assert f.is_relative_to(root),(name,str(f))
            relative=f.relative_to(root/'lp_fa4').as_posix();assert sha(f.read_bytes())==m['arms'][a.arm]['files'][relative]
        rec['loaded_sources']={n:dict(path=str(f),sha256=sha(f.read_bytes())) for n,f in loaded.items()}
        torch.set_grad_enabled(False);torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False
        torch.cuda.set_device(0)
        original,meta,operands=bench.prepare(torch,options,8193)
        rec['inputs']={n:tensor_hash(torch,t) for n,t in zip(('Q_bf16','K_bf16','V_bf16'),original)}
        for n,operand,orientation in zip(('Q','K','V'),operands,('hdim','hdim','seq')):
            for attr in (orientation,orientation+'_scale'):rec['inputs'][n+'_'+attr]=tensor_hash(torch,getattr(operand,attr))
        rec['operand_layout']=bench.operand_layout(operands)
        assert rec['inputs']==prior['inputs'] and rec['operand_layout']==prior['operand_layout']
        cache=interface._flash_attn_fwd.compile_cache;assert not cache.cache
        fn=bench.callable_for('mxfp8_broadcast_b1',original,meta,operands)
        out=fn().clone();torch.cuda.synchronize();repeat=fn();torch.cuda.synchronize()
        rec.update(finite=bool(torch.isfinite(out).all()),repeat_bitwise_equal=bool(torch.equal(out,repeat)),
                   output=tensor_hash(torch,out),output_shape=list(out.shape),output_dtype=str(out.dtype))
        assert rec['finite'] and rec['repeat_bitwise_equal'] and tuple(out.shape)==tuple(original[0].shape)
        assert len(cache.cache)==1;key,compiled=next(iter(cache.cache.items()))
        obj=a.out_dir/'compiled.o';compiled.export_to_c(object_file_path=str(obj),function_name='lp_forward')
        cubin,extraction=extract(obj.read_bytes());(a.out_dir/'compiled.cubin').write_bytes(cubin)
        sass=subprocess.check_output([a.cuobjdump,'--dump-sass',str(a.out_dir/'compiled.cubin')],text=True)
        (a.out_dir/'compiled.sass').write_text(sass)
        resource=subprocess.check_output([a.cuobjdump,'--dump-resource-usage',str(a.out_dir/'compiled.cubin')],text=True)
        (a.out_dir/'resources.txt').write_text(resource)
        structure=loop_structure(sass);save(a.out_dir/'structure.json',structure)
        rec.update(cubin_sha256=sha(cubin),host_sha256=sha(obj.read_bytes()),extraction=extraction,
                   function_sha256=structure['function_sha256'],opcode_counts=structure['full_opcode_counts'],resources=resource,
                   structure_sha256=sha((a.out_dir/'structure.json').read_bytes()))
        assert rec['opcode_counts'].get('UTCQMMA',0)>0
        assert sum(v for k,v in rec['opcode_counts'].items() if k.startswith('LDTM') and '.STAT' in k)==0
        if a.arm=='oneadd_keep_loads':
            assert rec['cubin_sha256']==prior['cubin_sha256'] and rec['output']==prior['output']
        module=cute.runtime.load_module(str(obj),enable_tvm_ffi=True)
        cache.cache[key]=getattr(module,'lp_forward')
        roundtrip=fn();torch.cuda.synchronize();rec['AOT_roundtrip_bitwise_equal']=bool(torch.equal(out,roundtrip))
        assert rec['AOT_roundtrip_bitwise_equal'];cache.cache[key]=compiled
        ref=bench.reference(torch,*original,chunk=128)
        rec['against_original_bf16_FP32_golden']=bench.quality(torch,out,ref)
        rec.update(status='PASS_BYPASS_SOURCE_DIAGNOSTIC_AOT_EXPORTED',
                   interpretation='Finite/repeat/AOT gate only; both arms intentionally change FA math. Compiled static/dynamic work comparison remains required.')
        save(a.out_dir/'worker.json',rec)
    except BaseException as error:rec.update(status='STOPPED_RETAINED_ARTIFACTS',error=repr(error));raise
    finally:save(a.out_dir/'status.json',rec)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--run',action='store_true');ap.add_argument('--worker',action='store_true')
    ap.add_argument('--repo',type=Path,default=REPO);ap.add_argument('--overlay',type=Path,default=HERE/'overlay_v1')
    ap.add_argument('--oneadd-smoke',type=Path,default=P/'lp_oneadd_source_smoke_q8193_v1/smoke.json')
    ap.add_argument('--out-dir',type=Path,required=True);ap.add_argument('--arm',choices=ARMS,default=ARMS[1])
    ap.add_argument('--cuobjdump',default='/usr/local/cuda/bin/cuobjdump')
    ap.add_argument('--gap-timeout',type=float,default=60);ap.add_argument('--timeout',type=float,default=1200)
    a=ap.parse_args()
    if not a.run and not a.worker:
        print(json.dumps(dict(status='PLAN_NO_GPU',shape=[1,40,8193,128],arms=ARMS,
            first_KV_unchanged=True,source_zero_initialized=True,arithmetic_retention_runtime_pending=True,
            original_FA_accuracy_not_claimed=True,performance_ready=False,clock_changes=False),indent=2));return
    assert sys.platform.startswith('linux')
    if a.worker:worker(a);return
    assert not a.out_dir.exists();validate(a.overlay);a.out_dir.mkdir(parents=True)
    from run_own_h40_opportunistic import monitored,OLD
    sys.path.insert(0,str(OLD))
    record=dict(status='STARTING',driver_sha256=sha(Path(__file__).read_bytes()),
                overlay_manifest_sha256=sha((a.overlay/'manifest.json').read_bytes()),runs=[],correct_FA_claim=False,performance_ready=False)
    save(a.out_dir/'status.json',record)
    try:
        for arm in ARMS:
            out=a.out_dir/arm
            cmd=[str(a.repo/'.venv-cu13/bin/python'),'-u',str(Path(__file__).resolve()),'--worker',
                 '--repo',str(a.repo),'--overlay',str(a.overlay.resolve()),'--arm',arm,'--out-dir',str(out.resolve()),
                 '--oneadd-smoke',str(a.oneadd_smoke.resolve()),'--cuobjdump',a.cuobjdump]
            env=dict(os.environ);env.pop('PYTHONPATH',None)
            log,assessment=monitored(cmd,a.out_dir/(arm+'_monitor'),env,a.gap_timeout,a.timeout)
            result=json.loads((out/'worker.json').read_text());assert result['status']=='PASS_BYPASS_SOURCE_DIAGNOSTIC_AOT_EXPORTED'
            record['runs'].append(dict(arm=arm,worker_json=str(out/'worker.json'),worker_sha256=sha((out/'worker.json').read_bytes()),
                                       log=str(log),log_sha256=sha(log.read_bytes()),assessment=assessment))
            save(a.out_dir/'status.json',record)
        control=json.loads((a.out_dir/ARMS[0]/'worker.json').read_text())
        changed=json.loads((a.out_dir/ARMS[1]/'worker.json').read_text())
        assert control['inputs']==changed['inputs'] and control['operand_layout']==changed['operand_layout']
        old=json.loads((a.out_dir/ARMS[0]/'structure.json').read_text())
        new=json.loads((a.out_dir/ARMS[1]/'structure.json').read_text())
        oldloops=old['softmax_loop_candidates'];newloops=new['softmax_loop_candidates']
        assert len(oldloops)==1 and oldloops[0]['scalar_add_count']==128 and oldloops[0]['score_LDTM_x32']==4
        candidate=newloops[0] if len(newloops)==1 else None
        strict=bool(candidate and candidate['scalar_add_count']==128 and candidate['scalar_add_immediates_one']==128
            and candidate['score_LDTM_x32']==0 and candidate['FP8_pack']==64 and candidate['P_STTM_x8']==4
            and candidate['SYNCS_TRYWAIT']==oldloops[0]['SYNCS_TRYWAIT'] and candidate['BAR_ARV']==oldloops[0]['BAR_ARV']
            and new['full_opcode_counts'].get('LDTM.x32',0)==old['full_opcode_counts'].get('LDTM.x32',0)-4
            and new['full_opcode_counts'].get('UTCQMMA',0)==old['full_opcode_counts'].get('UTCQMMA',0))
        record.update(status='PASS_BYPASS_SOURCE_DIAGNOSTIC_SAME_QUANTIZED_INPUTS',same_inputs=True,
            strict_static_add_pack_shape_retained=strict,
            interpretation=('Candidate retains static add/pack counts; needs fresh per-score DFA and actual-loaded dynamic MMA/TMEM verification.' if strict else
                            'Broader constant-score diagnostic: strict add/pack/sync preservation not established. Do not describe as pure score-load ablation.'),
            control_softmax_loop=oldloops[0],bypass_softmax_loop=candidate,
            correct_FA_claim=False,performance_ready=False,NCU_dynamic_QK_PV_and_TMEM_checks_pending=True)
        save(a.out_dir/'smoke.json',record)
        print(json.dumps({k:record[k] for k in ['status','strict_static_add_pack_shape_retained','interpretation']},indent=2))
    except BaseException as error:record.update(status='STOPPED_RETAINED_ARTIFACTS',error=repr(error));raise
    finally:save(a.out_dir/'status.json',record)

if __name__=='__main__':main()
