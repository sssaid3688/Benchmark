"""CPU-only exact O guards for the broader constant-P score-bypass diagnostic.

Input is a passed source diagnostic smoke with an exact AOT roundtrip. This
does not claim NCU loaded identity; every patched variant requires new runtime
smoke and actual-loaded NCU gates before performance.
"""
import argparse
import json
from pathlib import Path
import subprocess

from prepare_lp_sw32_overlay import sha,save
import importlib.util

def validate(root):
    validator_path=Path(__file__).resolve().parent/'lp_bypass_score_cpu_v1/prepare_overlay.py'
    spec=importlib.util.spec_from_file_location('lp_bypass_v1_overlay_for_guard',validator_path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module.validate(root)
from prepare_lp_correction_patch import parse_sections,encode,controls,audit_guards

P=Path(__file__).resolve().parent
PARENTS=('oneadd_keep_loads','oneadd_zero_bypass_score')

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--smoke',type=Path,default=P/'lp_bypass_score_cpu_v1/smoke_v2/smoke.json')
    p.add_argument('--overlay',type=Path,default=P/'lp_bypass_score_cpu_v1/overlay_v1');p.add_argument('--out-dir',type=Path,default=P/'lp_bypass_guard_artifacts_v1')
    p.add_argument('--write',action='store_true');p.add_argument('--cuobjdump',default='/usr/local/cuda/bin/cuobjdump');a=p.parse_args()
    if not a.write:print(json.dumps(dict(status='PLAN_ONLY_CPU',GPU_launches=0,variants=6,parents=PARENTS,guards='Find both 83-instruction rescale regions and verify inner/outer loop structure; no hardcoded PCs'),indent=2));return
    assert not a.out_dir.exists();source=json.loads(a.smoke.read_text());overlay=validate(a.overlay)
    assert source['status']=='PASS_BYPASS_SOURCE_DIAGNOSTIC_SAME_QUANTIZED_INPUTS'
    assert source['overlay_manifest_sha256']==sha((a.overlay/'manifest.json').read_bytes())
    assert source['driver_sha256']==sha((P/'lp_bypass_score_cpu_v1/run_smoke.py').read_bytes())
    assert source['same_inputs'] and source['strict_static_add_pack_shape_retained'] is False
    assert source['bypass_softmax_loop']['score_LDTM_x32']==0 and source['bypass_softmax_loop']['P_STTM_x8']==4
    assert source['control_softmax_loop']['score_LDTM_x32']==4
    assert {r['arm'] for r in source['runs']}==set(PARENTS) and len(source['runs'])==2
    a.out_dir.mkdir(parents=True)
    m=dict(status='PREPARING_CPU_ONLY',GPU_launches=0,source_smoke=str(a.smoke.resolve()),source_smoke_sha256=sha(a.smoke.read_bytes()),
        source_overlay=str(a.overlay.resolve()),source_overlay_manifest_sha256=sha((a.overlay/'manifest.json').read_bytes()),
        builder_sha256=sha(Path(__file__).read_bytes()),parents={},variants=[],
        runtime_identity_pending=True,broader_constant_P_diagnostic=True,strict_ADD_pack_retained=False,correct_FA_claim=False,identity_basis='CPU audit binds exact source-smoke AOT export; runtime actual-loaded identity is required for each policy, not inherited from the old baseline.')
    save(a.out_dir/'manifest.json',m)
    try:
        for name in PARENTS:
            run=next(r for r in source['runs'] if r['arm']==name);wp=Path(run['worker_json']);assert sha(wp.read_bytes())==run['worker_sha256']
            w=json.loads(wp.read_text());assert w['status']=='PASS_BYPASS_SOURCE_DIAGNOSTIC_AOT_EXPORTED' and w['shape']==[1,40,8193,128] and w['arm']==name
            assert w['finite'] and w['repeat_bitwise_equal'] and w['AOT_roundtrip_bitwise_equal']
            assert w['manifest_sha256']==m['source_overlay_manifest_sha256']
            cubin=wp.parent/'compiled.cubin';raw=cubin.read_bytes();assert sha(raw)==w['cubin_sha256']
            original_text=subprocess.check_output([a.cuobjdump,'--dump-sass',str(cubin)],text=True)
            assert original_text==(wp.parent/'compiled.sass').read_text()
            functions=parse_sections(original_text);assert len(functions)==1
            function,body=next(iter(functions.items()));words=encode(body);assert raw.count(words)==1
            assert w['opcode_counts'].get('UTCQMMA')==48, 'Both QK/PV source MMA paths must retain all 48 static sites; dynamic counter gate remains mandatory'
            checked=audit_guards(body);start=raw.index(words)
            resources=subprocess.check_output([a.cuobjdump,'--dump-resource-usage',str(cubin)])
            (a.out_dir/(name+'.resources.txt')).write_bytes(resources)
            m['parents'][name]=dict(worker_json=str(wp.resolve()),worker_sha256=sha(wp.read_bytes()),cubin=str(cubin.resolve()),sha256=sha(raw),
                loaded_function=function,function_sha256=sha(words),instruction_count=len(body),audit=checked,source_smoke_AOT_roundtrip=True,
                source_package_files=overlay['arms'][name]['files'])
            for policy,nibble in (('native',None),('skip',7),('execute',15)):
                modified=bytearray(raw);expected={fn:[dict(x) for x in xs] for fn,xs in functions.items()};changes=[]
                for guard in checked['guards'] if nibble is not None else []:
                    x=guard['guard'];y=expected[function][x['pc']//16]
                    y['lo']=(x['lo']&~(15<<12))|(nibble<<12)
                    y['asm']=('' if policy=='skip' else '@!PT ')+f"BRA 0x{guard['target_pc']:x}"
                    assert controls(y)==controls(x) and y['hi']==x['hi']
                    offset=start+x['pc'];modified[offset:offset+8]=y['lo'].to_bytes(8,'little')
                    changes.append(dict(stage=guard['stage'],pc=x['pc'],file_offset=offset+1,before=x,after=dict(y)))
                modified=bytes(modified);delta=[i for i,(x,y) in enumerate(zip(raw,modified)) if x!=y]
                assert delta==sorted(x['file_offset'] for x in changes) and len(delta)==(0 if policy=='native' else 2)
                path=a.out_dir/f'{name}_{policy}.cubin';path.write_bytes(modified)
                sass=subprocess.check_output([a.cuobjdump,'--dump-sass',str(path)],text=True)
                (a.out_dir/f'{name}_{policy}.sass').write_text(sass)
                actual=parse_sections(sass);assert actual==expected
                assert subprocess.check_output([a.cuobjdump,'--dump-resource-usage',str(path)])==resources
                m['variants'].append(dict(parent_arm=name,policy=policy,cubin=str(path.resolve()),sha256=sha(modified),changed_bytes=delta,changes=changes,
                    full_function_sha256={fn:sha(encode(xs)) for fn,xs in actual.items()},resources_identical=True,all_non_guard_bytes_identical=True))
                save(a.out_dir/'manifest.json',m)
        m['status']='CPU_BYPASS_GUARDS_EXACT_PATCH_PASS_RUNTIME_PENDING';save(a.out_dir/'manifest.json',m)
        print(json.dumps(dict(status=m['status'],GPU_launches=0,variants=len(m['variants']),
            guards={name:[dict(stage=g['stage'],pc=hex(g['guard_pc']),target=hex(g['target_pc'])) for g in parent['audit']['guards']] for name,parent in m['parents'].items()}),indent=2))
    except BaseException as error:m.update(status='STOPPED_RETAINED_CPU_ARTIFACTS',error=repr(error));save(a.out_dir/'manifest.json',m);raise

if __name__=='__main__':main()
