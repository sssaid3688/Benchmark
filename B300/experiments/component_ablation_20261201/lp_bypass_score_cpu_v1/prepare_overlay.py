"""CPU-only oneadd matched control versus initialized-zero score-load bypass."""
import argparse
import ast
import difflib
import json
from pathlib import Path
import shutil
import sys

HERE=Path(__file__).resolve().parent
P=HERE.parent
sys.path.insert(0,str(P))
from prepare_lp_oneadd_source_overlay import validate as validate_oneadd
from prepare_lp_sw32_overlay import sha,save,KERNEL

ARMS=('oneadd_keep_loads','oneadd_zero_bypass_score')
OLD='''            cute.copy(thr_tmem_load, tStS_t2r, tSrS_t2r)
            hw_row_max = None
'''
NEW='''            if const_expr(self.blockscaled and not is_first):
                # Diagnostic: no steady score TMEM load. Every register is
                # explicitly initialized before the unchanged volatile add.
                tSrS_t2r.fill(Float32(0.0))
            else:
                cute.copy(thr_tmem_load, tStS_t2r, tSrS_t2r)
            hw_row_max = None
'''

def function(source,name):
    tree=ast.parse(source)
    node=next(n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name==name)
    return '\n'.join(source.splitlines()[node.lineno-1:node.end_lineno])

def transform(source):
    start=source.index('    @cute.jit\n    def softmax_step(')
    end=source.index('    @cute.jit\n    def correction_loop(',start)
    before=source[start:end]
    assert before.count(OLD)==1
    assert source.count('False  # Independent sw32 control: ordinary score loads + software max.')==1
    assert before.count('softmax.apply_diagnostic_oneadd_convert(tSrS_t2r, tSrP_r2t)')==1
    after=before.replace(OLD,NEW)
    changed=source[:start]+after+source[end:]
    ast.parse(changed)
    assert changed[:start]==source[:start] and changed[changed.index('    @cute.jit\n    def correction_loop(',start):]==source[end:]
    # The only changed AST statement is the load's new first/steady guard.
    # All calls, including the first-path copy, remain present in source order.
    # Compare flattened literal synchronization/data-movement callsite lines.
    tokens=('pipeline_','sm_stats_barrier.','cute.copy(','cute.arch.fence_','cute.arch.barrier_','cute.arch.sync_warp(')
    sync=lambda text:[line.strip() for line in text.splitlines() if any(t in line for t in tokens) and not line.lstrip().startswith('#')]
    assert sync(source)==sync(changed)
    for name in ('mma','load','correction_loop','correction_rescale','softmax_loop'):
        assert function(source,name)==function(changed,name),name
    assert before.count('pipeline_s_p_o.consumer_wait_w_index_phase(stage, mma_si_consumer_phase)')==after.count('pipeline_s_p_o.consumer_wait_w_index_phase(stage, mma_si_consumer_phase)')==1
    assert after.count('tSrS_t2r.fill(Float32(0.0))')==1
    return changed

def validate(root):
    m=json.loads((root/'manifest.json').read_text())
    assert m['status']=='CPU_BYPASS_SCORE_SOURCE_READY_RUNTIME_PENDING'
    for arm in ARMS:
        base=root/arm/'lp_fa4'
        files={p.relative_to(base).as_posix():sha(p.read_bytes()) for p in base.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc'}
        assert files==m['arms'][arm]['files']
    parent=(root/ARMS[0]/'lp_fa4'/KERNEL).read_text()
    assert transform(parent)==(root/ARMS[1]/'lp_fa4'/KERNEL).read_text()
    return m

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--oneadd-overlay',type=Path,default=P/'lp_oneadd_source_overlay_v1')
    ap.add_argument('--out-dir',type=Path,default=HERE/'overlay_v1')
    ap.add_argument('--write',action='store_true');ap.add_argument('--check-only',action='store_true')
    a=ap.parse_args()
    if a.check_only:
        m=validate(a.out_dir);print(json.dumps(dict(status='PASS_CPU_BYPASS_SOURCES',GPU_launches=0,arms=list(m['arms']))));return
    if not a.write:
        print(json.dumps(dict(status='PLAN_CPU_ONLY',GPU_launches=0,arms=ARMS,steady='explicit zero fill instead of score load; keep existing volatile add and FP8 conversion',first_KV='unchanged',actual_ADD_retention='must be checked after root compiles; constant folding is not precluded')));return
    parent=validate_oneadd(a.oneadd_overlay)
    assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    source=a.oneadd_overlay/'oneadd_keep_loads/lp_fa4'
    before=(source/KERNEL).read_text();after=transform(before)
    record=dict(status='CPU_BYPASS_SCORE_SOURCE_READY_RUNTIME_PENDING',GPU_launches=0,upstream_changed=False,
        builder_sha256=sha(Path(__file__).read_bytes()),oneadd_parent_manifest=str(a.oneadd_overlay/'manifest.json'),
        oneadd_parent_manifest_sha256=sha((a.oneadd_overlay/'manifest.json').read_bytes()),source_commit=parent['original_commit'],
        first_KV_source_unchanged=True,all_pipeline_sync_callsite_lines_unchanged=True,
        mma_loader_correction_and_softmax_loop_functions_unchanged=True,softmax_helper_unchanged=True,
        intended_ADD_per_score=1,ADD_constant=1.0,bypass_score_input=0.0,
        input_zero_is_explicit_but_ptxas_may_fold_ADD=True,actual_compiled_DCE_checks_pending=True,
        scope='B1 H40 D128 broadcast external MX, dense noncausal, same fixed O-policy when compared',arms={})
    for arm in ARMS:
        dest=a.out_dir/arm/'lp_fa4';shutil.copytree(source,dest,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        if arm==ARMS[1]:(dest/KERNEL).write_text(after)
        files={f.relative_to(dest).as_posix():sha(f.read_bytes()) for f in sorted(dest.rglob('*')) if f.is_file()}
        record['arms'][arm]=dict(import_root=str(dest.parent.resolve()),files=files,correct_FA_claim=False)
    expected=parent['arms']['oneadd_keep_loads']['files'];assert record['arms'][ARMS[0]]['files']==expected
    assert [name for name,value in record['arms'][ARMS[1]]['files'].items() if value!=expected[name]]==[KERNEL]
    (a.out_dir/'bypass_score.patch').write_text(''.join(difflib.unified_diff(before.splitlines(True),after.splitlines(True),fromfile='oneadd_keep_loads/'+KERNEL,tofile='oneadd_zero_bypass_score/'+KERNEL)))
    save(a.out_dir/'manifest.json',record);validate(a.out_dir)
    print(json.dumps(dict(status=record['status'],GPU_launches=0,manifest=str(a.out_dir/'manifest.json'))))

if __name__=='__main__':main()
