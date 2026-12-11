"""CPU-only source overlay for sparse B300 FA globaltimer timeline capture.

Does not modify input files, build, or launch CUDA. Use --check-only with local
snapshot overrides to validate patch anchors without writing any files.
"""
import argparse
import difflib
import hashlib
import json
from pathlib import Path


MAIN_NAME = 'sm100_fmha_fwd_mainloop_mxfp8_n128_pvmx.hpp'
LOAD_NAME = 'sm100_fmha_load_tma_mxfp8_n128.hpp'
HOST_NAME = 'b200_blackwell_fmha.cu'


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def once(text, old, new):
    assert text.count(old) == 1, (text.count(old), old[:180])
    return text.replace(old, new, 1)


HEADER = r'''#pragma once
// Generated sparse timeline overlay. Ordinary runs only; no SourceCounters.
#if defined(MXFP8_TIMELINE_PROBE)
#if !defined(FMHA_2CTA) || !defined(MXFP8_2SM_N128SINGLE) || !defined(MXFP8_M2_COMBO) || !defined(MXFP8_R15_ORVLOG) || !defined(MXFP8_2SM_CREL)
#error "Sparse timeline requires the audited 2SM N128SINGLE/M2_COMBO/R15_ORVLOG/CREL path"
#endif
#if defined(MXFP8_SM12) || defined(MXFP8_OSPLIT) || defined(MXFP8_2SM_DECOUPLE_PERF) || defined(MXFP8_EARLY_S_RELEASE) || defined(MXFP8_E2OFFLOAD) || defined(MXFP8_DROP_KV_PIPE)
#error "Sparse timeline does not cover this alternative pipeline"
#endif
constexpr int kTLCtaBase = @CTA_BASE@;
constexpr int kTLHead = @HEAD@;
constexpr int kTLBatch = @BATCH@;
constexpr int kTLFirst = @FIRST@;
constexpr int kTLCount = @COUNT@;
constexpr int kTLWarpSamples = @WARPS@;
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
'''


def patch_main(text):
    start = text.index('#if defined(MXFP8_TIMELINE_PROBE)\n// One-cluster, performance-only timeline.')
    end = text.index('\n#endif', start) + len('\n#endif')
    text = text[:start] + '#include "../timeline_probe.hpp"' + text[end:]
    start = text.index('#if defined(MXFP8_TIMELINE_PROBE)\nCUTE_DEVICE unsigned long long mxfp8_timeline_clock()')
    end = text.index('\n#endif', start) + len('\n#endif')
    text = text[:start] + '// Timeline definitions live in ../timeline_probe.hpp.\n' + text[end:]
    old = '''      // wait V(k) (held until PV(k) next iter)
      v_index = pipeline_kv_consumer_state.index();
#if !defined(MXFP8_DROP_KV_PIPE)
      pipeline_kv.consumer_wait(pipeline_kv_consumer_state);
#endif
      ++pipeline_kv_consumer_state;'''
    new = old.replace('#if !defined', '      MXFP8_TL_PV(k, 8);  // V(k) ready wait begin\n#if !defined', 1)
    new = new.replace('      ++pipeline_kv_consumer_state;', '      MXFP8_TL_PV(k, 9);  // V(k) ready wait returned\n      ++pipeline_kv_consumer_state;')
    text = once(text, old, new)
    text = once(text, '    // [M3-3 LAGGED CHAIN v2] g1\'s end-of-step chain read',
                '    MXFP8_TL_SM(stage, timeline_tile, 8);  // tail row-sum reduction complete\n\n    // [M3-3 LAGGED CHAIN v2] g1\'s end-of-step chain read')
    text = once(text, '''      pipeline_c.producer_acquire(pipeline_c_producer_state);
    }
#endif

    if (final_call) {''', '''      pipeline_c.producer_acquire(pipeline_c_producer_state);
    }
#endif
    MXFP8_TL_SM(stage, timeline_tile, 9);  // chain/backpressure waits returned

    if (final_call) {''')
    # Restrict all following edits to the native correction loop, not OSPLIT or epilogue.
    start = text.index('  correction(\n')
    prefix, corr = text[:start], text[start:]
    corr = once(corr, '''    for (int t = 1; t < mask_tile_count; ++t) {

#ifndef MXFP8_2SM_DECOUPLE_PERF
      pipeline_s0_c.consumer_wait(pipeline_s0_c_consumer_state);
#endif

      Tensor tTMEM_LOADVrS''', '''    for (int t = 1; t < mask_tile_count; ++t) {

      MXFP8_TL_CORR(t, 0);
#ifndef MXFP8_2SM_DECOUPLE_PERF
      pipeline_s0_c.consumer_wait(pipeline_s0_c_consumer_state);
#endif
      MXFP8_TL_CORR(t, 1);

      Tensor tTMEM_LOADVrS''')
    corr = once(corr, '      loadv_stats_col(uint32_t((t & 1) ? 128u : 0u), tTMEM_LOADVrS);',
                '      loadv_stats_col(uint32_t((t & 1) ? 128u : 0u), tTMEM_LOADVrS);\n      MXFP8_TL_CORR(t, 2);')
    corr = once(corr, '      const bool m2_need_rescale = __any_sync(0xffffffffu, m2_old_max != m2_new_max);',
                '      const bool m2_need_rescale = __any_sync(0xffffffffu, m2_old_max != m2_new_max);\n      MXFP8_TL_CORR_FLAG(t, m2_need_rescale);')
    corr = once(corr, '''      cutlass::arch::fence_view_async_tmem_load();
      pipeline_s0_c.consumer_release(pipeline_s0_c_consumer_state);
#endif''', '''      cutlass::arch::fence_view_async_tmem_load();
      pipeline_s0_c.consumer_release(pipeline_s0_c_consumer_state);
      MXFP8_TL_CORR(t, 3);
#endif''')
    corr = once(corr, '''      pipeline_o.consumer_wait(pipeline_o_consumer_state);
#if defined(MXFP8_ROLE_DELAY_PROBE)''', '''      MXFP8_TL_CORR(t, 4);
      pipeline_o.consumer_wait(pipeline_o_consumer_state);
      MXFP8_TL_CORR(t, 5);
#if defined(MXFP8_ROLE_DELAY_PROBE)''')
    corr = once(corr, '''#if defined(MXFP8_R15_ORVLOG)
        // [r15 ORVLOG] rescale IS taken''', '''        MXFP8_TL_CORR(t, 6);
#if defined(MXFP8_R15_ORVLOG)
        // [r15 ORVLOG] rescale IS taken''')
    corr = once(corr, '''        correction_rescale(scale, corr_tmem_o);
#endif
        cutlass::arch::fence_view_async_tmem_store();
      }

#if !defined(MXFP8_2SM_DECOUPLE_PERF) && !defined(MXFP8_2SM_CREL)''', '''        correction_rescale(scale, corr_tmem_o);
#endif
        cutlass::arch::fence_view_async_tmem_store();
        MXFP8_TL_CORR(t, 7);
      }

#if !defined(MXFP8_2SM_DECOUPLE_PERF) && !defined(MXFP8_2SM_CREL)''')
    corr = once(corr, '''      pipeline_o.consumer_release(pipeline_o_consumer_state);
      ++pipeline_o_consumer_state;

#ifdef MXFP8_E2OFFLOAD_V2''', '''      pipeline_o.consumer_release(pipeline_o_consumer_state);
      MXFP8_TL_CORR(t, 8);
      ++pipeline_o_consumer_state;

#ifdef MXFP8_E2OFFLOAD_V2''')
    return prefix + corr


def patch_load(text):
    text = once(text, 'namespace cutlass::fmha::collective {',
                '#include "../timeline_probe.hpp"\n\nnamespace cutlass::fmha::collective {')
    start = text.index('    // loop:\n    mask_tile_count -= 1;')
    prefix, loop = text[:start], text[start:]
    acquire = '''#if !defined(MXFP8_DROP_KV_PIPE)
      pipeline_kv.producer_acquire(pipeline_kv_producer_state);
#endif'''
    assert loop.count(acquire) == 2
    chunks = loop.split(acquire)
    assert len(chunks) == 3
    loop = chunks[0] + '      MXFP8_TL_LOAD(k_index, 0);\n' + acquire + '\n      MXFP8_TL_LOAD(k_index, 1);'
    loop += chunks[1] + '      MXFP8_TL_LOAD(k_index, 4);\n' + acquire + '\n      MXFP8_TL_LOAD(k_index, 5);' + chunks[2]
    assert loop.count('      if (lane_predicate) {') == 2
    a, b, c = loop.split('      if (lane_predicate) {')
    loop = a + '      MXFP8_TL_LOAD(k_index, 2);\n      if (lane_predicate) {' + b
    loop += '      MXFP8_TL_LOAD(k_index, 6);\n      if (lane_predicate) {' + c
    end = '      }\n      ++pipeline_kv_producer_state;'
    assert loop.count(end) == 2
    a, b, c = loop.split(end)
    loop = a + '      }\n      MXFP8_TL_LOAD(k_index, 3);\n      ++pipeline_kv_producer_state;' + b
    loop += '      }\n      MXFP8_TL_LOAD(k_index, 7);\n      ++pipeline_kv_producer_state;' + c
    return prefix + loop


HOST_CLEAR = '''#if defined(MXFP8_TIMELINE_PROBE)
  void* tl_ptr = nullptr;
  cudaGetSymbolAddress(&tl_ptr, g_tl2_stamps);
  cudaMemset(tl_ptr, 0, sizeof(g_tl2_stamps));
  cudaGetSymbolAddress(&tl_ptr, g_tl2_smid);
  cudaMemset(tl_ptr, 0xff, sizeof(g_tl2_smid));
  cudaGetSymbolAddress(&tl_ptr, g_tl2_corr_flag);
  cudaMemset(tl_ptr, 0, sizeof(g_tl2_corr_flag));
#endif'''

HOST_READ = '''#if defined(MXFP8_TIMELINE_PROBE)
  cudaError_t tl_status = cudaDeviceSynchronize();
  if (tl_status != cudaSuccess) {
    std::cerr << "TL2,ERROR," << cudaGetErrorString(tl_status) << '\\n';
    return 1;
  }
  unsigned long long h_tl[2][kTLRoles][kTLCount][kTLSlots] = {};
  unsigned h_smid[2][kTLRoles] = {};
  unsigned h_flag[2][4][kTLCount] = {};
  cudaMemcpyFromSymbol(h_tl, g_tl2_stamps, sizeof(h_tl));
  cudaMemcpyFromSymbol(h_smid, g_tl2_smid, sizeof(h_smid));
  cudaMemcpyFromSymbol(h_flag, g_tl2_corr_flag, sizeof(h_flag));
  std::cout << "TL2,META,ns," << kTLCtaBase << ',' << kTLHead << ',' << kTLBatch
            << ',' << kTLFirst << ',' << kTLCount << ',' << kTLWarpSamples << '\\n';
  for (int c = 0; c < 2; ++c) {
    for (int r = 0; r < kTLRoles; ++r) {
      if (h_smid[c][r] != 0xffffffffu)
        std::cout << "TL2,SMID," << c << ',' << r << ',' << h_smid[c][r] << '\\n';
      for (int t = 0; t < kTLCount; ++t) {
        if (r >= 10 && r < 14 && h_flag[c][r-10][t])
          std::cout << "TL2,RESCALE," << c << ',' << r << ',' << (t+kTLFirst)
                    << ',' << (h_flag[c][r-10][t]-1) << '\\n';
        for (int s = 0; s < kTLSlots; ++s) {
          // Conditional stamps can be left over from an earlier warmup. Never emit them when skipped.
          if (r >= 10 && r < 14 && (s == 6 || s == 7) && h_flag[c][r-10][t] != 2) continue;
          if (h_tl[c][r][t][s])
            std::cout << "TL2,STAMP," << c << ',' << r << ',' << (t+kTLFirst)
                      << ',' << s << ',' << h_tl[c][r][t][s] << '\\n';
        }
      }
    }
  }
#endif'''


def patch_host(text):
    start = text.index('#if defined(MXFP8_TIMELINE_PROBE)\n  void* tl_qk_ptr')
    end = text.index('\n#endif', start) + len('\n#endif')
    text = text[:start] + HOST_CLEAR + text[end:]
    start = text.index('#if defined(MXFP8_TIMELINE_PROBE)\n  cudaDeviceSynchronize();\n  unsigned long long h_qk')
    end = text.index('\n#endif', start) + len('\n#endif')
    text = text[:start] + HOST_READ + text[end:]
    assert 'g_tl_qk' not in text and 'g_tl_sm' not in text and 'g_tl_pv' not in text
    return text


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--source-dir', type=Path, default=Path('/workspace/oyhj/Bench/Benchmark_b300_ldred_model/B300/b200_blackwell_fmha_mxfp8'))
    ap.add_argument('--mainloop', type=Path, help='Optional input snapshot override')
    ap.add_argument('--loader', type=Path, help='Optional input snapshot override')
    ap.add_argument('--host', type=Path, help='Optional input snapshot override')
    ap.add_argument('--out-dir', type=Path, default=Path(__file__).resolve().parent / 'timeline_overlay')
    ap.add_argument('--first-tile', type=int, default=8)
    ap.add_argument('--tile-count', type=int, default=16)
    ap.add_argument('--cta-base', type=int, default=0)
    ap.add_argument('--head', type=int, default=0)
    ap.add_argument('--batch', type=int, default=0)
    ap.add_argument('--warp-samples', type=int, choices=[1, 4], default=1)
    ap.add_argument('--check-only', action='store_true')
    args = ap.parse_args()
    assert args.first_tile >= 0 and 1 <= args.tile_count <= 64
    assert args.cta_base >= 0 and args.cta_base % 2 == 0 and args.head >= 0 and args.batch >= 0
    paths = {
        'collective/' + MAIN_NAME: args.mainloop or args.source_dir / 'collective' / MAIN_NAME,
        'collective/' + LOAD_NAME: args.loader or args.source_dir / 'collective' / LOAD_NAME,
        HOST_NAME: args.host or args.source_dir / HOST_NAME,
    }
    originals = {k: v.read_text(encoding='utf-8') for k, v in paths.items()}
    outputs = {
        'collective/' + MAIN_NAME: patch_main(originals['collective/' + MAIN_NAME]),
        'collective/' + LOAD_NAME: patch_load(originals['collective/' + LOAD_NAME]),
        HOST_NAME: patch_host(originals[HOST_NAME]),
    }
    header = HEADER
    for k, v in dict(CTA_BASE=args.cta_base, HEAD=args.head, BATCH=args.batch,
                     FIRST=args.first_tile, COUNT=args.tile_count, WARPS=args.warp_samples).items():
        header = header.replace('@' + k + '@', str(v))
    outputs['timeline_probe.hpp'] = header
    files = [dict(path=k, input_path=str(paths[k]) if k in paths else None,
                  input_sha256_normalized_utf8=sha(originals[k]) if k in originals else None,
                  output_sha256_normalized_utf8=sha(v), output_bytes=len(v.encode()))
             for k, v in outputs.items()]
    roles = {0: 'QK_controller', 1: 'PV_controller', 14: 'loader'}
    roles.update({2 + g*4+w: f'softmax_g{g}_warp{w}' for g in range(2) for w in range(4)})
    roles.update({10+w: f'correction_warp{w}' for w in range(4)})
    schema = dict(
        roles=roles,
        qk=['K_wait_begin', 'K_wait_return', 'QK_call_begin', 'S_commit_issued'],
        pv=['O_acquire_begin', 'O_acquire_return', 'P_acquire_begin', 'P_acquire_return',
            'SF_staging_issued', 'PV_call_begin', 'PV_call_return', 'O_commit_issued',
            'V_wait_begin', 'V_wait_return'],
        softmax=['S_wait_begin', 'S_wait_return', 'S_load_fence_and_group_barrier_return', 'exp_begin', 'exp_end',
                 'P_convert_done', 'P_store_fence_issued', 'S_release_issued',
                 'row_sum_tail_done', 'chain_and_corr_acquire_return'],
        correction=['stats_wait_begin', 'stats_wait_return', 'stats_load_issued',
                    'stats_release_issued', 'O_wait_begin', 'O_wait_return',
                    'rescale_body_begin_if_taken', 'rescale_store_fence_if_taken', 'O_release_issued'],
        loader=['K_slot_acquire_begin', 'K_slot_acquire_return', 'K_TMA_issue_begin',
                'K_TMA_and_V_prefetch_issue_end', 'V_slot_acquire_begin', 'V_slot_acquire_return',
                'V_TMA_issue_begin', 'V_TMA_issue_end'],
        output_lines=['TL2,META,ns,cta_base,head,batch,first,count,warp_samples',
                      'TL2,SMID,cta_peer,role,smid', 'TL2,RESCALE,cta_peer,role,tile,0_or_1',
                      'TL2,STAMP,cta_peer,role,tile,slot,integer_ns'])
    result = dict(status='SOURCE_OVERLAY_STATIC_ONLY_RUNTIME_PENDING', files=files,
                  sampling=dict(cta_base=args.cta_base, head=args.head, batch=args.batch,
                                first_tile=args.first_tile, tile_count=args.tile_count,
                                warp_samples=args.warp_samples), schema=schema,
                  source_counters=False, gpu_launched=False, compiler_invoked=False,
                  requirements=['Apply overlay only to independent source copy; preserve original baseline',
                                'Build with exact baseline flags plus MXFP8_TIMELINE_PROBE; source checks reject unsupported alternate pipelines',
                                'Audit native SASS timestamp placement and register/spill/resource changes before interpreting intervals',
                                'Validate golden and exact output digests, then quantify independent main-kernel timing perturbation',
                                'Do not use NCU SourceCounters; ordinary launch only for the initial timeline capture',
                                'Missing conditional slots are expected when RESCALE=0; old conditional warmup stamps are suppressed in host output',
                                'globaltimer zero duration means unresolved at sampled resolution, never zero hardware latency',
                                'Commit/load-issue timestamps observe controller progress, not asynchronous completion'])
    if not args.check_only:
        out = args.out_dir.resolve()
        source = args.source_dir.resolve()
        assert not out.exists(), 'Refusing to replace an existing overlay'
        assert source != out and source not in out.parents, 'Overlay must be outside production source tree'
        out.mkdir(parents=True)
        for rel, text in outputs.items():
            dest = out / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(text, encoding='utf-8', newline='\n')
        diff = ''.join(''.join(difflib.unified_diff(originals.get(k, '').splitlines(True),
                                                  v.splitlines(True), fromfile='a/' + k, tofile='b/' + k))
                       for k, v in outputs.items())
        (out / 'timeline_overlay.patch').write_text(diff, encoding='utf-8', newline='\n')
        (out / 'timeline_static_audit.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
