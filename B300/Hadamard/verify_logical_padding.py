#!/usr/bin/env python3
"""Check logical row padding against unfused TE, including the partial last group."""
import os,torch
import torch.nn.functional as F
import transformer_engine.pytorch
import transformer_engine_torch as tex
from transformer_engine.pytorch import NVFP4Quantizer
os.environ["NVTE_USE_FAST_MATH"]="0"
torch.manual_seed(428)
m,k=1028,2048
x=torch.randn((m,k),dtype=torch.bfloat16,device="cuda")
xp=F.pad(x,(0,0,0,(-m)%64))
q=NVFP4Quantizer(fp4_dtype=tex.DType.kFloat4E2M1,rowwise=False,columnwise=True,with_amax_reduction=False,amax_reduction_group=None,with_rht=True,with_post_rht_amax=True,with_random_sign_mask=True,stochastic_rounding=False)
q.optimize_for_gemm=False
f=q(xp); r=q(F.pad(xp,(0,16)))
for name,sl in [("_columnwise_data",(slice(0,k),slice(0,m//2))),("_columnwise_scale_inv",(slice(0,k),slice(0,(m+15)//16))),("_amax_columnwise",slice(None))]:
 a=getattr(f,name)[sl];b=getattr(r,name)[sl];diff=int((a!=b).sum());print(name,"mismatches",diff,"count",a.numel()); assert diff==0
print("PASS: logical 1028x2048 padded to",xp.shape[0],"and trimmed")
