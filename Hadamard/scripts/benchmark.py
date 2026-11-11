#!/usr/bin/env python3
"""Default-AMAX Hadamard small-shape benchmark; --nsys measures individual kernels."""
import argparse
import hashlib
import os
import statistics

SHAPES = [("shape8", 8192, 2048), ("shape5", 8192, 4096), ("shape9", 16384, 2048)]


def make_quantizer():
    from transformer_engine.pytorch import NVFP4Quantizer
    import transformer_engine_torch as tex
    q = NVFP4Quantizer(
        fp4_dtype=tex.DType.kFloat4E2M1, rowwise=False, columnwise=True,
        with_amax_reduction=False, amax_reduction_group=None,
        with_rht=True, with_post_rht_amax=True, with_random_sign_mask=True,
        stochastic_rounding=False,
    )
    q.optimize_for_gemm = False
    return q


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shape-idx", type=int, choices=range(3))
    parser.add_argument("--fm", type=int, choices=[1], default=1)
    parser.add_argument("--warmup", type=int, default=5)
    parser.add_argument("--iters", type=int, default=30)
    parser.add_argument("--nsys", action="store_true")
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.warmup < 0 or args.iters <= 0:
        parser.error("--warmup must be nonnegative and --iters must be positive")
    if args.nsys and args.shape_idx is None:
        parser.error("--nsys requires --shape-idx")
    os.environ["NVTE_USE_FAST_MATH"] = "1"
    import torch
    torch.cuda.set_device(0)
    if args.verify:
        for idx, (_, m, k) in enumerate(SHAPES):
            for seed in (17, 91, 0):
                torch.manual_seed(seed)
                x = (torch.zeros((m, k), device="cuda", dtype=torch.bfloat16) if seed == 0
                     else torch.randn((m, k), device="cuda", dtype=torch.bfloat16))
                y = make_quantizer()(x)
                digests = [
                    hashlib.sha256(a.detach().contiguous().view(torch.uint8).cpu().numpy().tobytes()).hexdigest()
                    for a in (y._columnwise_data, y._columnwise_scale_inv)
                ]
                print("DIGEST", idx, seed, *digests, flush=True)
        return
    for idx in ([args.shape_idx] if args.shape_idx is not None else range(3)):
        name, m, k = SHAPES[idx]
        torch.manual_seed(17)
        x = torch.randn((m, k), device="cuda", dtype=torch.bfloat16)
        q = make_quantizer()
        for _ in range(args.warmup):
            q(x)
        torch.cuda.synchronize()
        if args.nsys:
            torch.cuda.nvtx.range_push(f"{name}_fm1")
            for _ in range(args.iters):
                q(x)
            torch.cuda.synchronize()
            torch.cuda.nvtx.range_pop()
            print("DONE", idx, m, k, flush=True)
        else:
            samples = []
            for _ in range(5):
                start, end = torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True)
                start.record()
                for _ in range(args.iters):
                    q(x)
                end.record()
                torch.cuda.synchronize()
                samples.append(start.elapsed_time(end) * 1000 / args.iters)
            print(f"{m}x{k}: {statistics.median(samples):.3f} us/call "
                  "(CUDA event: AMAX + main kernel + launch gaps)", flush=True)


if __name__ == "__main__":
    main()
