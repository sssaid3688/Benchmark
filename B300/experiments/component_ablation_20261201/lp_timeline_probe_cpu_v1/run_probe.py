#!/usr/bin/env python3
"""Independent LP timeline gate/export/capture. Plan by default; --run enables GPU."""
from __future__ import annotations
import argparse
import hashlib
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
REPO = Path('/workspace/oyhj/ads_model_kernel_library_lp_fa4_b300_20261201')
BASE_DRIVER_SHA = 'c0e27e96be6bdf82eab6a91a2f153b932e06d8e7058aa598c50017097b56b1d2'
ROLES = ['mma0', 'mma1', 'softmax0', 'softmax1', 'corr0', 'corr1']
MMA = ['V_wait_before', 'V_wait_after', 'P_O_wait_before', 'P_O_wait_after',
       'PV_scale_done_submit_before', 'PV_submit_after', 'K_wait_before', 'K_wait_after',
       'Sreuse_wait_before', 'Sreuse_wait_after', 'QK_scale_done_submit_before',
       'QK_submit_after', 'QK_fullwait_before', 'QK_fullwait_after', None, None]
MMA1 = MMA.copy()
for i in (0, 1, 6, 7):
    MMA1[i] = None
SM = ['S_wait_before', 'S_wait_after', 'S_load_drain_done', 'max_stats_published',
      'exp_pack_done', 'P_published', 'rowsum_done_emptywait_before', 'emptywait_after'] + [None] * 8
CORR = ['stats_wait_before', 'stats_wait_after', 'scale_ballot_done', 'conditional_body_before',
        'conditional_body_after', 'release_after'] + [None] * 9 + ['body_executed']
EVENTS = dict(zip(ROLES, (MMA, MMA1, SM, SM.copy(), CORR, CORR.copy())))

def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def write(path, value):
    Path(path).write_text(json.dumps(value, indent=2, allow_nan=False) + '\n')

def load_py(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def sample_json(probe, sequence, enabled):
    n = (sequence + 127) // 128
    return {'schema': 'lp_globaltimer_6x2x16x16_v1', 'mode': 'probe' if enabled else 'off',
            'shape': [1, 40, sequence, 128], 'capture_expected': enabled and n >= 48,
            'windows': [[8, 24], [n - 24, n - 8]], 'events': EVENTS,
            'probe': probe.cpu().tolist(),
            'selection': {'cta': 0, 'm_block': 0, 'head': 0, 'batch': 0},
            'selected': {'cta': 0, 'work_block': 0, 'head': 0, 'batch': 0,
                         'threads': [384, 384, 0, 128, 256, 256]},
            'mma_row_semantics': 'row j submits PV(j), then QK(j+1); async submission is not execution duration'}

def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run', action='store_true')
    p.add_argument('--mode', choices=('smoke', 'capture'), default='smoke')
    p.add_argument('--repo', type=Path, default=REPO)
    p.add_argument('--overlay', type=Path, default=HERE / 'overlay')
    p.add_argument('--base-driver', type=Path, default=REPO / 'comparison_b300/bench_lpfa4.py')
    p.add_argument('--out-dir', type=Path, required=True)
    p.add_argument('--sequence', type=int, choices=(8193, 170100, 510300), default=170100)
    p.add_argument('--sequences', type=int, nargs='+', default=[127, 129, 257, 8193])
    p.add_argument('--variant', choices=('off', 'probe'), default='probe')
    p.add_argument('--accuracy-gate', type=Path)
    p.add_argument('--warmup', type=int, default=10)
    p.add_argument('--samples', type=int, choices=range(1, 4), default=1)
    p.add_argument('--export', action='store_true', help='Export AOT .o plus independent KEEP PTX/cubin artifacts')
    args = p.parse_args()
    if args.warmup != 10:
        p.error('warmup must be 10')
    manifest = json.loads((args.overlay / 'manifest.json').read_text())
    for name, expected in manifest['patched_sha256'].items():
        if sha(args.overlay / 'lp_fa4/cute' / name) != expected:
            raise RuntimeError(f'overlay checksum mismatch: {name}')
    plan = {'mode': args.mode, 'variant': args.variant, 'shape': [1, 40, args.sequence, 128],
            'smoke_sequences': args.sequences, 'warmup': 10, 'samples': args.samples,
            'overlay': str(args.overlay.resolve()), 'export': args.export,
            'new_gate_required': True, 'gpu_run': args.run,
            'forbidden': 'Do not run NCU on this globaltimer probe',
            'metric': 'GPU globaltimer ns; submission and program/wait spans only'}
    if not args.run:
        print(json.dumps(plan, indent=2))
        return
    if args.mode == 'capture' and args.accuracy_gate is None:
        p.error('capture requires this independent driver smoke gate')
    if args.out_dir.exists():
        raise FileExistsError(args.out_dir)
    args.out_dir.mkdir(parents=True)
    # All env changes are process-local and reported. No global PYTHONPATH/cache edits.
    if args.export:
        os.environ['CUTE_DSL_KEEP'] = 'ptx,cubin'
        os.environ['CUTE_DSL_DUMP_DIR'] = str(args.out_dir / 'jit_artifacts')
    sys.path.insert(0, str(args.overlay.resolve()))
    if sha(args.base_driver) != BASE_DRIVER_SHA:
        raise RuntimeError('original helper driver checksum changed; do not reuse old gates')
    import torch
    from lp_fa4.cute import mxfp8_flash_attn_varlen_forward, interface
    base = load_py('lp_probe_original_driver_helpers', args.base_driver)
    decoder = load_py('lp_probe_decoder', HERE / 'decode_probe.py')
    args.heads, args.seed, args.distribution = 40, 0, 'normal'
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    identity = {'driver_sha256': sha(__file__), 'original_helper_sha256': sha(args.base_driver),
                'overlay_sha256': manifest['patched_sha256'], 'decoder_sha256': sha(HERE / 'decode_probe.py'),
                'packages': {name: importlib.metadata.version(name) for name in base.PACKAGES},
                'input': {'seed': args.seed, 'distribution': args.distribution, 'heads': 40, 'dim': 128},
                'source_paths': base.installed_sources(),
                'cute_env': {k: v for k, v in os.environ.items() if k.startswith(('CUTE_', 'CUTLASS_', 'LP_FA4', 'FA_'))
                             and k != 'CUTE_DSL_DUMP_DIR'}}
    record = {'identity': identity, 'plan': plan, 'status': 'STARTED', 'rows': [],
              'dump_dir': os.environ.get('CUTE_DSL_DUMP_DIR'),
              'binary_identity_or_resource_equivalence_proven': False}
    write(args.out_dir / 'result.json', record)
    if args.mode == 'capture':
        gate = json.loads(args.accuracy_gate.read_text())
        if gate.get('identity') != identity or gate.get('status') != 'PASS':
            raise RuntimeError('independent smoke gate identity/status mismatch')
        if {x['sequence'] for x in gate['rows'] if x['pass']} != {127, 129, 257, 8193}:
            raise RuntimeError('smoke gate must cover all four required shapes')
        record['gate'] = {'path': str(args.accuracy_gate), 'sha256': sha(args.accuracy_gate)}
    def setup(sequence, enabled):
        original, meta, operands = base.prepare(torch, args, sequence)
        probe = torch.zeros(3072, dtype=torch.int64, device='cuda')
        def fn(flag=enabled):
            return mxfp8_flash_attn_varlen_forward(*operands, meta, meta, broadcast_q=True,
                    return_lse=False, probe_tensor=probe, probe_enabled=flag)[0]
        return original, operands, probe, fn
    def launch_export(fn, sequence, enabled):
        cache = interface._flash_attn_fwd.compile_cache.cache
        before = set(cache)
        out = fn(enabled)
        torch.cuda.synchronize()
        keys = set(cache) - before
        if len(keys) != 1:
            raise RuntimeError(f'expected exactly one fresh forward cache entry: {len(keys)}')
        key = next(iter(keys))
        exported = {'cache_key_repr': repr(key)}
        if args.export:
            path = args.out_dir / f's{sequence}_{"probe" if enabled else "off"}.o'
            cache[key].export_to_c(object_file_path=str(path), function_name='lp_forward')
            exported.update(object_path=str(path), object_bytes=path.stat().st_size, object_sha256=sha(path))
        return out, exported
    if args.mode == 'smoke':
        for sequence in args.sequences:
            original, operands, probe, fn = setup(sequence, False)
            expected = base.reference(torch, *original, chunk=128)
            off, off_export = launch_export(fn, sequence, False)
            off_probe = sample_json(probe, sequence, False)
            _, off_validation = decoder.decode(off_probe)
            probe.zero_()
            on, on_export = launch_export(fn, sequence, True)
            on_probe = sample_json(probe, sequence, True)
            _, on_validation = decoder.decode(on_probe)
            quality = base.quality(torch, on, expected)
            row = {'sequence': sequence, 'off_on_bitwise_equal': bool(torch.equal(off, on)),
                   'against_original_bf16_fp32_reference': quality,
                   'off_probe_validation': off_validation, 'on_probe_validation': on_validation,
                   'off_export': off_export, 'on_export': on_export}
            row['pass'] = row['off_on_bitwise_equal'] and quality['pass'] and off_validation['pass'] and on_validation['pass']
            write(args.out_dir / f's{sequence}_off_probe.json', off_probe)
            write(args.out_dir / f's{sequence}_probe.json', on_probe)
            record['rows'].append(row)
            write(args.out_dir / 'result.json', record)
            print(json.dumps({'sequence': sequence, 'pass': row['pass'], 'cosine': quality.get('cosine')}), flush=True)
            del original, operands, probe, fn, expected, off, on
            torch.cuda.empty_cache()
        record['status'] = 'PASS' if all(r['pass'] for r in record['rows']) else 'FAIL'
    else:
        enabled = args.variant == 'probe'
        original, operands, probe, fn = setup(args.sequence, enabled)
        output, exported = launch_export(fn, args.sequence, enabled)
        for _ in range(10):
            output = fn()
        torch.cuda.synchronize()
        if not bool(torch.isfinite(output).all()):
            raise RuntimeError('nonfinite before capture')
        probe.zero_()
        torch.cuda.synchronize()
        cudart = torch.cuda.cudart()
        cudart.cudaProfilerStart()
        try:
            for _ in range(args.samples):
                output = fn()
            torch.cuda.synchronize()
        finally:
            cudart.cudaProfilerStop()
        sampled = sample_json(probe, args.sequence, enabled)
        rows, validation = decoder.decode(sampled)
        write(args.out_dir / 'probe.json', sampled)
        record.update({'export': exported, 'probe_validation': validation,
                       'post_capture_output_finite': bool(torch.isfinite(output).all()),
                       'probe_is_last_launch_only': True, 'captured_calls': args.samples})
        record['status'] = 'PASS' if validation['pass'] and record['post_capture_output_finite'] else 'FAIL'
    write(args.out_dir / 'result.json', record)
    print(json.dumps({'status': record['status'], 'result': str(args.out_dir / 'result.json')}), flush=True)
    if record['status'] != 'PASS':
        raise RuntimeError('probe gate failed')

if __name__ == '__main__':
    main()
