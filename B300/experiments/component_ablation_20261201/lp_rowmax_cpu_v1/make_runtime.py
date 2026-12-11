"""Derive the previously verified capture harness; no GPU launches."""
from pathlib import Path
import ast,json,hashlib
H=Path(__file__).resolve().parent;P=H.parent;OLD=P/'lp_score_register_common_v1'
def once(s,a,b):
    assert s.count(a)==1,(a[:100],s.count(a));return s.replace(a,b)
files={}
s=(OLD/'worker.py').read_text().replace('SCORE_REGISTER','ROWMAX').replace('PASS_COMMON_MODE_AND_O_PATCHES_CPU','PASS_ROWMAX_BINARY_MATRIX_CPU')
s=s.replace('two exact mode-immediate variants of one compiled source','exact binary max variants of the unchanged native compiled source')
s=once(s,'raw_output=fn();','raw_output=fn().clone();')
old="""            if a.arm=='reload' and a.sequence==8193 and a.seed==0:
                parent=json.loads((P/'lp_source_guard_artifacts_v1/manifest.json').read_text());old=json.loads(Path(parent['parents']['oneadd_keep_loads']['worker_json']).read_text())
                r['matches_parent_oneadd_digest']=r['output_digest']==old['output'];assert r['matches_parent_oneadd_digest']
"""
s=once(s,old,"""            delta=output.float()-raw_output.float()
            r['against_native_same_quantized_input']=dict(max_abs=float(delta.abs().max()),rmse=float(delta.square().mean().sqrt()),bitwise_equal=bool(torch.equal(output,raw_output)))
""")
s=once(s,'        loaded={}\n',"""        # Every diagnostic arm must match the common max_keep output on this input.
        if a.arm=='max_keep':r['same_common_control']=True
        else:
            phase='smoke' if a.phase in ('smoke','identity') else 'perf'
            suffix='_seed13' if a.seed else ''
            ref=H/f'{phase}_max_keep_{a.policy}_{a.sequence}{suffix}_v1/worker'
            rr=json.loads((ref/'run.json').read_text());assert rr['finite'] and rr['repeat_bitwise_equal']
            assert rr['source_manifest_sha256']==r['source_manifest_sha256'] and rr['worker_sha256']==sha(__file__)
            assert rr['shape']==r['shape'] and rr['seed']==a.seed and rr['policy']==a.policy
            assert sha(ref/'selected.o')==rr['selected_object_sha256']
            reference_module=cute.runtime.load_module(str(ref/'selected.o'),enable_tvm_ffi=True)
            selected_fn=cache.cache[key];cache.cache[key]=getattr(reference_module,'lp_forward')
            try:reference=fn().clone();torch.cuda.synchronize()
            finally:cache.cache[key]=selected_fn
            r['same_common_control']=bool(torch.equal(output,reference));assert r['same_common_control']
            r['common_control_record_sha256']=sha(ref/'run.json')
        loaded={}
""")
files['worker.py']=s
for name in ('run.py','suite.py','review_observation.py','resident_gap.py'):
    s=(OLD/name).read_text().replace('SCORE_REGISTER','ROWMAX')
    s=s.replace("('reload','resident')","('max_keep','scalar_off','plain_load')")
    files[name]=s
for name,s in files.items():
    ast.parse(s);f=H/name;assert not f.exists();f.write_text(s,encoding='utf-8',newline='\n')
(H/'runtime_builder.json').write_text(json.dumps(dict(status='CPU_RUNTIME_GENERATED',builder_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),files={n:hashlib.sha256((H/n).read_bytes()).hexdigest() for n in files}),indent=2)+'\n')
