// Compile-only encoding reference. These kernels are NOT launched: the barrier
// address is a raw runtime argument so both modes have identical operand setup.
#include <cuda_runtime.h>
template<bool Try> __global__ void wait_mode_encoding(unsigned* out,unsigned addr,unsigned phase) {
  unsigned result;
  if constexpr(Try) {
    asm volatile("{.reg .pred p; mbarrier.try_wait.parity.shared::cta.b64 p,[%1],%2,0x989680; selp.u32 %0,1,0,p;}"
                 :"=r"(result):"r"(addr),"r"(phase):"memory");
  } else {
    asm volatile("{.reg .pred p; mbarrier.test_wait.parity.shared::cta.b64 p,[%1],%2; selp.u32 %0,1,0,p;}"
                 :"=r"(result):"r"(addr),"r"(phase):"memory");
  }
  out[threadIdx.x]=result;
}
template __global__ void wait_mode_encoding<true>(unsigned*,unsigned,unsigned);
template __global__ void wait_mode_encoding<false>(unsigned*,unsigned,unsigned);
