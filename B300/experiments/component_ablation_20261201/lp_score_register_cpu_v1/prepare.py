"""Matched persistent score fragment; native packages and prior evidence untouched."""
import ast,difflib,hashlib,json,shutil
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent;ARMS=('reload','resident')
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
save=lambda p,x:Path(p).write_text(json.dumps(x,indent=2)+'\n',encoding='utf-8')
K='cute/flash_fwd_sm100.py'
def once(s,a,b):
    assert s.count(a)==1,(a[:90],s.count(a));return s.replace(a,b)
def transform(s,arm):
    # Score data is initialized by the original real first-tile load and exp.
    # The same per-work-tile fragment is passed through every softmax step.
    s=once(s,'            softmax.reset()\n','''            softmax.reset()
            diagnostic_scores = cute.make_rmem_tensor(
                thr_tmem_load.partition_D(tScS).shape, self.qk_acc_dtype
            )
''')
    s=once(s,'                softmax=softmax,\n','                softmax=softmax,\n                diagnostic_scores=diagnostic_scores,\n')
    s=once(s,'        softmax: SoftmaxSm100,\n','        softmax: SoftmaxSm100,\n        diagnostic_scores: cute.Tensor,\n')
    a='''            tSrS_t2r = cute.make_rmem_tensor(
                thr_tmem_load.partition_D(tScS).shape, self.qk_acc_dtype
            )
            cute.copy(thr_tmem_load, tStS_t2r, tSrS_t2r)
'''
    b='''            tSrS_t2r = diagnostic_scores
            if const_expr(is_first or DIAGNOSTIC_RELOAD_SCORE):
                cute.copy(thr_tmem_load, tStS_t2r, tSrS_t2r)
'''.replace('DIAGNOSTIC_RELOAD_SCORE','True' if arm=='reload' else 'False')
    s=once(s,a,b)
    ast.parse(s);return s
def validate(root):
    m=json.loads((root/'manifest.json').read_text());assert m['status']=='CPU_SCORE_REGISTER_SOURCE_READY'
    for arm in ARMS:
        files={f.relative_to(root/arm/'lp_fa4').as_posix():sha(f) for f in (root/arm/'lp_fa4').rglob('*.py')}
        assert files==m['arms'][arm]['files']
    a=(root/'reload/lp_fa4'/K).read_text();b=(root/'resident/lp_fa4'/K).read_text()
    assert a.replace('if const_expr(is_first or True):','if const_expr(is_first or False):')==b
    return m
if __name__=='__main__':
    parent=P/'lp_oneadd_source_overlay_v1/oneadd_keep_loads/lp_fa4';out=H/'overlay_v1';assert not out.exists()
    s=(parent/K).read_text();m=dict(status='CPU_SCORE_REGISTER_SOURCE_READY',parent=str(parent),builder_sha256=sha(__file__),arms={},
        diagnostic='Both arms intentionally replace steady softmax with score+1 and fixed initialized sum/max; resident reuses the original first-tile exp values and then adds 1 each step. Not correct FA.',
        baseline='Parent is the audited whole-oneadd source with ordinary score loads. LD.RED has no steady row-max consumer in this diagnostic; no claim that this measures a native LD.RED instruction latency.',
        risk='Source recompilation may change register allocation/schedule. Require no spill and all 128 ADD / 64 pack, MMA and synchronization retained before performance.')
    for arm in ARMS:
        dst=out/arm/'lp_fa4';shutil.copytree(parent,dst,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        (dst/K).write_text(transform(s,arm),encoding='utf-8')
        m['arms'][arm]=dict(files={f.relative_to(dst).as_posix():sha(f) for f in dst.rglob('*.py')})
    for arm in ARMS:
        x=(out/arm/'lp_fa4'/K).read_text()
        (out/(arm+'.patch')).write_text(''.join(difflib.unified_diff(s.splitlines(True),x.splitlines(True),fromfile='parent/'+K,tofile=arm+'/'+K)),encoding='utf-8')
    save(out/'manifest.json',m);validate(out);print(json.dumps(dict(status=m['status'],manifest_sha256=sha(out/'manifest.json'))))
