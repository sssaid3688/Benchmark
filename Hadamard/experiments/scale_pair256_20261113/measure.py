"""Self-contained verification and the exact formal main-kernel sampling schedule."""
import argparse, hashlib, json, os, pathlib, time
os.environ['NVTE_USE_FAST_MATH'] = '1'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('variant', choices=['baseline', 'pair16', 'pair32'])
parser.add_argument('action', choices=['verify-large', 'verify-small', 'timing', 'ncu'])
parser.add_argument('--shape-index', type=int, choices=[0, 1, 2], default=0)
args = parser.parse_args()
HERE = pathlib.Path(__file__).resolve().parent
RESULTS = HERE / 'results'
RESULTS.mkdir(exist_ok=True)
import torch
import transformer_engine.pytorch
import transformer_engine_torch as tex
from transformer_engine.pytorch import NVFP4Quantizer
library = HERE / 'build' / args.variant / 'libtransformer_engine.so'
assert any(str(library) in s for s in pathlib.Path('/proc/self/maps').read_text().splitlines()
           if 'libtransformer_engine.so' in s), 'Select the private library using LD_PRELOAD'
SHAPES = [('shape1', 170112, 170496), ('shape2', 510336, 510464), ('shape3', 680448, 680448)]
def quantizer():
    q = NVFP4Quantizer(fp4_dtype=tex.DType.kFloat4E2M1, rowwise=False, columnwise=True,
        with_amax_reduction=False, amax_reduction_group=None, with_rht=True,
        with_post_rht_amax=True, with_random_sign_mask=True, stochastic_rounding=False)
    q.optimize_for_gemm = False
    return q
def inputs(old_rows, new_rows):
    x = torch.randn((old_rows, 5120), dtype=torch.bfloat16, device='cuda')
    xp = torch.zeros((new_rows, 5120), dtype=torch.bfloat16, device='cuda')
    xp[:old_rows].copy_(x)
    return x, xp
def sha(t):
    return hashlib.sha256(t.view(torch.uint8).cpu().numpy().tobytes()).hexdigest()
torch.manual_seed(1729)
torch.cuda.manual_seed_all(1729)
if args.action == 'verify-large':
    golden = json.loads((HERE / 'golden_pad.json').read_text())
    results = {}
    for label, old_rows, new_rows in SHAPES:
        x, xp = inputs(old_rows, new_rows)
        q = quantizer()
        old, new = q(x), q(xp)
        torch.cuda.synchronize()
        assert torch.equal(old._columnwise_data, new._columnwise_data[:, :old_rows // 2])
        assert torch.equal(old._columnwise_scale_inv, new._columnwise_scale_inv[:, :old_rows // 16])
        assert bool((new._columnwise_scale_inv[:, old_rows // 16:] == 0).all())
        result = {'data_sha256': sha(new._columnwise_data), 'scale_sha256': sha(new._columnwise_scale_inv)}
        assert all(result[k] == golden[label][k] for k in result), (label, result)
        results[label] = result
        print('VERIFIED', args.variant, label, flush=True)
        del x, xp, q, old, new
        torch.cuda.empty_cache()
    (RESULTS / (args.variant + '_large.json')).write_text(json.dumps(results, indent=2))
elif args.action == 'verify-small':
    cases = [(64,64),(128,64),(128,128),(192,256),(256,192),(384,192),(256,256),
             (512,256),(768,192),(1024,256),(1088,192),(1280,256),(384,5120),(2048,5120)]
    golden = json.loads((HERE / 'golden_small.json').read_text())
    results = {}
    for rows, cols in cases:
        for pattern in ['random', 'zero', 'wide_range']:
            x = torch.randn((rows, cols), dtype=torch.bfloat16, device='cuda')
            if pattern == 'zero': x.zero_()
            elif pattern == 'wide_range':
                x *= torch.logspace(-3, 3, cols, device='cuda', dtype=torch.float32).to(torch.bfloat16)[None, :]
            q = quantizer()
            for _ in range(3): y = q(x)
            torch.cuda.synchronize()
            key = f'{rows}x{cols}_{pattern}'
            # TE can pad the allocation's hidden dimension (e.g. 64 -> 128).
            # Only the logical [hidden, sequence/16] scale region is written.
            result = {'data_sha256': sha(y._columnwise_data),
                      'scale_valid_sha256': sha(y._columnwise_scale_inv[:cols, :rows // 16].contiguous())}
            assert all(result[k] == golden[key][k] for k in result), (key, result)
            results[key] = result
            del x, y, q
            torch.cuda.empty_cache()
    assert len(results) == 42
    (RESULTS / (args.variant + '_small.json')).write_text(json.dumps(results, indent=2))
    print('VERIFIED', args.variant, '42 cases', flush=True)
elif args.action == 'ncu':
    _, old_rows, new_rows = SHAPES[args.shape_index]
    x, xp = inputs(old_rows, new_rows)
    q = quantizer()
    for _ in range(21): y = q(xp)
    torch.cuda.synchronize()
else:
    q = quantizer()
    x = torch.randn((256, 256), dtype=torch.bfloat16, device='cuda')
    y = q(x)
    torch.cuda.synchronize()
    del x, y, q
    torch.cuda.cudart().cudaProfilerStart()
    for label, old_rows, new_rows in SHAPES:
        x, xp = inputs(old_rows, new_rows)
        q = quantizer()
        for rep in range(3):
            for _ in range(100): y = q(xp)
            torch.cuda.synchronize()
            torch.cuda.nvtx.range_push(f'MEASURE_{label}_{args.variant}_rep{rep}')
            for _ in range(300): y = q(xp)
            torch.cuda.synchronize()
            torch.cuda.nvtx.range_pop()
        for rep in range(30):
            time.sleep(0.2)
            for _ in range(3): y = q(xp)
            torch.cuda.synchronize()
            torch.cuda.nvtx.range_push(f'BURST_{label}_{args.variant}_rep{rep}')
            y = q(xp)
            torch.cuda.synchronize()
            torch.cuda.nvtx.range_pop()
        print(args.variant, label, 'FORMAL_KERNEL_SAMPLES=930', flush=True)
        del x, xp, q, y
        torch.cuda.empty_cache()
    torch.cuda.cudart().cudaProfilerStop()
