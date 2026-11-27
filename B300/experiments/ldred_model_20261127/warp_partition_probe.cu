// Runtime warp-mask control; identical arithmetic, loop and launch geometry.
// Eight live independent FP32 chains expose partition contention, not latency.
#include <cuda_runtime.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <vector>
#define ROUND "fma.rn.f32 a0,a0,%8,%9; fma.rn.f32 a1,a1,%8,%9;" \
              "fma.rn.f32 a2,a2,%8,%9; fma.rn.f32 a3,a3,%8,%9;" \
              "fma.rn.f32 a4,a4,%8,%9; fma.rn.f32 a5,a5,%8,%9;" \
              "fma.rn.f32 a6,a6,%8,%9; fma.rn.f32 a7,a7,%8,%9;"
#define ROUND4 ROUND ROUND ROUND ROUND
#define ROUND8 ROUND4 ROUND4
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"%s\n",cudaGetErrorString(e));exit(1);}}
__global__ void warp_partition(float* out,unsigned long long* clocks,unsigned* warpids,
                               int iterations,unsigned mask,float mul,float add){
  int w=threadIdx.x/32;
  unsigned wid;asm volatile("mov.u32 %0,%%warpid;":"=r"(wid));
  if(threadIdx.x%32==0){warpids[w]=wid;clocks[w]=0;}
  float a0=1,a1=2,a2=3,a3=4,a4=5,a5=6,a6=7,a7=8;
  __syncthreads();
  if(mask&(1u<<w)){
    unsigned long long begin;asm volatile("mov.u64 %0,%%clock64;":"=l"(begin)::"memory");
    #pragma unroll 1
    for(int it=0;it<iterations;it++){
      asm volatile("{.reg .f32 a0,a1,a2,a3,a4,a5,a6,a7;"
        "mov.f32 a0,%0;mov.f32 a1,%1;mov.f32 a2,%2;mov.f32 a3,%3;"
        "mov.f32 a4,%4;mov.f32 a5,%5;mov.f32 a6,%6;mov.f32 a7,%7;"
        ROUND8
        "mov.f32 %0,a0;mov.f32 %1,a1;mov.f32 %2,a2;mov.f32 %3,a3;"
        "mov.f32 %4,a4;mov.f32 %5,a5;mov.f32 %6,a6;mov.f32 %7,a7;}"
        :"+f"(a0),"+f"(a1),"+f"(a2),"+f"(a3),"+f"(a4),"+f"(a5),"+f"(a6),"+f"(a7)
        :"f"(mul),"f"(add):"memory");
    }
    unsigned long long end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
    if(threadIdx.x%32==0)clocks[w]=end-begin;
  }
  float a[8]={a0,a1,a2,a3,a4,a5,a6,a7};
  #pragma unroll
  for(int j=0;j<8;j++)out[threadIdx.x*8+j]=a[j];
}
int main(){
  float* out;unsigned long long* clocks;unsigned* ids;
  ck(cudaMalloc(&out,512*8*sizeof(float)));ck(cudaMalloc(&clocks,16*8));ck(cudaMalloc(&ids,16*4));
  ck(cudaFuncSetAttribute(warp_partition,cudaFuncAttributeMaxDynamicSharedMemorySize,179632));
  std::vector<unsigned> masks={1,1u<<4,1u<<8,1u<<12};
  for(int w=1;w<16;w++)masks.push_back(1u|(1u<<w));
  masks.push_back(0x1111);masks.push_back(0x000f);masks.push_back(0x2222);
  // Forward and reverse sweeps avoid associating a warp identity with run order.
  for(int sweep=0;sweep<2;sweep++){
    if(sweep)std::reverse(masks.begin(),masks.end());
    for(unsigned mask:masks)for(int iterations:{128,512,2048}){
      std::vector<unsigned long long> samples,perwarp[16];
      std::vector<unsigned> gotids(16);
      for(int rep=0;rep<7;rep++){
        warp_partition<<<1,512,179632>>>(out,clocks,ids,iterations,mask,1,1);ck(cudaDeviceSynchronize());
        std::vector<float> got(512*8);ck(cudaMemcpy(got.data(),out,got.size()*4,cudaMemcpyDeviceToHost));
        for(int t=0;t<512;t++)for(int j=0;j<8;j++){
          float expected=j+1+((mask&(1u<<(t/32)))?iterations*8:0);
          if(got[t*8+j]!=expected){fprintf(stderr,"Incorrect t%d j%d %g expected%g\n",t,j,got[t*8+j],expected);return 2;}
        }
        std::vector<unsigned long long> times(16);ck(cudaMemcpy(times.data(),clocks,16*8,cudaMemcpyDeviceToHost));
        ck(cudaMemcpy(gotids.data(),ids,16*4,cudaMemcpyDeviceToHost));
        for(int w=0;w<16;w++)if(bool(times[w])!=bool(mask&(1u<<w))){fprintf(stderr,"Bad timing participation\n");return 3;}
        if(rep>=2){samples.push_back(*std::max_element(times.begin(),times.end()));for(int w=0;w<16;w++)perwarp[w].push_back(times[w]);}
      }
      std::sort(samples.begin(),samples.end());
      printf("{\"sweep\":%d,\"mask\":%u,\"iterations\":%d,\"min_cycles\":%llu,\"median_cycles\":%llu,\"warp_min\":[",sweep,mask,iterations,samples[0],samples[2]);
      for(int w=0;w<16;w++)printf("%s%llu",w?",":"",*std::min_element(perwarp[w].begin(),perwarp[w].end()));
      printf("],\"warp_ids\":[");for(int w=0;w<16;w++)printf("%s%u",w?",":"",gotids[w]);printf("]}\n");fflush(stdout);
    }
  }
  ck(cudaFree(out));ck(cudaFree(clocks));ck(cudaFree(ids));
}
