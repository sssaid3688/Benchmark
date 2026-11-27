// Same-SM native-style STTM.x16 -> wait::st -> cluster arrival -> wait branch.
// Two CTA launch/allocation, but only rank 0 contributes to the local bound.
// Every round's every element is checked by a different consumer warp.
#include <cuda_runtime.h>
#include <cooperative_groups.h>
#include <cute/arch/copy_sm100.hpp>
#include <cute/arch/tmem_allocator_sm100.hpp>
#include <cutlass/arch/barrier.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA %s\n",cudaGetErrorString(e));exit(1);}}
#define R16(v) v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],v[8],v[9],v[10],v[11],v[12],v[13],v[14],v[15]

__global__ void publish_handoff(uint64_t* stamps,unsigned* checks,unsigned* smids,
                               int rounds,int producers,int delay) {
  __shared__ __align__(16) uint64_t published;
  __shared__ uint32_t tb;
  __shared__ volatile uint32_t ready;
  auto cluster=cooperative_groups::this_cluster();
  int rank=cluster.block_rank(),warp=threadIdx.x/32,lane=threadIdx.x%32;
  if(threadIdx.x==0)cutlass::arch::ClusterBarrier::init(&published,producers*32);
  cutlass::arch::fence_barrier_init();
  cute::TMEM::Allocator2Sm alloc;
  if(warp==0)alloc.allocate(512,&tb);
  __syncthreads();if(warp==0)alloc.release_allocation_lock();cluster.sync();
  uint32_t base=tb+32+((warp%4)*32u<<16)+(warp/4)*16;
  unsigned arrivals=0,bad=0,smid=0;
  asm volatile("mov.u32 %0,%%smid;":"=r"(smid));
  if(rank==0&&lane==0)smids[warp]=smid;
  #pragma unroll 1
  for(int it=0;it<rounds;it++) {
    if(rank==0&&threadIdx.x==0)ready=0;
    cluster.sync();
    if(rank==0&&warp==12) {
      if(lane==0){ready=1;__threadfence_block();}
      unsigned misses=0, address=static_cast<unsigned>(__cvta_generic_to_shared(&published));
      unsigned phase=it&1;
      asm volatile(
        "{ .reg .pred P1; .reg .b32 ticks; mov.b32 ticks,0x989680;\n"
        "LAB_WAIT: mbarrier.try_wait.parity.shared::cta.b64 P1,[%1],%2,ticks;\n"
        "@P1 bra DONE;\n"
        "add.u32 %0,%0,1;\n"
        "bra LAB_WAIT;\n"
        "DONE: }\n"
        : "+r"(misses) : "r"(address), "r"(phase) : "memory");
      uint64_t end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
      arrivals+=misses; // Expected zero: counts any explicit PTX fallback.
      if(lane==0)stamps[it*9+8]=end;
    } else if(rank==0&&warp<producers) {
      uint32_t v[16];
      #pragma unroll
      for(int j=0;j<16;j++)v[j]=17+it*65536u+threadIdx.x*64u+j;
      while(!ready){}
      uint64_t wait_start=clock64();while(clock64()-wait_start<unsigned(delay)){}
      uint64_t start;asm volatile("mov.u64 %0,%%clock64;":"=l"(start)::"memory");
      cute::SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b16x::copy(R16(v),base);
      cutlass::arch::fence_view_async_tmem_store();
      cutlass::arch::umma_arrive_2x1SM_sm0(&published);
      arrivals++;
      if(lane==0)stamps[it*9+warp]=start;
    }
    cluster.sync(); // Timing endpoint and all producers have completed.
    if(rank==0 && warp>=8 && warp<12) {
      asm volatile("tcgen05.fence::after_thread_sync;":::"memory");
      // TMEM rows must match warp ID modulo four, including validation.
      for(int w=warp%4;w<producers;w+=4) {
        uint32_t address=tb+32+((w%4)*32u<<16)+(w/4)*16;
        #pragma unroll
        for(int j=0;j<16;j++) {
          uint32_t got;
          cute::SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b1x::copy(address+j,got);
          cutlass::arch::fence_view_async_tmem_load();
          uint32_t expected=17+it*65536u+(w*32+lane)*64u+j;
          bad+=got!=expected;
        }
      }
    }
    cluster.sync(); // Every checked element precedes the next overwrite.
  }
  checks[(rank*512+threadIdx.x)*2]=arrivals;
  checks[(rank*512+threadIdx.x)*2+1]=bad;
  cluster.sync();if(warp==0)alloc.free(tb,512);
}

int main(){
  constexpr int rounds=128;uint64_t* stamps;unsigned *checks,*smids;
  ck(cudaMalloc(&stamps,rounds*9*8));ck(cudaMalloc(&checks,1024*2*4));ck(cudaMalloc(&smids,16*4));
  cudaFuncAttributes attrs{};ck(cudaFuncGetAttributes(&attrs,publish_handoff));
  int dynamic=179632-int(attrs.sharedSizeBytes);
  ck(cudaFuncSetAttribute(publish_handoff,cudaFuncAttributeMaxDynamicSharedMemorySize,dynamic));
  cudaLaunchConfig_t conf{};conf.gridDim=dim3(2);conf.blockDim=dim3(512);conf.dynamicSmemBytes=dynamic;
  cudaLaunchAttribute attr{};attr.id=cudaLaunchAttributeClusterDimension;attr.val.clusterDim={2,1,1};conf.attrs=&attr;conf.numAttrs=1;
  for(int producers:{1,4,8})for(int delay:{128,512,2048}){
    std::vector<uint64_t> last_spans,first_spans,spreads;
    for(int rep=0;rep<20;rep++) {
      ck(cudaMemset(stamps,0,rounds*9*8));
      ck(cudaLaunchKernelEx(&conf,publish_handoff,stamps,checks,smids,rounds,producers,delay));ck(cudaDeviceSynchronize());
      std::vector<unsigned> out(2048),ids(16);
      ck(cudaMemcpy(out.data(),checks,out.size()*4,cudaMemcpyDeviceToHost));ck(cudaMemcpy(ids.data(),smids,ids.size()*4,cudaMemcpyDeviceToHost));
      for(int r=0;r<2;r++)for(int t=0;t<512;t++) {
        unsigned expected=(r==0&&t/32<producers)?rounds:0;
        if(out[(r*512+t)*2]!=expected||out[(r*512+t)*2+1]!=0){fprintf(stderr,"BAD CHECK rank=%d tid=%d arrivals=%u expected=%u mismatches=%u\n",r,t,out[(r*512+t)*2],expected,out[(r*512+t)*2+1]);return 2;}
      }
      for(int w=0;w<producers;w++)if(ids[w]!=ids[12]){fprintf(stderr,"CROSS-SM CLOCK\n");return 3;}
      std::vector<uint64_t> tm(rounds*9);ck(cudaMemcpy(tm.data(),stamps,tm.size()*8,cudaMemcpyDeviceToHost));
      for(int it=0;it<rounds;it++) {
        uint64_t first=~uint64_t(0),last=0,end=tm[it*9+8];
        for(int w=0;w<8;w++) {
          uint64_t start=tm[it*9+w];
          if(bool(start)!=(w<producers)){fprintf(stderr,"BAD PARTICIPATION\n");return 4;}
          if(w<producers){first=std::min(first,start);last=std::max(last,start);}
        }
        if(!end||end<=last||end-first>1000000){fprintf(stderr,"BAD CLOCK ORDER\n");return 5;}
        if(rep>=10&&it>=10){last_spans.push_back(end-last);first_spans.push_back(end-first);spreads.push_back(last-first);}
      }
    }
    auto sorted=last_spans;std::sort(sorted.begin(),sorted.end());
    auto first_sorted=first_spans;std::sort(first_sorted.begin(),first_sorted.end());
    auto spread_sorted=spreads;std::sort(spread_sorted.begin(),spread_sorted.end());
    printf("{\"producers\":%d,\"delay\":%d,\"samples\":%zu,\"min_last_start\":%llu,\"median_last_start\":%llu,\"p90_last_start\":%llu,\"max_last_start\":%llu,\"min_first_start\":%llu,\"max_start_spread\":%llu,\"registers\":%d,\"static_smem\":%zu,\"dynamic_smem\":%d,\"raw_last_start\":[",producers,delay,sorted.size(),(unsigned long long)sorted[0],(unsigned long long)sorted[sorted.size()/2],(unsigned long long)sorted[sorted.size()*9/10],(unsigned long long)sorted.back(),(unsigned long long)first_sorted[0],(unsigned long long)spread_sorted.back(),attrs.numRegs,attrs.sharedSizeBytes,dynamic);
    for(size_t i=0;i<last_spans.size();i++)printf("%s%llu",i?",":"",(unsigned long long)last_spans[i]);
    printf("]}\n");fflush(stdout);
  }
  ck(cudaFree(stamps));ck(cudaFree(checks));ck(cudaFree(smids));
}
