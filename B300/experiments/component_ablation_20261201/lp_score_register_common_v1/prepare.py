"""Common runtime score-reload switch with a 192-register softmax budget."""
import ast,difflib,hashlib,json,shutil,sys
from pathlib import Path
H=Path(__file__).resolve().parent;P=H.parent
ARMS=('reload','resident')
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
save=lambda p,x:Path(p).write_text(json.dumps(x,indent=2)+'\n',encoding='utf-8')
K='cute/flash_fwd_sm100.py';S='cute/softmax.py'
def once(s,a,b):
    assert s.count(a)==1,(a[:90],s.count(a));return s.replace(a,b)
def validate(root):
    m=json.loads((root/'manifest.json').read_text());assert m['status']=='CPU_COMMON_SCORE_REGISTER_SOURCE_READY'
    files={f.relative_to(root/'lp_fa4').as_posix():sha(f) for f in (root/'lp_fa4').rglob('*.py')}
    assert files==m['files'];return m
if __name__=='__main__':
    parent=P/'lp_score_register_cpu_v1/overlay_v1/resident/lp_fa4';out=H/'overlay_v1';dst=out/'lp_fa4';assert not out.exists()
    s=(parent/K).read_text();old=s
    s=once(s,'            diagnostic_scores = cute.make_rmem_tensor(','            diagnostic_switch = diagnostic_score_switch()\n            diagnostic_scores = cute.make_rmem_tensor(')
    s=once(s,'                diagnostic_scores=diagnostic_scores,','                diagnostic_scores=diagnostic_scores,\n                diagnostic_switch=diagnostic_switch,')
    s=once(s,'        diagnostic_scores: cute.Tensor,','        diagnostic_scores: cute.Tensor,\n        diagnostic_switch: Int32,')
    s=once(s,'''            if const_expr(is_first or False):
                cute.copy(thr_tmem_load, tStS_t2r, tSrS_t2r)
''','''            if const_expr(is_first):
                cute.copy(thr_tmem_load, tStS_t2r, tSrS_t2r)
            else:
                if (diagnostic_switch & Int32(1)) == Int32(0):
                    cute.copy(thr_tmem_load, tStS_t2r, tSrS_t2r)
''')
    s=once(s,'from lp_fa4.cute.softmax import SoftmaxSm100','from lp_fa4.cute.softmax import diagnostic_score_switch, SoftmaxSm100')
    s=once(s,'    (False, True, 128, True): {"ex2_emu_freq": 0, "ex2_emu_start_frg": 0, "num_regs_softmax": 176, "num_regs_correction": 64},',
             '    (False, True, 128, True): {"ex2_emu_freq": 0, "ex2_emu_start_frg": 0, "num_regs_softmax": 192, "num_regs_correction": 64},')
    helper='''@dsl_user_op
def diagnostic_score_switch(*, loc=None, ip=None):
    # Uniform within a CTA. Captured binaries replace this one source slot
    # with MOV 0 / MOV 1; all other instructions and resource config match.
    return cutlass.Int32(llvm.inline_asm(
        T.i32(), [], "mov.u32 $0, %smid;", "=r",
        has_side_effects=True, is_align_stack=False,
        asm_dialect=llvm.AsmDialect.AD_ATT))


'''
    soft=(parent/S).read_text();newsoft=once(soft,'E4M3_MAX_NORM_RCP = 1.0 / 448.0',helper+'E4M3_MAX_NORM_RCP = 1.0 / 448.0')
    ast.parse(s);ast.parse(newsoft);shutil.copytree(parent,dst,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    (dst/K).write_text(s,encoding='utf-8');(dst/S).write_text(newsoft,encoding='utf-8')
    m=dict(status='CPU_COMMON_SCORE_REGISTER_SOURCE_READY',parent=str(parent),builder_sha256=sha(__file__),
        files={f.relative_to(dst).as_posix():sha(f) for f in dst.rglob('*.py')},
        diagnostic='Common runtime reload/resident branch, first tile initialized by real score load/exp; all math diagnostic.',
        register_budget='Both variants share softmax192/correction64/other64, changed from original176/64/96 to avoid persistent-fragment spills. Compare within this common function; original baseline is a separate reference.')
    save(out/'manifest.json',m)
    (out/'common.patch').write_text(''.join(difflib.unified_diff(old.splitlines(True),s.splitlines(True),fromfile='parent/'+K,tofile='common/'+K))+''.join(difflib.unified_diff(soft.splitlines(True),newsoft.splitlines(True),fromfile='parent/'+S,tofile='common/'+S)),encoding='utf-8')
    validate(out);print(json.dumps(dict(status=m['status'],manifest_sha256=sha(out/'manifest.json'))))
