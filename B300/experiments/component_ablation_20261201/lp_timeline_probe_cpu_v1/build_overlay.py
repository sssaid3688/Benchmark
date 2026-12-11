#!/usr/bin/env python3
"""CPU-only, pinned-source builder. Never imports torch/CuTe or starts CUDA."""
from __future__ import annotations
import argparse
import ast
import hashlib
import json
from pathlib import Path
import shutil

EXPECTED = {
    'flash_fwd_sm100.py': '13a0d60b47a5a21743f3a536d9cfb9d4c5afa01ac7b99cb0b65efce9822565ed',
    'interface.py': '5c9cee62ebded611151dc1315e13144c64cd20e628e2c117bc34e7e14372b3ef',
    'mxfp8.py': '1716eba8743bbda4407eb28b2a64a4a1392570bf1c06ca4a6efe7ee79c2d2574',
}

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def one(s, old, new):
    if s.count(old) != 1:
        raise RuntimeError(f'anchor expected once, got {s.count(old)}: {old[:110]!r}')
    return s.replace(old, new, 1)

def region(s, name, transform):
    start = s.index('    def ' + name + '(')
    end = s.find('\n    @', start)
    if end < 0:
        end = len(s)
    return s[:start] + transform(s[start:end]) + s[end:]

def add_arg(s):
    return one(s, '        tile_scheduler=None,\n', '        tile_scheduler=None,\n        mProbe=None,\n')

def stamp(indent, role, j, slot, block='m_block', value='None'):
    return ' ' * indent + f'self._timeline_stamp(mProbe, {role}, {j}, {slot}, {block}, head_idx, batch_idx, {value})\n'

HELPER = '''    @cute.jit
    def _timeline_stamp(self, mProbe, role, j, slot, work_block, head_idx, batch_idx, value=None):
        # This is deliberately not a synchronization operation. Audit the generated
        # SASS order and measure on/off perturbation before interpreting durations.
        if const_expr(self.timeline_probe_enabled and self.timeline_probe_n >= 48):
            tid = cute.arch.thread_idx()[0]
            selected_tid = Int32(384)
            if role >= 2:
                selected_tid = (role - 2) * 128
            if role >= 4:
                selected_tid = Int32(256)
            if (cute.arch.block_idx()[0] == 0 and tid == selected_tid
                    and work_block == 0 and head_idx == 0 and batch_idx == 0):
                for window in cutlass.range_constexpr(2):
                    first = 8 if const_expr(window == 0) else self.timeline_probe_n - 24
                    if j >= first and j < first + 16:
                        offset = ((role * 2 + window) * 16 + (j - first)) * 16 + slot
                        if const_expr(value is None):
                            mProbe[offset] = cute.arch.globaltimer()
                        else:
                            mProbe[offset] = Int64(value)

'''

def patch_kernel(s):
    s = one(s, 'class FlashAttentionForwardSm100:\n',
            'class FlashAttentionForwardSm100:\n    timeline_probe_enabled = False\n    timeline_probe_n = 0\n')
    s = one(s, '        # Always keep stream as the last parameter',
            '        mProbe: Optional[cute.Tensor] = None,\n        # Always keep stream as the last parameter')
    s = one(s, '            head_divmod,\n        ).launch(', '            head_divmod,\n            mProbe,\n        ).launch(')
    s = region(s, 'kernel', lambda x: one(x, '        head_divmod=None,\n', '        head_divmod=None,\n        mProbe=None,\n'))
    # Route only to the three sampled roles; loader and epilogue are unchanged.
    def route(x):
        for call in ('self.mma(', 'softmax_loop = partial(', 'self.correction_loop('):
            a = x.index(call)
            b = x.index('                tile_scheduler=tile_scheduler,\n', a)
            b += len('                tile_scheduler=tile_scheduler,\n')
            x = x[:b] + '                mProbe=mProbe,\n' + x[b:]
        return x
    s = region(s, 'kernel', route)
    for name in ('mma', 'softmax_loop', 'correction_loop'):
        s = region(s, name, add_arg)
    s = region(s, 'softmax_loop', lambda x: one(x, '                softmax=softmax,\n',
                     '                softmax=softmax,\n                mProbe=mProbe,\n'))
    s = region(s, 'softmax_step', lambda x: one(x, '        is_first_persistent: bool = False,\n',
                     '        is_first_persistent: bool = False,\n        mProbe=None,\n'))

    def mma(x):
        a = x.index('                for i in cutlass.range(block_loop_count, unroll=1):')
        b = x.index('                    if const_expr(self.external_mx):\n                        s_full_producer_phase ^= 1', a)
        t = x[a:b]
        t = one(t, '\n                    pipeline_kv.consumer_wait(mma_kv_consumer_state)\n',
                '\n' + stamp(20, '0', 'i', 0) + '                    pipeline_kv.consumer_wait(mma_kv_consumer_state)\n' + stamp(20, '0', 'i', 1))
        old = '                        pipeline_s_p_o.producer_acquire_w_index_phase(stage, P_full_O_rescaled_phase)\n'
        t = one(t, old, stamp(24, 'stage', 'i', 2) + old + stamp(24, 'stage', 'i', 3))
        old = '                            sm100_utils.gemm_blockscaled(\n                                tiled_mma_pv,'
        t = one(t, old, stamp(28, 'stage', 'i', 4) + old)
        old = '                        # Don\'t need to signal O_full to the correction warps'
        t = one(t, old, stamp(24, 'stage', 'i', 5) + old)
        old = '                            pipeline_kv.consumer_wait(mma_kv_consumer_state)\n'
        t = one(t, old, stamp(28, 'stage', 'i', 6) + old + stamp(28, 'stage', 'i', 7))
        old = '                            if const_expr(self.q_stage == 2):\n                                if stage == 0:'
        t = one(t, old, '                            if const_expr(self.q_stage == 2):\n' + stamp(32, 'stage', 'i', 8) + '                                if stage == 0:')
        old = '                                cute.copy(\n                                    tiled_copy_sfq,'
        t = one(t, old, stamp(32, 'stage', 'i', 9) + old)
        old = '                            sm100_utils.gemm_blockscaled(\n                                tiled_mma_qk,'
        t = one(t, old, stamp(28, 'stage', 'i', 10) + old)
        old = '                        # gemm_Si[stage](tCrB=tSrK[None, None, None, Ki_index])'
        t = one(t, old, stamp(24, 'stage', 'i', 11) + old)
        old = '                            pipeline_s_p_o.sync_object_full.wait(\n                                stage, s_full_producer_phase\n                            )\n'
        t = one(t, old, stamp(28, 'stage', 'i', 12) + old + stamp(28, 'stage', 'i', 13))
        return x[:a] + t + x[b:]
    s = region(s, 'mma', mma)

    def softmax(x):
        def st(slot):
            return stamp(8, '2 + stage', 'self.timeline_probe_n - 1 - n_block', slot, 'm_block // self.q_stage')
        old = '        pipeline_s_p_o.consumer_wait_w_index_phase(stage, mma_si_consumer_phase)\n'
        x = one(x, old, st(0) + old + st(1))
        old = '        # tSrS_t2r = copy_utils.load_t2r(thr_tmem_load, tScS_shape, tStS_t2r)'
        x = one(x, old, st(2) + old)
        old = '        sm_stats_barrier.arrive_w_index(index=stage * 4 + warp_idx)\n'
        x = one(x, old, old + st(3))
        old = '        # Sequence barrier arrive\n'
        x = one(x, old, st(4) + old)
        old = '        if const_expr(self.unroll_kv):\n            softmax.update_row_sum(tSrS_t2r.load(), acc_scale, is_first)\n'
        x = one(x, old, st(5) + old)
        old = '        pipeline_sm_stats.producer_acquire_w_index_phase(stage, sm_stats_producer_phase)\n'
        x = one(x, old, st(6) + old + st(7))
        return x
    s = region(s, 'softmax_step', softmax)

    def correction(x):
        def st(slot, value='None'):
            return stamp(24, '4 + stage', 'i + 1', slot, value=value)
        old = '                        sm_stats_barrier.arrive_and_wait_w_index(index=stage * 4 + warp_idx)\n'
        x = one(x, old, st(0) + old + st(1))
        old = '                        should_rescale = cute.arch.vote_ballot_sync(scale < 1.0) != 0\n'
        x = one(x, old, old + st(2) + st(15, '0'))
        old = '                        if should_rescale:\n                            self.correction_rescale(thr_mma_pv, tOtO[None, None, None, stage], tidx, scale)\n'
        x = one(x, old, st(3) + '                        if should_rescale:\n' + stamp(28, '4 + stage', 'i + 1', 15, value='1') + '                            self.correction_rescale(thr_mma_pv, tOtO[None, None, None, stage], tidx, scale)\n' + st(4))
        old = '                        pipeline_sm_stats.consumer_release_w_index(self.q_stage - 1 - stage)\n'
        x = one(x, old, old + st(5))
        return x
    s = region(s, 'correction_loop', correction)
    s = one(s, '    @cute.jit\n    def __call__(', HELPER + '    @cute.jit\n    def __call__(')
    return s

def patch_interface_body(s):
    s = one(s, '    cpu_cu_seqlens_k: Optional[torch.Tensor] = None,\n',
            '    cpu_cu_seqlens_k: Optional[torch.Tensor] = None,\n    probe_tensor: Optional[torch.Tensor] = None,\n    probe_enabled: bool = False,\n')
    pos = s.index('    compile_key = (', s.index('def _flash_attn_fwd('))
    guard = '''    if probe_tensor is not None:
        if not (external_mx and broadcast_q and arch == 103 and (q_stage == 2 or max_seqlen_k < 48 * 128)
                and not causal and not local and not use_block_sparsity and num_splits == 1):
            raise ValueError("timeline probe supports only B300 broadcast external MX dual-Q dense noncausal")
        if probe_tensor.dtype != torch.int64 or probe_tensor.ndim != 1 or probe_tensor.numel() != 3072:
            raise ValueError("timeline probe must be int64[3072]")
        if not probe_tensor.is_contiguous() or probe_tensor.device != v.device:
            raise ValueError("timeline probe must be contiguous on the input device")
        if tuple(cu_seqlens_q.shape) != (2,) or tuple(cu_seqlens_k.shape) != (2,):
            raise ValueError("timeline probe requires B1")
    elif probe_enabled:
        raise ValueError("probe_enabled requires a real probe buffer")
    timeline_probe_n = (int(max_seqlen_k) + 127) // 128 if probe_tensor is not None else 0

'''
    s = s[:pos] + guard + s[pos:]
    s = one(s, '        fa_logging.get_fa_log_level(),\n',
            '        fa_logging.get_fa_log_level(),\n        ("timeline_v1", probe_tensor is not None, bool(probe_enabled), timeline_probe_n),\n')
    old = '            compile_args.append(current_stream)\n'
    new = '''            fa_fwd.timeline_probe_enabled = bool(probe_enabled)
            fa_fwd.timeline_probe_n = timeline_probe_n
            if arch // 10 in [10, 11] and not use_dedicated_hd256_kernel:
                compile_args.append(to_cute_tensor(probe_tensor, assumed_align=8))
            compile_args.append(current_stream)
'''
    s = one(s, old, new)
    old = '            _flash_attn_fwd.compile_cache[compile_key](*call_args)\n'
    s = one(s, old, '            if arch // 10 in [10, 11] and not use_dedicated_hd256_kernel:\n                call_args.append(probe_tensor)\n' + old)
    return s

def patch_interface(s):
    a = s.index('def _flash_attn_fwd(')
    b = s.index('\n_flash_attn_fwd.compile_cache', a)
    return s[:a] + patch_interface_body(s[a:b]) + s[b:]

def patch_mxfp8(s):
    a = s.index('def mxfp8_flash_attn_varlen_forward(')
    b = s.index('\ndef mxfp8_flash_attn_varlen_backward(', a)
    t = s[a:b]
    t = one(t, '    return_lse: bool = True,\n', '    return_lse: bool = True,\n    probe_tensor: torch.Tensor | None = None,\n    probe_enabled: bool = False,\n')
    t = one(t, '        cpu_cu_seqlens_k=k_meta.cpu_cu_seqlens,\n',
            '        cpu_cu_seqlens_k=k_meta.cpu_cu_seqlens,\n        probe_tensor=probe_tensor,\n        probe_enabled=probe_enabled,\n')
    return s[:a] + t + s[b:]

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source-package', required=True, type=Path)
    p.add_argument('--output', required=True, type=Path)
    args = p.parse_args()
    source = args.source_package.resolve()
    output = args.output.resolve()
    if output.exists():
        raise FileExistsError(output)
    original = {}
    patched = {}
    for name, digest in EXPECTED.items():
        path = source / 'cute' / name
        if sha(path) != digest:
            raise RuntimeError(f'pinned source mismatch {path}: {sha(path)}')
        original[name] = digest
        transform = {'flash_fwd_sm100.py': patch_kernel, 'interface.py': patch_interface, 'mxfp8.py': patch_mxfp8}[name]
        text = transform(path.read_text(encoding='utf-8'))
        ast.parse(text, filename=name)
        patched[name] = text
    shutil.copytree(source, output / 'lp_fa4', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    for name, text in patched.items():
        (output / 'lp_fa4' / 'cute' / name).write_text(text, encoding='utf-8', newline='\n')
    record = {'status': 'CPU_PATCH_AST_PASS_RUNTIME_UNTESTED', 'source_package': str(source),
              'original_sha256': original, 'patched_sha256': {n: sha(output / 'lp_fa4' / 'cute' / n) for n in EXPECTED},
              'builder_sha256': sha(__file__), 'buffer_words': 3072,
              'roles': ['mma0', 'mma1', 'softmax0', 'softmax1', 'corr0', 'corr1'],
              'shape': [6, 2, 16, 16], 'windows': ['8:24', 'N-24:N-8'],
              'selected': 'CTA0, work m0/head0/batch0; tid384 MMA, tid0/128 softmax, tid256 correction',
              'gpu_run': False}
    (output / 'manifest.json').write_text(json.dumps(record, indent=2) + '\n')
    print(json.dumps(record, indent=2))

if __name__ == '__main__':
    main()
