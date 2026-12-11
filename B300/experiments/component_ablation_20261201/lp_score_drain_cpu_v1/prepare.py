"""Isolate score-drain notifications; preserve all other source calls."""
import argparse
import ast
from collections import Counter
import difflib
import hashlib
import json
from pathlib import Path
import shutil

HERE=Path(__file__).resolve().parent;P=HERE.parent
ARMS=('control','skip_steady_drain')
def sha(b):return hashlib.sha256(b).hexdigest()
def save(p,v):Path(p).write_text(json.dumps(v,indent=2)+'\n')
def validate(root):
    m=json.loads((root/'manifest.json').read_text())
    assert m['status']=='CPU_ISOLATED_SCORE_DRAIN_SOURCE_READY'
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
    assert json.loads((HERE/'event_model.json').read_text())['status']=='PASS_NAMED_EVENT_SEQUENCE_MODEL'
    scope='self.external_mx and self.blockscaled and self.q_stage == 2 and not self.is_causal and not self.is_local and not self.is_split_kv and not self.use_block_sparsity'
    anchor='''                                if stage == 0:
                                    cute.arch.barrier(
                                        barrier_id=self.mbar_mma_p1_id,
                                        number_of_threads=self.mbar_mma_threads,
                                    )
                                else:
                                    cute.arch.barrier(
                                        barrier_id=self.mbar_mma_p0_id,
                                        number_of_threads=self.mbar_mma_threads,
                                    )'''
    replacement=f'''                                if const_expr({scope}):
                                    # Constant-P diagnostic: first S1 still has a real reader.
                                    if const_expr(stage == 0):
                                        if i == 0:
                                            cute.arch.barrier(
                                                barrier_id=self.mbar_mma_p1_id,
                                                number_of_threads=self.mbar_mma_threads,
                                            )
                                else:
'''+'\n'.join('    '+l for l in anchor.splitlines())
    loop_start=old.index('                block_loop_count = block_iter_count - 1')
    loop_end=old.index('                # End of seqlen_kv loop',loop_start)
    loop=old[loop_start:loop_end]
    assert loop.count(anchor)==1
    new=old[:loop_start]+loop.replace(anchor,replacement)+old[loop_end:]
    anchor0='''                    cute.arch.barrier_arrive(
                        barrier_id=self.mbar_mma_p0_id,
                        number_of_threads=self.mbar_mma_threads,
                    )'''
    repl0=f'''                    if const_expr(not ({scope}) or is_first):
'''+ '\n'.join('    '+l for l in anchor0.splitlines())
    assert new.count(anchor0)==1;new=new.replace(anchor0,repl0)
    anchor1='''                cute.arch.barrier_arrive(
                    barrier_id=self.mbar_mma_p1_id,
                    number_of_threads=self.mbar_mma_threads,
                )'''
    repl1=f'''                if const_expr({scope}):
                    # Keep the tail token consumed by the next persistent tile.
                    if const_expr(is_first):
                        cute.arch.barrier_arrive(
                            barrier_id=self.mbar_mma_p1_id,
                            number_of_threads=self.mbar_mma_threads,
                        )
                    else:
                        if n_block == 0:
                            cute.arch.barrier_arrive(
                                barrier_id=self.mbar_mma_p1_id,
                                number_of_threads=self.mbar_mma_threads,
                            )
                else:
'''+ '\n'.join('    '+l for l in anchor1.splitlines())
    assert new.count(anchor1)==1;new=new.replace(anchor1,repl1)
    trees=[ast.parse(t) for t in (old,new)]
    funcs=[{n.name:ast.dump(n,include_attributes=False) for n in ast.walk(t) if isinstance(n,ast.FunctionDef)} for t in trees]
    changed=[n for n in funcs[0] if funcs[0][n]!=funcs[1][n]]
    assert changed==['mma','softmax_step'],changed
    ignored={'const_expr','cute.arch.barrier','cute.arch.barrier_arrive'}
    calls=[Counter(ast.dump(n,include_attributes=False) for n in ast.walk(t) if isinstance(n,ast.Call) and ast.unparse(n.func) not in ignored) for t in trees]
    assert calls[0]==calls[1], 'A non-target call changed'
    out=HERE/'overlay_v1';assert not out.exists();out.mkdir()
    m=dict(status='CPU_ISOLATED_SCORE_DRAIN_SOURCE_READY',parent=str(parent),parent_source_sha256=sha(src.read_bytes()),changed_functions=changed,
        non_target_call_multiset_identical=True,correct_FA_claim=False,event_model_sha256=sha((HERE/'event_model.json').read_bytes()),arms={})
    for arm in ARMS:
        dest=out/arm/'lp_fa4';shutil.copytree(parent,dest,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        if arm!='control':(dest/'cute/flash_fwd_sm100.py').write_text(new)
        m['arms'][arm]={'files':{f.relative_to(dest).as_posix():sha(f.read_bytes()) for f in dest.rglob('*.py')}}
    (out/'score_drain.patch').write_text(''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='control/flash_fwd_sm100.py',tofile='skip_steady_drain/flash_fwd_sm100.py')))
    save(out/'manifest.json',m);validate(out)
    print(json.dumps(dict(status=m['status'],manifest_sha256=sha((out/'manifest.json').read_bytes()),GPU_launches=0)))

if __name__=='__main__':main()
