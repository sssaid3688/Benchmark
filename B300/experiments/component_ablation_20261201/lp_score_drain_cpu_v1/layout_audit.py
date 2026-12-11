"""Compile host-only static layout calculations; no GPU kernel launch."""
import cutlass
import cutlass.cute as cute
import cutlass.utils.blackwell_helpers as helper
import cutlass.utils.blockscaled_layout as block
from cutlass.cute.nvgpu import tcgen05 as tc

@cute.jit
def inspect_layouts():
    qk=helper.make_blockscaled_trivial_tiled_mma(cutlass.Float8E4M3FN,tc.OperandMajorMode.K,tc.OperandMajorMode.K,cutlass.Float8E8M0FNU,32,tc.CtaGroup.ONE,(128,128))
    pv=helper.make_blockscaled_trivial_tiled_mma(cutlass.Float8E4M3FN,tc.OperandMajorMode.K,tc.OperandMajorMode.MN,cutlass.Float8E8M0FNU,32,tc.CtaGroup.ONE,(128,128),tc.OperandSource.TMEM)
    for i in cutlass.range_constexpr(2):
        mma=qk if i==0 else pv
        sa=block.make_smem_layout_sfa(mma,(128,128,128),32,1)
        sb=block.make_smem_layout_sfb(mma,(128,128,128),32,1)
        a=block.make_tmem_layout_sfa(mma,(128,128,128),32,cute.slice_(sa,(None,None,None,0)))
        b=block.make_tmem_layout_sfb(mma,(128,128,128),32,cute.slice_(sb,(None,None,None,0)))
        ta=cute.make_tensor(cute.make_ptr(cutlass.Float8E8M0FNU,0,mem_space=cute.AddressSpace.tmem,assumed_align=16),a)
        tb=cute.make_tensor(cute.make_ptr(cutlass.Float8E8M0FNU,0,mem_space=cute.AddressSpace.tmem,assumed_align=16),b)
        ca=tc.find_tmem_tensor_col_offset(ta)
        cb=tc.find_tmem_tensor_col_offset(tb)
        print('LAYOUT',i,a,b,'COLS',ca,cb)
        assert ca+cb<=32

if __name__=='__main__':
    cute.compile(inspect_layouts,options='--gpu-arch=sm_103a')
    print('HOST_LAYOUT_COMPILE_COMPLETE_NO_GPU_LAUNCH')
