"""Replace score exponentiation only; preserve all other source operations."""
import ast
from collections import Counter
import difflib,hashlib,json,shutil
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent;ARMS=('control','score_mov')
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
save=lambda p,x:Path(p).write_text(json.dumps(x,indent=2)+'\n',encoding='utf-8')
HELPER='''@dsl_user_op
def diagnostic_score_noexp_f32(a: Float32, *, loc=None, ip=None) -> Float32:
    # Opaque identity keeps each score as a dependency. Masked scores may
    # remain -inf and the result is deliberately NOT correct softmax.
    return Float32(llvm.inline_asm(
        T.f32(), [Float32(a).ir_value(loc=loc, ip=ip)],
        "mov.b32 $0, $1;", "=f,f",
        has_side_effects=True, is_align_stack=False,
        asm_dialect=llvm.AsmDialect.AD_ATT))


'''

def transform(s):
    old='''                if cutlass.const_expr(ex2_emu_freq == 0):
                    acc_S_row_frg[k, j] = cute.math.exp2(acc_S_row_frg[k, j], fastmath=True)
                    acc_S_row_frg[k + 1, j] = cute.math.exp2(acc_S_row_frg[k + 1, j], fastmath=True)
'''
    new='''                if cutlass.const_expr(ex2_emu_freq == 0):
                    acc_S_row_frg[k, j] = diagnostic_score_noexp_f32(acc_S_row_frg[k, j])
                    acc_S_row_frg[k + 1, j] = diagnostic_score_noexp_f32(acc_S_row_frg[k + 1, j])
'''
    assert s.count(old)==1 and s.count('E4M3_MAX_NORM_RCP = 1.0 / 448.0')==1
    changed=s.replace(old,new).replace('E4M3_MAX_NORM_RCP = 1.0 / 448.0',HELPER+'E4M3_MAX_NORM_RCP = 1.0 / 448.0')
    trees=[ast.parse(x) for x in (s,changed)]
    funcs=[{x.name:ast.dump(x,include_attributes=False) for x in ast.walk(t) if isinstance(x,ast.FunctionDef)} for t in trees]
    assert set(funcs[1])-set(funcs[0])=={'diagnostic_score_noexp_f32'}
    assert [k for k in funcs[0] if funcs[0][k]!=funcs[1][k]]==['apply_exp2_convert']
    methods=[next(x for x in ast.walk(t) if isinstance(x,ast.FunctionDef) and x.name=='apply_exp2_convert') for t in trees]
    calls=[Counter(ast.dump(x,include_attributes=False) for x in ast.walk(t) if isinstance(x,ast.Call)) for t in methods]
    removed=calls[0]-calls[1];added=calls[1]-calls[0];assert sum(removed.values())==sum(added.values())==2
    assert all("attr='exp2'" in k for k in removed) and all("id='diagnostic_score_noexp_f32'" in k for k in added)
    return changed

def validate(root):
    m=json.loads((root/'manifest.json').read_text());assert m['status']=='CPU_FULL_SCORE_EXP_SOURCE_READY'
    for arm in ARMS:
        actual={f.relative_to(root/arm/'lp_fa4').as_posix():sha(f) for f in (root/arm/'lp_fa4').rglob('*.py')}
        assert actual==m['arms'][arm]['files']
    assert [n for n in m['arms']['control']['files'] if m['arms']['control']['files'][n]!=m['arms']['score_mov']['files'][n]]==['cute/softmax.py']
    assert transform((root/'control/lp_fa4/cute/softmax.py').read_text())==(root/'score_mov/lp_fa4/cute/softmax.py').read_text()
    return m

if __name__=='__main__':
    parent=P/'lp_native_wait_cpu_v1/overlay_v1/control/lp_fa4';out=H/'overlay_v1';assert not out.exists()
    assert sha(parent/'cute/flash_fwd_sm100.py')=='13a0d60b47a5a21743f3a536d9cfb9d4c5afa01ac7b99cb0b65efce9822565ed'
    original=(parent/'cute/softmax.py').read_text();changed=transform(original)
    m=dict(status='CPU_FULL_SCORE_EXP_SOURCE_READY',parent=str(parent),builder_sha256=sha(__file__),arms={},
           change='Only all score EXP2 in apply_exp2_convert for native-hardware-exp path replaced with opaque identity. Row max, row sum, scaling, correction exp, P conversion, TMEM, MMA and synchronization source retained.',
           correctness='score_mov is deliberately not correct attention; preserve actual work and validate finite repeatable outputs.')
    for arm in ARMS:
        root=out/arm/'lp_fa4';shutil.copytree(parent,root,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        if arm!='control':(root/'cute/softmax.py').write_text(changed,encoding='utf-8')
        m['arms'][arm]=dict(files={f.relative_to(root).as_posix():sha(f) for f in root.rglob('*.py')})
    (out/'score_exp.patch').write_text(''.join(difflib.unified_diff(original.splitlines(True),changed.splitlines(True),fromfile='control/softmax.py',tofile='score_mov/softmax.py')),encoding='utf-8')
    save(out/'manifest.json',m);validate(out);print(json.dumps(dict(status=m['status'],manifest_sha256=sha(out/'manifest.json'))))
