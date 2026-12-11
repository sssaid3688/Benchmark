"""Move the steady QK0 observer wait past independent PV1; keep all waits."""
import argparse
import ast
from collections import Counter
import difflib
import hashlib
import json
from pathlib import Path
import shutil

HERE=Path(__file__).resolve().parent;P=HERE.parent
ARMS=('control','defer_qk0_wait')
def sha(b):return hashlib.sha256(b).hexdigest()
def save(p,v):Path(p).write_text(json.dumps(v,indent=2)+'\n')
def validate(root):
    m=json.loads((root/'manifest.json').read_text())
    assert m['status']=='CPU_ISOLATED_MMA_WAIT_SOURCE_READY'
    for arm in ARMS:
        actual={f.relative_to(root/arm/'lp_fa4').as_posix():sha(f.read_bytes()) for f in (root/arm/'lp_fa4').rglob('*.py')}
        assert actual==m['arms'][arm]['files']
    assert [f for f in m['arms']['control']['files'] if m['arms']['control']['files'][f]!=m['arms'][ARMS[1]]['files'][f]]==['cute/flash_fwd_sm100.py']
    return m

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--write',action='store_true');a=ap.parse_args()
    if not a.write:print('CPU_PLAN_ONLY');return
    parent=P/'lp_stats_wait_cpu_v1/overlay_v1/control/lp_fa4'
    src=parent/'cute/flash_fwd_sm100.py';old=src.read_text()
    assert sha(src.read_bytes())=='ae110a446d3d14451d3d1d483cde2ace4242017332112bd7a29e479c4956e71d'
    scope='self.external_mx and self.blockscaled and self.q_stage == 2 and not self.is_causal and not self.is_local and not self.is_split_kv and not self.use_block_sparsity'
    lo=old.index('                block_loop_count = block_iter_count - 1')
    hi=old.index('                # End of seqlen_kv loop',lo)
    loop=old[lo:hi]
    anchor='''                        if const_expr(self.external_mx):
                            # QK and the next PV reuse adjacent TMEM scale storage.
                            pipeline_s_p_o.sync_object_full.wait(
                                stage, s_full_producer_phase
                            )'''
    replacement=f'''                        if const_expr(self.external_mx and not ({scope} and stage == 0)):
                            # Stage1 and every non-target path retain the original wait.
                            pipeline_s_p_o.sync_object_full.wait(
                                stage, s_full_producer_phase
                            )'''
    assert loop.count(anchor)==1;loop=loop.replace(anchor,replacement)
    anchor='''                        # GEMM_QK0i (Q0 * Ki -> S0)
                        # 1. wait for Ki'''
    replacement=f'''                        # QK0 and PV1 have disjoint TMEM data/scale ranges.
                        # Retain QK0 completion before any following QK1 copy/MMA.
                        if const_expr({scope} and stage == 1):
                            pipeline_s_p_o.sync_object_full.wait(
                                0, s_full_producer_phase
                            )

'''+anchor
    assert loop.count(anchor)==1;loop=loop.replace(anchor,replacement)
    new=old[:lo]+loop+old[hi:]
    trees=[ast.parse(t) for t in (old,new)]
    funcs=[{n.name:ast.dump(n,include_attributes=False) for n in ast.walk(t) if isinstance(n,ast.FunctionDef)} for t in trees]
    changed=[n for n in funcs[0] if funcs[0][n]!=funcs[1][n]];assert changed==['mma']
    ignored={'const_expr','pipeline_s_p_o.sync_object_full.wait'}
    calls=[Counter(ast.dump(n,include_attributes=False) for n in ast.walk(t) if isinstance(n,ast.Call) and ast.unparse(n.func) not in ignored) for t in trees]
    assert calls[0]==calls[1]
    out=HERE/'overlay_v1';assert not out.exists();out.mkdir()
    m=dict(status='CPU_ISOLATED_MMA_WAIT_SOURCE_READY',parent=str(parent),parent_source_sha256=sha(src.read_bytes()),changed_functions=changed,
           non_target_call_multiset_identical=True,all_named_notifications_retained=True,steady_mbarrier_waits_per_iteration_before=2,steady_mbarrier_waits_per_iteration_after=2,correct_FA_claim=False,arms={})
    for arm in ARMS:
        dest=out/arm/'lp_fa4';shutil.copytree(parent,dest,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        if arm!='control':(dest/'cute/flash_fwd_sm100.py').write_text(new)
        m['arms'][arm]={'files':{f.relative_to(dest).as_posix():sha(f.read_bytes()) for f in dest.rglob('*.py')}}
    (out/'mma_wait.patch').write_text(''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='control/flash_fwd_sm100.py',tofile='defer_qk0_wait/flash_fwd_sm100.py')))
    save(out/'manifest.json',m);validate(out)
    print(json.dumps(dict(status=m['status'],manifest_sha256=sha((out/'manifest.json').read_bytes()),GPU_launches=0)))
if __name__=='__main__':main()
