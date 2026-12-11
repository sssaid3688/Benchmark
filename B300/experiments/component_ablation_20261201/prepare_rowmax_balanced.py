"""Copy immutable max variants; balance validation calls/live output tensors."""
from pathlib import Path
import ast,hashlib,json,shutil
P=Path(__file__).resolve().parent;old=P/'lp_rowmax_cpu_v1';out=P/'lp_rowmax_balanced_v2';out.mkdir(exist_ok=True)
sha=lambda f:hashlib.sha256(f.read_bytes()).hexdigest()
for name in ('overlay_v1','parent','artifacts_v1','provenance'):
    assert not (out/name).exists();shutil.copytree(old/name,out/name)
for name in ('prepare.py','dataflow.py','dataflow.json','resident_gap.py','run.py','suite.py','gate.py','review_observation.py','summarize.py','DESIGN.md','PROVENANCE.md'):
    assert not (out/name).exists();shutil.copyfile(old/name,out/name)
s=(old/'worker.py').read_text();a=s.index("        # Every diagnostic arm must match");b=s.index('        loaded={}\n',a)
replacement='''        # Identical reference launch and retained output footprint for every arm.
        phase='smoke' if a.phase in ('smoke','identity') else 'perf'
        suffix='_seed13' if a.seed else ''
        if a.arm=='max_keep':reference_object=so
        else:
            ref=H/f'{phase}_max_keep_{a.policy}_{a.sequence}{suffix}_v1/worker'
            rr=json.loads((ref/'run.json').read_text());assert rr['finite'] and rr['repeat_bitwise_equal']
            assert rr['source_manifest_sha256']==r['source_manifest_sha256'] and rr['worker_sha256']==sha(__file__)
            assert rr['shape']==r['shape'] and rr['seed']==a.seed and rr['policy']==a.policy
            assert sha(ref/'selected.o')==rr['selected_object_sha256']
            reference_object=ref/'selected.o';r['common_control_record_sha256']=sha(ref/'run.json')
        reference_module=cute.runtime.load_module(str(reference_object),enable_tvm_ffi=True)
        selected_fn=cache.cache[key];cache.cache[key]=getattr(reference_module,'lp_forward')
        try:reference=fn().clone();torch.cuda.synchronize()
        finally:cache.cache[key]=selected_fn
        r['same_common_control']=bool(torch.equal(output,reference));assert r['same_common_control']
        r['reference_forward_calls']=1
        r['validation_live_allocation_bytes']=torch.cuda.memory_allocated()
        r['validation_reserved_bytes']=torch.cuda.memory_reserved()
'''
s=s[:a]+replacement+s[b:]
a="            torch.cuda.synchronize();r.update(status='CAPTURE_PENDING',warmup=10,captured_forward_calls=2);save(a.out_dir/'run.json',r)"
b="            torch.cuda.synchronize();r.update(status='CAPTURE_PENDING',warmup=10,captured_forward_calls=2,capture_entry_live_allocation_bytes=torch.cuda.memory_allocated(),capture_entry_reserved_bytes=torch.cuda.memory_reserved());save(a.out_dir/'run.json',r)"
assert s.count(a)==1;s=s.replace(a,b);ast.parse(s)
assert not (out/'worker.py').exists();(out/'worker.py').write_text(s,encoding='utf-8')
# Keep inherited scalar/TMEM work gates, additionally require matched live allocations.
f=out/'summarize.py';s=f.read_text();a="                perf_result_sha256=sha(H/pn/'result.json')"
b="                perf_live_bytes=p['capture_entry_live_allocation_bytes'],counter_live_bytes=c['capture_entry_live_allocation_bytes'],perf_reserved_bytes=p['capture_entry_reserved_bytes'],counter_reserved_bytes=c['capture_entry_reserved_bytes'],\n                perf_result_sha256=sha(H/pn/'result.json')"
assert s.count(a)==1;s=s.replace(a,b)
a="        reference=by['max_keep',policy]"
b=a+"\n        for key in ('perf_live_bytes','counter_live_bytes'):\n            assert len({by[arm,policy][key] for arm in ARMS})==1,(s,policy,key,[by[arm,policy][key] for arm in ARMS])"
assert s.count(a)==1;s=s.replace(a,b);ast.parse(s);f.write_text(s,encoding='utf-8')
f=out/'gate.py';s=f.read_text();s=s.replace("r['repeat_stress_calls']==20","r['repeat_stress_calls']==20 and r['reference_forward_calls']==1")
ast.parse(s);f.write_text(s,encoding='utf-8')
(out/'BALANCED_VALIDATION.md').write_text('''# 对称验证版本

本版本沿用v1的源码、9个机器码payload与数据流证明，且逐文件SHA相同。仅修正计时外验证：全部三臂都加载共同控制、执行1次reference forward、保留相同reference clone，并保存校验后/capture前live与reserved bytes。逐次真实加载函数和MMA/TMEM计数照旧验证。

主kernel计时仍是预热10次后的2次设备起止时间。每shape每O策略内，三臂的capture前live bytes必须精确相同；reserved bytes全部保留，不将其等同物理页/缓存映射一致。独立进程的物理地址和实际频率仍可能不同。原v1的时延/周期因验证缓冲不对称而保留为非最终证据，不与v2混用取最优。
''',encoding='utf-8')
(out/'balanced_builder.json').write_text(json.dumps(dict(status='CPU_BALANCED_RUNTIME_READY',builder_sha256=sha(__file__),parent_worker_sha256=sha(old/'worker.py'),worker_sha256=sha(out/'worker.py'),
    source_manifest_sha256=sha(out/'overlay_v1/manifest.json'),patch_manifest_sha256=sha(out/'artifacts_v1/manifest.json'),dataflow_sha256=sha(out/'dataflow.json'),
    correction='Same one reference forward/clone in all arms, hold same live output buffers; audit allocated/reserved bytes before capture; no binary or source changes.'),indent=2)+'\n')
print(json.dumps(dict(status='CPU_BALANCED_RUNTIME_READY',worker_sha256=sha(out/'worker.py'))))
