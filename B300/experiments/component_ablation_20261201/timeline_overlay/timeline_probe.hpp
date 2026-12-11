#pragma once
// Generated sparse timeline overlay. Ordinary runs only; no SourceCounters.
#if defined(MXFP8_TIMELINE_PROBE)
#if !defined(FMHA_2CTA) || !defined(MXFP8_2SM_N128SINGLE) || !defined(MXFP8_M2_COMBO) || !defined(MXFP8_R15_ORVLOG) || !defined(MXFP8_2SM_CREL)
#error "Sparse timeline requires the audited 2SM N128SINGLE/M2_COMBO/R15_ORVLOG/CREL path"
#endif
#if defined(MXFP8_SM12) || defined(MXFP8_OSPLIT) || defined(MXFP8_2SM_DECOUPLE_PERF) || defined(MXFP8_EARLY_S_RELEASE) || defined(MXFP8_E2OFFLOAD) || defined(MXFP8_DROP_KV_PIPE)
#error "Sparse timeline does not cover this alternative pipeline"
#endif
constexpr int kTLCtaBase = 0;
constexpr int kTLHead = 0;
constexpr int kTLBatch = 0;
constexpr int kTLFirst = 8;
constexpr int kTLCount = 16;
constexpr int kTLWarpSamples = 1;
constexpr int kTLRoles = 15;
constexpr int kTLSlots = 16;
__device__ unsigned long long g_tl2_stamps[2][kTLRoles][kTLCount][kTLSlots];
__device__ unsigned g_tl2_smid[2][kTLRoles];
// 0 = no write, 1 = no rescale, 2 = rescale. Overwritten every captured tile.
__device__ unsigned g_tl2_corr_flag[2][4][kTLCount];

__device__ __forceinline__ bool mxfp8_tl_selected(int tile) {
  return (int(blockIdx.x) == kTLCtaBase || int(blockIdx.x) == kTLCtaBase + 1) &&
         int(blockIdx.y) == kTLHead && int(blockIdx.z) == kTLBatch &&
         tile >= kTLFirst && tile < kTLFirst + kTLCount;
}
__device__ __forceinline__ void mxfp8_tl_stamp(int role, int tile, int slot) {
  if ((threadIdx.x & 31u) == 0u && mxfp8_tl_selected(tile)) {
    unsigned long long stamp;
    asm volatile("mov.u64 %0, %%globaltimer;" : "=l"(stamp) :: "memory");
    g_tl2_stamps[int(blockIdx.x)-kTLCtaBase][role][tile-kTLFirst][slot] = stamp;
    if (tile == kTLFirst && slot == 0) {
      unsigned smid;
      asm volatile("mov.u32 %0, %%smid;" : "=r"(smid));
      g_tl2_smid[int(blockIdx.x)-kTLCtaBase][role] = smid;
    }
  }
}
__device__ __forceinline__ void mxfp8_tl_corr_flag(int warp, int tile, bool need) {
  if (warp < kTLWarpSamples && (threadIdx.x & 31u) == 0u && mxfp8_tl_selected(tile))
    g_tl2_corr_flag[int(blockIdx.x)-kTLCtaBase][warp][tile-kTLFirst] = 1u + unsigned(need);
}
#define MXFP8_TL_QK(tile_, slot_) mxfp8_tl_stamp(0, int(tile_), int(slot_))
#define MXFP8_TL_PV(tile_, slot_) mxfp8_tl_stamp(1, int(tile_), int(slot_))
#define MXFP8_TL_SM(stage_, tile_, slot_) do { \
  if ((thread_idx / 32) < kTLWarpSamples) \
    mxfp8_tl_stamp(2 + int(stage_) * 4 + thread_idx / 32, int(tile_), int(slot_)); \
} while (0)
#define MXFP8_TL_CORR(tile_, slot_) do { \
  if ((thread_idx / 32) < kTLWarpSamples) \
    mxfp8_tl_stamp(10 + thread_idx / 32, int(tile_), int(slot_)); \
} while (0)
#define MXFP8_TL_CORR_FLAG(tile_, need_) mxfp8_tl_corr_flag(thread_idx / 32, int(tile_), bool(need_))
#define MXFP8_TL_LOAD(tile_, slot_) mxfp8_tl_stamp(14, int(tile_), int(slot_))
#else
#define MXFP8_TL_QK(tile_, slot_) do {} while (0)
#define MXFP8_TL_PV(tile_, slot_) do {} while (0)
#define MXFP8_TL_SM(stage_, tile_, slot_) do {} while (0)
#define MXFP8_TL_CORR(tile_, slot_) do {} while (0)
#define MXFP8_TL_CORR_FLAG(tile_, need_) do {} while (0)
#define MXFP8_TL_LOAD(tile_, slot_) do {} while (0)
#endif
