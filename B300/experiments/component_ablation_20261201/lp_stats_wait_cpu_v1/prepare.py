"""Independent internal stats-empty wait experiment; CPU-only preparation."""
import argparse
import ast
import difflib
import hashlib
import json
from pathlib import Path
import shutil

HERE=Path(__file__).resolve().parent
P=HERE.parent
ARMS=('control','skip_interior_wait')

def sha(b):return hashlib.sha256(b).hexdigest()
def save(p,v):Path(p).write_text(json.dumps(v,indent=2)+'\n')

def validate(root):
    m=json.loads((root/'manifest.json').read_text())
    assert m['status']=='CPU_ISOLATED_STATS_WAIT_SOURCE_READY'
    for arm in ARMS:
        actual={f.relative_to(root/arm/'lp_fa4').as_posix():sha(f.read_bytes()) for f in (root/arm/'lp_fa4').rglob('*.py')}
        assert actual==m['arms'][arm]['files']
    changed=[f for f in m['arms']['control']['files'] if m['arms']['control']['files'][f]!=m['arms']['skip_interior_wait']['files'][f]]
    assert changed==['cute/flash_fwd_sm100.py']
    return m

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--write',action='store_true');ap.add_argument('--out-dir',type=Path,default=HERE/'overlay_v1');a=ap.parse_args()
    if not a.write:print('CPU plan only: skip interior empty waits, keep first/last/releases/phases');return
    parent=P/'lp_stats_value_cpu_v1/overlay_v1/local_scale/lp_fa4'
    src=parent/'cute/flash_fwd_sm100.py';old=src.read_text()
    anchor='''        pipeline_sm_stats.producer_acquire_w_index_phase(stage, sm_stats_producer_phase)
        if const_expr(not self.unroll_kv and (not self.blockscaled or is_first)):'''
    replacement='''        if const_expr(
            self.blockscaled and self.q_stage == 2 and not is_first
            and not self.is_causal and not self.is_local
            and not self.is_split_kv and not self.use_block_sparsity
        ):
            # Diagnostic: local scale=1 leaves no steady stats payload.
            # Keep the last wait before final SMEM stats/named-barrier reuse.
            if n_block == 0:
                pipeline_sm_stats.producer_acquire_w_index_phase(stage, sm_stats_producer_phase)
        else:
            pipeline_sm_stats.producer_acquire_w_index_phase(stage, sm_stats_producer_phase)
        if const_expr(not self.unroll_kv and (not self.blockscaled or is_first)):'''
    assert old.count(anchor)==1;new=old.replace(anchor,replacement);ast.parse(new)
    old_ast=ast.parse(old);new_ast=ast.parse(new)
    old_funcs={n.name:ast.dump(n,include_attributes=False) for n in ast.walk(old_ast) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
    new_funcs={n.name:ast.dump(n,include_attributes=False) for n in ast.walk(new_ast) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef))}
    assert old_funcs.keys()==new_funcs.keys()
    assert [k for k in old_funcs if old_funcs[k]!=new_funcs[k]]==['softmax_step']
    for token in ('consumer_release_w_index','producer_commit','consumer_wait_w_index_phase','sm_stats_producer_phase ^ 1','sm_stats_barrier.arrive'):
        assert old.count(token)==new.count(token)
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    m=dict(status='CPU_ISOLATED_STATS_WAIT_SOURCE_READY',parent=str(parent),parent_source_sha256=sha(src.read_bytes()),
           correct_FA_claim=False,changed_function_only='softmax_step',scope='Only internal steady empty acquire condition changes. First/last, all releases and phase flips preserved. Requires runtime validation.',arms={})
    for arm in ARMS:
        dest=a.out_dir/arm/'lp_fa4';shutil.copytree(parent,dest,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        if arm!='control':(dest/'cute/flash_fwd_sm100.py').write_text(new)
        m['arms'][arm]={'files':{f.relative_to(dest).as_posix():sha(f.read_bytes()) for f in dest.rglob('*.py')}}
    (a.out_dir/'interior_wait.patch').write_text(''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='control/flash_fwd_sm100.py',tofile='skip_interior_wait/flash_fwd_sm100.py')))
    save(a.out_dir/'manifest.json',m);validate(a.out_dir)
    print(json.dumps(dict(status=m['status'],manifest_sha256=sha((a.out_dir/'manifest.json').read_bytes()),GPU_launches=0)))

if __name__=='__main__':main()
