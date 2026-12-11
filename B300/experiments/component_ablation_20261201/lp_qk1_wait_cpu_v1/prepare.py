"""CPU-only QK1 cross-iteration wait placement, on QK0-deferred controls."""
import ast,difflib,hashlib,json,shutil
from collections import Counter
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent
KINDS={'native':'lp_native_wait_cpu_v1','constant_p':'lp_mma_wait_cpu_v1'}
ARMS=('qk0_deferred','both_deferred');K='cute/flash_fwd_sm100.py'
SCOPE='self.external_mx and self.blockscaled and self.q_stage == 2 and not self.is_causal and not self.is_local and not self.is_split_kv and not self.use_block_sparsity'
sha=lambda f:hashlib.sha256(Path(f).read_bytes()).hexdigest()
save=lambda p,x:Path(p).write_text(json.dumps(x,indent=2)+'\n',encoding='utf-8')
def once(s,a,b):
    assert s.count(a)==1,(a[:100],s.count(a));return s.replace(a,b)
def transform(old):
    lo=old.index('                block_loop_count = block_iter_count - 1')
    hi=old.index('                # End of seqlen_kv loop',lo)
    loop=old[lo:hi]
    a=f'''                        if const_expr(self.external_mx and not ({SCOPE} and stage == 0)):
                            # Stage1 and every non-target path retain the original wait.
                            pipeline_s_p_o.sync_object_full.wait(
                                stage, s_full_producer_phase
                            )'''
    b=f'''                        if const_expr(self.external_mx and not ({SCOPE})):
                            # Every non-target path retains the original wait.
                            pipeline_s_p_o.sync_object_full.wait(
                                stage, s_full_producer_phase
                            )'''
    # Diagnostic parent's comment differs, but code and scope must match exactly.
    if a not in loop:
        old_cond=f'                        if const_expr(self.external_mx and not ({SCOPE} and stage == 0)):'
        at=loop.index(old_cond);end=loop.index('                        # End of GEMM_QK0i',at)
        a=loop[at:end].rstrip('\n')
        assert a.count('pipeline_s_p_o.sync_object_full.wait(')==1
        assert 'stage, s_full_producer_phase' in a
    loop=once(loop,a,b)
    anchor='''                        # GEMM_QK0i (Q0 * Ki -> S0)
                        # 1. wait for Ki'''
    loop=once(loop,anchor,f'''                        # Prior iteration QK1 may overlap this PV0 only.
                        # Observe its original phase before QK0 reuses S1/SF space.
                        if const_expr({SCOPE} and stage == 0):
                            if i > 0:
                                pipeline_s_p_o.sync_object_full.wait(
                                    1, s_full_producer_phase ^ Int32(1)
                                )

'''+anchor)
    loop+=f'''                # The loop toggles the phase after the last QK1 commit.
                # Drain the last deferred QK1 before Q release and final PV.
                if const_expr({SCOPE}):
                    if block_loop_count > 0:
                        pipeline_s_p_o.sync_object_full.wait(
                            1, s_full_producer_phase ^ Int32(1)
                        )
'''
    new=old[:lo]+loop+old[hi:]
    ts=[ast.parse(x) for x in (old,new)]
    fs=[{n.name:ast.dump(n,include_attributes=False) for n in ast.walk(t) if isinstance(n,ast.FunctionDef)} for t in ts]
    assert [n for n in fs[0] if fs[0][n]!=fs[1][n]]==['mma']
    ignore={'const_expr','pipeline_s_p_o.sync_object_full.wait','Int32'}
    calls=[Counter(ast.dump(n,include_attributes=False) for n in ast.walk(t) if isinstance(n,ast.Call) and ast.unparse(n.func) not in ignore) for t in ts]
    assert calls[0]==calls[1]
    return new
def validate(root):
    m=json.loads((root/'manifest.json').read_text());assert m['status']=='CPU_QK1_WAIT_SOURCE_READY_NOT_RUN'
    for kind in KINDS:
        for arm in ARMS:
            actual={f.relative_to(root/kind/arm/'lp_fa4').as_posix():sha(f) for f in (root/kind/arm/'lp_fa4').rglob('*.py')}
            assert actual==m['kinds'][kind]['arms'][arm]['files']
    return m
if __name__=='__main__':
    out=H/'overlay_v1';assert not out.exists();out.mkdir()
    m=dict(status='CPU_QK1_WAIT_SOURCE_READY_NOT_RUN',GPU_launches=0,builder_sha256=sha(__file__),scope=SCOPE,
        changed_functions=['mma'],non_target_call_multiset_identical=True,kinds={})
    for kind,parent_name in KINDS.items():
        parent=P/parent_name/'overlay_v1/defer_qk0_wait/lp_fa4';pm=json.loads((parent.parent.parent/'manifest.json').read_text())
        actual={f.relative_to(parent).as_posix():sha(f) for f in parent.rglob('*.py')}
        assert actual==pm['arms']['defer_qk0_wait']['files']
        old=(parent/K).read_text();new=transform(old)
        d=dict(parent=str(parent),parent_manifest_sha256=sha(parent.parent.parent/'manifest.json'),arms={})
        for arm in ARMS:
            dest=out/kind/arm/'lp_fa4';shutil.copytree(parent,dest,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
            if arm=='both_deferred':(dest/K).write_text(new,encoding='utf-8')
            d['arms'][arm]=dict(files={f.relative_to(dest).as_posix():sha(f) for f in dest.rglob('*.py')})
        assert [n for n,v in d['arms'][ARMS[0]]['files'].items() if v!=d['arms'][ARMS[1]]['files'][n]]==[K]
        (out/kind/'qk1_wait.patch').write_text(''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile=ARMS[0]+'/'+K,tofile=ARMS[1]+'/'+K)),encoding='utf-8')
        m['kinds'][kind]=d
    save(out/'manifest.json',m);validate(out)
    print(json.dumps(dict(status=m['status'],manifest_sha256=sha(out/'manifest.json'),GPU_launches=0)))
