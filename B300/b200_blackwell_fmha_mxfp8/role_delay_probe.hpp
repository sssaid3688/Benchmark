#pragma once
// Runtime-only latency injection. Same binary for every role/delay setting.
// Arithmetic and synchronization are preserved; only a clock-dependent wait
// is added. Verify the compiled clock/branch loop before using any result.
#if defined(MXFP8_ROLE_DELAY_PROBE)
__device__ __constant__ unsigned g_mxfp8_delay_cfg[2];
__device__ __forceinline__ void mxfp8_role_delay(unsigned role) {
  if (g_mxfp8_delay_cfg[0] == role) {
    unsigned delay = g_mxfp8_delay_cfg[1];
    if (delay) {
      asm volatile("{ .reg .u32 start, now, elapsed; .reg .pred p;\n"
                   "mov.u32 start, %%clock;\n"
                   "ROLE_DELAY_LOOP: mov.u32 now, %%clock;\n"
                   "sub.u32 elapsed, now, start;\n"
                   "setp.lt.u32 p, elapsed, %0;\n"
                   "@p bra ROLE_DELAY_LOOP; }\n"
                   :: "r"(delay) : "memory");
    }
  }
}
#endif
