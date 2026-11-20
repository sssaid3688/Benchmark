#!/usr/bin/env python3
"""Measure the required row-padding and quantization for logical input shapes."""
import argparse, statistics, torch
import torch.nn.functional as F
import transformer_engine.pytorch
import transformer_engine_torch as tex
from transformer_engine.pytorch import NVFP4Quantizer

def main():
 p=argparse.ArgumentParser(); p.add_argument('--m',type=int,required=True); p.add_argument('--k',type=int,required=True); p.add_argument('--iters',type=int,default=10); a=p.parse_args()
 assert a.m % 2 == 0 and a.k % 16 == 0
 torch.manual_seed(17); x=torch.randn((a.m,a.k),device='cuda',dtype=torch.bfloat16)
 padding=(-a.m)%64
 q=NVFP4Quantizer(fp4_dtype=tex.DType.kFloat4E2M1,rowwise=False,columnwise=True,with_amax_reduction=False,amax_reduction_group=None,with_rht=True,with_post_rht_amax=True,with_random_sign_mask=True,stochastic_rounding=False)
 q.optimize_for_gemm=False
 def run():
  xp=F.pad(x,(0,0,0,padding)) if padding else x
  z=q(xp)
  return z._columnwise_data[:a.k,:a.m//2],z._columnwise_scale_inv[:a.k,:(a.m+15)//16],z._amax_columnwise
 for _ in range(3): out=run()
 torch.cuda.synchronize(); ms=[]
 for _ in range(a.iters):
  start=torch.cuda.Event(enable_timing=True); end=torch.cuda.Event(enable_timing=True)
  start.record(); out=run(); end.record(); end.synchronize(); ms.append(start.elapsed_time(end))
 print(f'logical={a.m}x{a.k} padded={a.m+padding}x{a.k} iters={a.iters} median_ms={statistics.median(ms):.6f} mean_ms={statistics.mean(ms):.6f} min_ms={min(ms):.6f} max_ms={max(ms):.6f}')
 print('output_shapes',*(tuple(v.shape) for v in out))
if __name__=='__main__': main()
