"""CPU-only matched-sw32/oneadd_keep_loads overlay. Original packages unchanged."""
import argparse
import ast
import difflib
import json
from pathlib import Path
import shutil

from prepare_lp_sw32_overlay import validate as validate_sw32,sha,save,KERNEL

SOFTMAX='cute/softmax.py'
HELPER='''@dsl_user_op
def diagnostic_add_one_f32(a: Float32, *, loc=None, ip=None) -> Float32:
    # Volatile scalar add keeps every score a real data dependency. The
    # resulting value is consumed by the original FP8 conversion and PV.
    return Float32(
        llvm.inline_asm(
            T.f32(),
            [Float32(a).ir_value(loc=loc, ip=ip)],
            "add.rn.f32 $0, $1, 0f3F800000;",
            "=f,f",
            has_side_effects=True,
            is_align_stack=False,
            asm_dialect=llvm.AsmDialect.AD_ATT,
        )
    )


'''
METHOD='''    @cute.jit
    def apply_diagnostic_oneadd_convert(
        self,
        acc_S_row: cute.Tensor,
        acc_S_row_converted: cute.Tensor,
    ):
        frg_tile = 32
        assert cute.size(acc_S_row) % frg_tile == 0
        acc_S_row_frg = cute.logical_divide(acc_S_row, cute.make_layout(frg_tile))
        acc_S_row_converted_frg = cute.logical_divide(
            acc_S_row_converted, cute.make_layout(frg_tile)
        )
        for j in cutlass.range_constexpr(cute.size(acc_S_row) // frg_tile):
            for k in cutlass.range_constexpr(frg_tile):
                acc_S_row_frg[k, j] = diagnostic_add_one_f32(acc_S_row_frg[k, j])
            if cutlass.const_expr(acc_S_row_converted.element_type.width == 8):
                utils.cvt_fp8(acc_S_row_frg[None, j], acc_S_row_converted_frg[None, j])
            else:
                acc_S_row_converted_frg[None, j].store(
                    acc_S_row_frg[None, j].load().to(acc_S_row_converted.element_type)
                )

'''

def once(source,old,new):
    assert source.count(old)==1,old[:100]
    return source.replace(old,new)

def transform(kernel,softmax):
    start=kernel.index('    @cute.jit\n    def softmax_step(')
    end=kernel.index('    @cute.jit\n    def correction_loop(',start)
    step=kernel[start:end]
    max_old='''        if const_expr(hw_row_max is not None and mask_fn is None):
            row_max, acc_scale = softmax.update_row_max_precomputed(
                hw_row_max, is_first
            )
        else:
            row_max, acc_scale = softmax.update_row_max(tSrS_t2r.load(), is_first)
'''
    max_new='''        if const_expr(self.blockscaled and not is_first):
            # Diagnostic steady state: freeze row_max and normalization sum.
            row_max = softmax.row_max[0]
            acc_scale = Float32(1.0)
        else:
'''+''.join('    '+line+'\n' for line in max_old.splitlines())
    step=once(step,max_old,max_new)
    step=once(step,'        softmax.scale_subtract_rowmax(tSrS_t2r, row_max)\n',
        '        if const_expr(not self.blockscaled or is_first):\n            softmax.scale_subtract_rowmax(tSrS_t2r, row_max)\n')
    exp_old='''        softmax.apply_exp2_convert(
            tSrS_t2r,
            tSrP_r2t,
            ex2_emu_freq=self.ex2_emu_freq,
            ex2_emu_start_frg=self.ex2_emu_start_frg,
        )
'''
    exp_new='''        if const_expr(self.blockscaled and not is_first):
            softmax.apply_diagnostic_oneadd_convert(tSrS_t2r, tSrP_r2t)
        else:
'''+''.join('    '+line+'\n' for line in exp_old.splitlines())
    step=once(step,exp_old,exp_new)
    step=once(step,'        if const_expr(self.unroll_kv):\n            softmax.update_row_sum',
        '        if const_expr(self.unroll_kv and (not self.blockscaled or is_first)):\n            softmax.update_row_sum')
    step=once(step,'        if const_expr(not self.unroll_kv):\n            softmax.update_row_sum',
        '        if const_expr(not self.unroll_kv and (not self.blockscaled or is_first)):\n            softmax.update_row_sum')
    new_kernel=kernel[:start]+step+kernel[end:]
    new_softmax=once(softmax,'E4M3_MAX_NORM_RCP = 1.0 / 448.0\n',HELPER+'E4M3_MAX_NORM_RCP = 1.0 / 448.0\n')
    new_softmax=once(new_softmax,'    @cute.jit\n    def apply_exp2_convert(\n',METHOD+'    @cute.jit\n    def apply_exp2_convert(\n')
    ast.parse(new_kernel);ast.parse(new_softmax)
    # In-order synchronization and all data-movement call sites must survive
    # source transformation byte-for-byte. This is not a compiled-SASS proof.
    tokens=('pipeline_', 'sm_stats_barrier.', 'cute.copy(', 'cute.arch.fence_', 'cute.arch.barrier_', 'cute.arch.sync_warp(')
    synchronization=lambda s:[line.strip() for line in s.splitlines() if any(t in line for t in tokens) and not line.lstrip().startswith('#')]
    assert synchronization(kernel)==synchronization(new_kernel)
    assert kernel.count('self.is_sm103')==new_kernel.count('self.is_sm103')
    return new_kernel,new_softmax

def validate(root):
    m=json.loads((root/'manifest.json').read_text())
    assert m['status']=='CPU_ONEADD_SOURCE_READY_RUNTIME_PENDING'
    for arm in ('matched_sw32_native','oneadd_keep_loads'):
        base=root/arm/'lp_fa4'
        files={p.relative_to(base).as_posix():sha(p.read_bytes()) for p in base.rglob('*') if p.is_file() and '__pycache__' not in p.parts and p.suffix!='.pyc'}
        assert files==m['arms'][arm]['files']
    base=root/'matched_sw32_native/lp_fa4';changed=root/'oneadd_keep_loads/lp_fa4'
    expect=transform((base/KERNEL).read_text(),(base/SOFTMAX).read_text())
    assert expect==((changed/KERNEL).read_text(),(changed/SOFTMAX).read_text())
    return m

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--sw32-overlay',type=Path,required=True);p.add_argument('--out-dir',type=Path,required=True)
    p.add_argument('--write',action='store_true');p.add_argument('--check-only',action='store_true');a=p.parse_args()
    if a.check_only:
        m=validate(a.out_dir);print(json.dumps(dict(status='CPU_ONEADD_SOURCES_HASHES_PASS',GPU_launches=0,arms=list(m['arms'])),indent=2));return
    if not a.write:print(json.dumps(dict(status='PLAN_ONLY_NO_GPU',arms=['matched_sw32_native','oneadd_keep_loads'],steady='S+1, original FP8 conversion, acc_scale1, frozen initialized sum/max',original_files_changed=False),indent=2));return
    parent=validate_sw32(a.sw32_overlay);assert not a.out_dir.exists();a.out_dir.mkdir(parents=True)
    src=a.sw32_overlay/'sw32/lp_fa4';oldkernel=(src/KERNEL).read_text();oldsoftmax=(src/SOFTMAX).read_text();newkernel,newsoftmax=transform(oldkernel,oldsoftmax)
    record=dict(status='CPU_ONEADD_SOURCE_READY_RUNTIME_PENDING',builder_sha256=sha(Path(__file__).read_bytes()),GPU_launches=0,
        sw32_parent_manifest=str((a.sw32_overlay/'manifest.json').resolve()),sw32_parent_manifest_sha256=sha((a.sw32_overlay/'manifest.json').read_bytes()),
        original_commit=parent['source_commit'],source_sync_and_copy_calls_unchanged=True,arms={},
        interpretation='Source-level whole-softmax diagnostic; recompilation may change schedule/resources. oneadd is deliberately not correct FA. Actual loaded SASS, preserved score loads and MMA work counters remain mandatory.')
    for arm in ('matched_sw32_native','oneadd_keep_loads'):
        target=a.out_dir/arm/'lp_fa4';shutil.copytree(src,target,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
        if arm=='oneadd_keep_loads':
            (target/KERNEL).write_text(newkernel);(target/SOFTMAX).write_text(newsoftmax)
        files={f.relative_to(target).as_posix():sha(f.read_bytes()) for f in sorted(target.rglob('*')) if f.is_file()}
        record['arms'][arm]=dict(import_root=str(target.parent.resolve()),files=files,correct_FA_intended=arm=='matched_sw32_native')
    expected=parent['arms']['sw32']['files'];assert record['arms']['matched_sw32_native']['files']==expected
    assert sorted(k for k,v in record['arms']['oneadd_keep_loads']['files'].items() if v!=expected[k])==sorted([KERNEL,SOFTMAX])
    diff=''
    for name,x,y in ((KERNEL,oldkernel,newkernel),(SOFTMAX,oldsoftmax,newsoftmax)):
        diff+=''.join(difflib.unified_diff(x.splitlines(True),y.splitlines(True),fromfile='matched_sw32_native/'+name,tofile='oneadd_keep_loads/'+name))
    (a.out_dir/'oneadd.patch').write_text(diff);save(a.out_dir/'manifest.json',record);validate(a.out_dir)
    print(json.dumps(dict(status=record['status'],GPU_launches=0,manifest=str(a.out_dir/'manifest.json')),indent=2))

if __name__=='__main__':main()
