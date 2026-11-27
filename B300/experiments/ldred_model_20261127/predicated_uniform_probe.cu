// Same compiled instructions, runtime all-lanes-true/false predicate.
// Checks whether encoded dependency stalls survive predication-off.
#include <cuda_runtime.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <vector>
#define OP "@p add.u32 v, v, %4;\n"
#define OP4 OP OP OP OP
#define OP16 OP4 OP4 OP4 OP4
#define OP64 OP16 OP16 OP16 OP16
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"%s\n",cudaGetErrorString(e));exit(1);}}
__global__ void predicated_uniform_chain(unsigned* out,unsigned long long* cycles,
                                int iterations,int flag,unsigned mul,unsigned add){
  unsigned value=1u;
  unsigned long long begin;asm volatile("mov.u64 %0,%%clock64;":"=l"(begin)::"memory");
  #pragma unroll 1
  for(int it=0;it<iterations;it++){
    asm volatile("{.reg .pred p; .reg .u32 v;\n"
                 "setp.ne.u32 p,%2,0; mov.u32 v,%1;\n"
                 OP64
                 "mov.u32 %0,v;}"
                 :"=r"(value):"r"(value),"r"(flag),"r"(mul),"r"(add):"memory");
  }
  unsigned long long end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
  out[threadIdx.x]=value;
  if(threadIdx.x%32==0)cycles[threadIdx.x/32]=end-begin;
}
int main(){
  unsigned* out;unsigned long long* clocks;ck(cudaMalloc(&out,256*sizeof(unsigned)));ck(cudaMalloc(&clocks,8*sizeof(unsigned long long)));
  for(int warps:{1,4,8})for(int flag:{0,1})for(int iterations:{64,256,1024}){
    std::vector<unsigned long long> samples;
    for(int rep=0;rep<7;rep++){
      predicated_uniform_chain<<<1,warps*32>>>(out,clocks,iterations,flag,1u,1u);ck(cudaDeviceSynchronize());
      std::vector<unsigned> got(warps*32);ck(cudaMemcpy(got.data(),out,got.size()*sizeof(unsigned),cudaMemcpyDeviceToHost));
      unsigned expected=1u+unsigned(flag?64*iterations:0);
      for(unsigned v:got)if(v!=expected){fprintf(stderr,"Incorrect output %u vs %u\n",v,expected);return 2;}
      std::vector<unsigned long long> t(warps);ck(cudaMemcpy(t.data(),clocks,t.size()*sizeof(unsigned long long),cudaMemcpyDeviceToHost));
      if(rep>=2)samples.push_back(*std::max_element(t.begin(),t.end()));
    }
    std::sort(samples.begin(),samples.end());
    printf("{\"warps\":%d,\"flag\":%d,\"iterations\":%d,\"min_cycles\":%llu,\"median_cycles\":%llu}\n",warps,flag,iterations,samples[0],samples[2]);fflush(stdout);
  }
  ck(cudaFree(out));ck(cudaFree(clocks));
}
