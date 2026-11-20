import torch, os, sys
import transformer_engine.pytorch
import transformer_engine_torch as tex
from transformer_engine.pytorch import NVFP4Quantizer

torch.manual_seed(428)
m,k=map(int,sys.argv[1:3]); fm=int(sys.argv[3]); os.environ['NVTE_USE_FAST_MATH']=str(fm)
x=torch.randn((m,k),dtype=torch.bfloat16,device='cuda')
q=NVFP4Quantizer(fp4_dtype=tex.DType.kFloat4E2M1,rowwise=False,columnwise=True,with_amax_reduction=False,amax_reduction_group=None,with_rht=True,with_post_rht_amax=True,with_random_sign_mask=True,stochastic_rounding=False)
q.optimize_for_gemm=False
fused=q(x)
padded=torch.cat((x,torch.zeros((m,16),dtype=x.dtype,device='cuda')),dim=1)
ref=q(padded)
torch.cuda.synchronize()
for attr in ['_columnwise_data','_columnwise_scale_inv','_amax_columnwise']:
 a=getattr(fused,attr); b=getattr(ref,attr)
 print(attr,'shape',a.shape,b.shape,'dtype',a.dtype,b.dtype,flush=True)
 if a.ndim>0 and a.shape[0]!=b.shape[0]: b=b[:a.shape[0]]
 if a.shape!=b.shape: print('SHAPE MISMATCH',flush=True);continue
 a=a.view(torch.uint8) if a.dtype not in (torch.float32,torch.bfloat16) else a
 b=b.view(torch.uint8) if b.dtype not in (torch.float32,torch.bfloat16) else b
 diff=(a!=b); count=int(diff.sum()); print('different',count,'total',a.numel(),'ratio',count/a.numel(),flush=True)
 if fm==0 and count: raise AssertionError(f'{attr}: {count} mismatches')
 if a.dtype==torch.float32: print('values',a,b,flush=True)

# Decode NVFP4 E2M1 and E4M3 block scales to compare the represented values.
def decode(y,cols):
    packed=y._columnwise_data[:cols].to(torch.int16)
    lo=packed & 15; hi=(packed >> 4) & 15
    nibbles=torch.stack((lo,hi),dim=-1).reshape(cols,-1).long()
    lut=torch.tensor([0.,0.5,1.,1.5,2.,3.,4.,6.,-0.,-0.5,-1.,-1.5,-2.,-3.,-4.,-6.],device='cuda')
    values=lut[nibbles]
    scales=y._columnwise_scale_inv[:cols,:m//16].contiguous().view(torch.float8_e4m3fn).float().repeat_interleave(16,dim=1)
    return values * scales * (y._amax_columnwise.float() / 2688.0)
if m*k <= 32000000:
 a=decode(fused,k); b=decode(ref,k); diff=a-b
 print('decoded max_abs',float(diff.abs().max()),'mean_abs',float(diff.abs().mean()),'rms',float(diff.square().mean().sqrt()),'reference_rms',float(b.square().mean().sqrt()),flush=True)
