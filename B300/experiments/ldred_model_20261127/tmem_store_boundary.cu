// Independent TMEM store -> wait::st completion boundary. No FA timing input.
#include <cuda_runtime.h>
#include <cute/arch/copy_sm100.hpp>
#include <cute/arch/tmem_allocator_sm100.hpp>
#include <cutlass/arch/barrier.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
static void ck(cudaError_t e) { if(e!=cudaSuccess) {fprintf(stderr,"CUDA %s\n",cudaGetErrorString(e));exit(1);} }
#define R16(v) v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],v[8],v[9],v[10],v[11],v[12],v[13],v[14],v[15]
#define R32(v) R16(v),v[16],v[17],v[18],v[19],v[20],v[21],v[22],v[23],v[24],v[25],v[26],v[27],v[28],v[29],v[30],v[31]
#define R64(v) R32(v),v[32],v[33],v[34],v[35],v[36],v[37],v[38],v[39],v[40],v[41],v[42],v[43],v[44],v[45],v[46],v[47],v[48],v[49],v[50],v[51],v[52],v[53],v[54],v[55],v[56],v[57],v[58],v[59],v[60],v[61],v[62],v[63]

template<int N> __global__ void store_boundary(uint32_t* checks,uint64_t* stamps,int rounds,int active_warps,int stride) {
  __shared__ uint32_t tb;
  int warp=threadIdx.x/32,lane=threadIdx.x%32;
  cute::TMEM::Allocator1Sm alloc;
  if(warp==0)alloc.allocate(256,&tb);
  __syncthreads();
  if(warp==0)alloc.release_allocation_lock();
  uint32_t base=tb+((warp%4)*32u<<16)+(warp/4)*stride;
  uint32_t sum=0,bad=0;
  #pragma unroll 1
  for(int it=0;it<rounds;it++) {
    __syncthreads();
    if(warp<active_warps) {
      uint32_t v[N];
      #pragma unroll
      for(int j=0;j<N;j++)v[j]=17+it*65536u+threadIdx.x*64u+j;
      uint64_t start,end;
      asm volatile("mov.u64 %0,%%clock64;":"=l"(start)::"memory");
      if constexpr(N==2)cute::SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b2x::copy(v[0],v[1],base);
      if constexpr(N==16)cute::SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b16x::copy(R16(v),base);
      if constexpr(N==64)cute::SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b64x::copy(R64(v),base);
      cutlass::arch::fence_view_async_tmem_store();
      asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
      // Every round is read back before reuse. The later load/wait and CTA
      // synchronization are outside the measured bracket and remain intact.
      #pragma unroll
      for(int j=0;j<N;j++) {
        uint32_t got;
        cute::SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b1x::copy(base+j,got);
        cutlass::arch::fence_view_async_tmem_load();
        bad+=got!=(17+it*65536u+threadIdx.x*64u+j);
        sum+=got;
      }
      if(lane==0){stamps[(it*8+warp)*2]=start;stamps[(it*8+warp)*2+1]=end;}
    }
    __syncthreads();
  }
  checks[threadIdx.x*2]=sum;checks[threadIdx.x*2+1]=bad;
  __syncthreads();if(warp==0)alloc.free(tb,256);
}

template<int N> void run(uint32_t* checks,uint64_t* stamps) {
  constexpr int rounds=128;
  cudaFuncAttributes attrs{};ck(cudaFuncGetAttributes(&attrs,store_boundary<N>));
  int dynamic=179632-int(attrs.sharedSizeBytes);
  ck(cudaFuncSetAttribute(store_boundary<N>,cudaFuncAttributeMaxDynamicSharedMemorySize,dynamic));
  for(int warps:{1,4,8})for(int stride:{N,128}) {
    std::vector<uint64_t> samples;
    for(int rep=0;rep<20;rep++) {
      store_boundary<N><<<1,512,dynamic>>>(checks,stamps,rounds,warps,stride);
      ck(cudaGetLastError());ck(cudaDeviceSynchronize());
      std::vector<uint32_t> actual(1024);ck(cudaMemcpy(actual.data(),checks,actual.size()*4,cudaMemcpyDeviceToHost));
      for(unsigned t=0;t<512;t++) {
        uint32_t expected=0;
        if(t/32<unsigned(warps))for(unsigned it=0;it<rounds;it++)for(unsigned j=0;j<N;j++)expected+=17+it*65536u+t*64u+j;
        if(actual[t*2]!=expected||actual[t*2+1]!=0){fprintf(stderr,"BAD DATA N=%d warps=%d stride=%d tid=%u sum=%u expected=%u mismatches=%u\n",N,warps,stride,t,actual[t*2],expected,actual[t*2+1]);exit(2);}
      }
      std::vector<uint64_t> tm(rounds*8*2);ck(cudaMemcpy(tm.data(),stamps,tm.size()*8,cudaMemcpyDeviceToHost));
      for(int it=0;it<rounds;it++)for(int w=0;w<warps;w++) {
        auto start=tm[(it*8+w)*2],end=tm[(it*8+w)*2+1];
        if(!start||end<=start||end-start>1000000){fprintf(stderr,"BAD CLOCK\n");exit(3);}
        if(rep>=10&&it>=10)samples.push_back(end-start);
      }
    }
    std::sort(samples.begin(),samples.end());
    printf("{\"n\":%d,\"warps\":%d,\"stride\":%d,\"samples\":%zu,\"min\":%llu,\"median\":%llu,\"p90\":%llu,\"max\":%llu,\"registers\":%d,\"static_smem\":%zu,\"dynamic_smem\":%d}\n",N,warps,stride,samples.size(),(unsigned long long)samples[0],(unsigned long long)samples[samples.size()/2],(unsigned long long)samples[samples.size()*9/10],(unsigned long long)samples.back(),attrs.numRegs,attrs.sharedSizeBytes,dynamic);fflush(stdout);
  }
}
int main(){
  uint32_t* checks;uint64_t* stamps;ck(cudaMalloc(&checks,1024*4));ck(cudaMalloc(&stamps,128*8*2*8));
  run<2>(checks,stamps);run<16>(checks,stamps);run<64>(checks,stamps);
  ck(cudaFree(checks));ck(cudaFree(stamps));
}
