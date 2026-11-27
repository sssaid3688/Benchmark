// Same compiled instructions, runtime all-lanes-true/false predicate.
// Checks whether encoded dependency stalls survive predication-off.
#include <cuda_runtime.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <vector>
#define OP "@p fma.rn.f32 v, v, %3, %4;\n"
#define OP4 OP OP OP OP
#define OP16 OP4 OP4 OP4 OP4
#define OP64 OP16 OP16 OP16 OP16
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"%s\n",cudaGetErrorString(e));exit(1);}}
__global__ void predicated_chain(float* out,unsigned long long* cycles,
                                int iterations,int flag,float mul,float add){
  float value=1.0f;
  unsigned long long begin;asm volatile("mov.u64 %0,%%clock64;":"=l"(begin)::"memory");
  #pragma unroll 1
  for(int it=0;it<iterations;it++){
    asm volatile("{.reg .pred p; .reg .f32 v;\n"
                 "setp.ne.u32 p,%2,0; mov.f32 v,%1;\n"
                 OP64
                 "mov.f32 %0,v;}"
                 :"=f"(value):"f"(value),"r"(flag),"f"(mul),"f"(add):"memory");
  }
  unsigned long long end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
  out[threadIdx.x]=value;
  if(threadIdx.x%32==0)cycles[threadIdx.x/32]=end-begin;
}
int main(){
  float* out;unsigned long long* clocks;ck(cudaMalloc(&out,256*sizeof(float)));ck(cudaMalloc(&clocks,8*sizeof(unsigned long long)));
  for(int warps:{1,4,8})for(int flag:{0,1})for(int iterations:{64,256,1024}){
    std::vector<unsigned long long> samples;
    for(int rep=0;rep<7;rep++){
      predicated_chain<<<1,warps*32>>>(out,clocks,iterations,flag,1.0f,1.0f);ck(cudaDeviceSynchronize());
      std::vector<float> got(warps*32);ck(cudaMemcpy(got.data(),out,got.size()*sizeof(float),cudaMemcpyDeviceToHost));
      float expected=1.0f+float(flag?64*iterations:0);
      for(float v:got)if(v!=expected){fprintf(stderr,"Incorrect output %g vs %g\n",v,expected);return 2;}
      std::vector<unsigned long long> t(warps);ck(cudaMemcpy(t.data(),clocks,t.size()*sizeof(unsigned long long),cudaMemcpyDeviceToHost));
      if(rep>=2)samples.push_back(*std::max_element(t.begin(),t.end()));
    }
    std::sort(samples.begin(),samples.end());
    printf("{\"warps\":%d,\"flag\":%d,\"iterations\":%d,\"min_cycles\":%llu,\"median_cycles\":%llu}\n",warps,flag,iterations,samples[0],samples[2]);fflush(stdout);
  }
  ck(cudaFree(out));ck(cudaFree(clocks));
}
