// Independent TMEM store/wait/operand-reuse chain. No FA timings are inputs.
#include <cuda_runtime.h>
#include <cuda.h>
#include <cute/arch/copy_sm100.hpp>
#include <cute/arch/tmem_allocator_sm100.hpp>
#include <cutlass/arch/barrier.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"%s\n",cudaGetErrorString(e));exit(1);}}
static void dck(CUresult e){if(e!=CUDA_SUCCESS){const char* s=nullptr;cuGetErrorString(e,&s);fprintf(stderr,"%s\n",s);exit(1);}}
#define R16(v) v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],v[8],v[9],v[10],v[11],v[12],v[13],v[14],v[15]
#define R32(v) R16(v),v[16],v[17],v[18],v[19],v[20],v[21],v[22],v[23],v[24],v[25],v[26],v[27],v[28],v[29],v[30],v[31]
#define R64(v) R32(v),v[32],v[33],v[34],v[35],v[36],v[37],v[38],v[39],v[40],v[41],v[42],v[43],v[44],v[45],v[46],v[47],v[48],v[49],v[50],v[51],v[52],v[53],v[54],v[55],v[56],v[57],v[58],v[59],v[60],v[61],v[62],v[63]
template<int N> __global__ void store_chain(uint32_t* sink,uint64_t* times,int iterations,uint32_t salt){
  __shared__ uint32_t tb;
  int warp=threadIdx.x/32,lane=threadIdx.x%32;
  cute::TMEM::Allocator1Sm alloc;
  if(warp==0)alloc.allocate(256,&tb);
  __syncthreads();if(warp==0)alloc.release_allocation_lock();
  uint32_t base=tb+((warp%4)*32u<<16)+(warp/4)*128;
  uint32_t v[N];
  #pragma unroll
  for(int j=0;j<N;j++)v[j]=salt+threadIdx.x*128+j;
  uint64_t start;asm volatile("mov.u64 %0,%%clock64;":"=l"(start)::"memory");
  #pragma unroll 1
  for(int i=0;i<iterations;i++){
    if constexpr(N==2)cute::SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b2x::copy(v[0],v[1],base);
    if constexpr(N==16)cute::SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b16x::copy(R16(v),base);
    if constexpr(N==64)cute::SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b64x::copy(R64(v),base);
    cutlass::arch::fence_view_async_tmem_store();
    // Volatile feedback cannot be folded to a single final add. Every store
    // reads the register before it is overwritten; check that read barrier.
    asm volatile("add.u32 %0,%0,1;":"+r"(v[0])::"memory");
  }
  uint64_t end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
  if(lane==0)times[warp]=end-start;
  #pragma unroll
  for(int j=0;j<N;j++){
    uint32_t got;cute::SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b1x::copy(base+j,got);
    cutlass::arch::fence_view_async_tmem_load();sink[threadIdx.x*64+j]=got;
  }
  __syncthreads();if(warp==0)alloc.free(tb,256);
}
int main(int argc,char**argv){
  if(argc!=2){fprintf(stderr,"Pass audited cubin path\n");return 1;}
  uint32_t* out;uint64_t* cyc;ck(cudaMalloc(&out,256*64*4));ck(cudaMalloc(&cyc,8*8));
  CUmodule module;dck(cuModuleLoad(&module,argv[1]));
  for(int n:{2,16,64}){
    CUfunction fn;char name[128];snprintf(name,sizeof(name),"_Z11store_chainILi%dEEvPjPmij",n);dck(cuModuleGetFunction(&fn,module,name));
    for(int warps:{1,4,8})for(int iterations:{64,256,1024}){
      std::vector<uint64_t> samples;
      for(int rep=0;rep<7;rep++){
        uint32_t salt=17;void* args[]={&out,&cyc,&iterations,&salt};
        dck(cuLaunchKernel(fn,1,1,1,warps*32,1,1,0,nullptr,args,nullptr));ck(cudaDeviceSynchronize());
        std::vector<uint32_t> values(warps*32*64);ck(cudaMemcpy(values.data(),out,values.size()*4,cudaMemcpyDeviceToHost));
        for(int t=0;t<warps*32;t++)for(int j=0;j<n;j++){
          uint32_t expected=salt+t*128+j+(j==0?iterations-1:0);
          if(values[t*64+j]!=expected){fprintf(stderr,"Incorrect TMEM store n=%d t=%d j=%d got=%u expected=%u\n",n,t,j,values[t*64+j],expected);exit(2);}
        }
        std::vector<uint64_t> clocks(warps);ck(cudaMemcpy(clocks.data(),cyc,warps*8,cudaMemcpyDeviceToHost));
        if(rep>=2)samples.push_back(*std::max_element(clocks.begin(),clocks.end()));
      }
      std::sort(samples.begin(),samples.end());
      printf("{\"n\":%d,\"warps\":%d,\"iterations\":%d,\"min_cycles\":%llu,\"median_cycles\":%llu}\n",n,warps,iterations,(unsigned long long)samples[0],(unsigned long long)samples[2]);fflush(stdout);
    }
  }
  dck(cuModuleUnload(module));ck(cudaFree(out));ck(cudaFree(cyc));
}
// Instantiate device entries in the cubin built from this translation unit.
template __global__ void store_chain<2>(uint32_t*,uint64_t*,int,uint32_t);
template __global__ void store_chain<16>(uint32_t*,uint64_t*,int,uint32_t);
template __global__ void store_chain<64>(uint32_t*,uint64_t*,int,uint32_t);
