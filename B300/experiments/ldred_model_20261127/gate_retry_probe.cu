// Instrument the first try_wait result, then use the native blocking wait.
// ptxas gives the blocking wait its own fast check: full path is instrumented,
// NOT instruction-identical to FA. First-check readiness semantics are the target.
// First-result global store forces predicate materialization before middle clock.
// Brackets include instrumentation; no number is labeled pure opcode latency.
#include <cuda_runtime.h>
#include <cutlass/arch/barrier.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"%s\n",cudaGetErrorString(e));exit(1);}}
__global__ void gate_retry(uint64_t* stamps,unsigned* flags,int rounds,int consumers,int delay){
  __shared__ uint64_t bar;
  int warp=threadIdx.x/32,lane=threadIdx.x%32;
  if(threadIdx.x==0)cutlass::arch::ClusterBarrier::init(&bar,1);
  cutlass::arch::fence_barrier_init();__syncthreads();
  #pragma unroll 1
  for(int it=0;it<rounds;it++){
    if(delay<0 && threadIdx.x==0)cutlass::arch::ClusterBarrier::arrive(&bar);
    __syncthreads();
    if(warp<consumers){
      uint64_t begin,first,end;
      asm volatile("mov.u64 %0,%%clock64;":"=l"(begin)::"memory");
      bool ready=cutlass::arch::ClusterBarrier::try_wait(&bar,it&1);
      // All lanes write unique words; no race or same-address store ambiguity.
      asm volatile("st.global.u32 [%0],%1;"::"l"(flags+it*256+threadIdx.x),"r"(unsigned(ready)):"memory");
      asm volatile("mov.u64 %0,%%clock64;":"=l"(first)::"memory");
      if(!ready)cutlass::arch::ClusterBarrier::wait(&bar,it&1);
      asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
      if(lane==0){stamps[it*25+warp*3]=begin;stamps[it*25+warp*3+1]=first;stamps[it*25+warp*3+2]=end;}
    }else if(warp==12 && delay>=0){
      uint64_t b=clock64();while(clock64()-b<(unsigned)delay){}
      uint64_t before;asm volatile("mov.u64 %0,%%clock64;":"=l"(before)::"memory");
      if(lane==0){cutlass::arch::ClusterBarrier::arrive(&bar);stamps[it*25+24]=before;}
    }
    __syncthreads();
  }
}
int main(){constexpr int rounds=128;uint64_t* stamps;unsigned* flags;
 ck(cudaMalloc(&stamps,rounds*25*8));ck(cudaMalloc(&flags,rounds*256*4));
 ck(cudaFuncSetAttribute(gate_retry,cudaFuncAttributeMaxDynamicSharedMemorySize,179632));
 for(int consumers:{1,4,8})for(int delay:{-1,128,512,2048,8192}){
  std::vector<uint64_t> firsts,totals,wakes;unsigned ready_count=0,false_count=0,early_count=0;
  for(int rep=0;rep<5;rep++){
   gate_retry<<<1,512,179632>>>(stamps,flags,rounds,consumers,delay);ck(cudaDeviceSynchronize());
   std::vector<uint64_t> s(rounds*25);std::vector<unsigned> f(rounds*256);
   ck(cudaMemcpy(s.data(),stamps,s.size()*8,cudaMemcpyDeviceToHost));ck(cudaMemcpy(f.data(),flags,f.size()*4,cudaMemcpyDeviceToHost));
   for(int it=0;it<rounds;it++)for(int w=0;w<consumers;w++){
    auto b=s[it*25+w*3],m=s[it*25+w*3+1],e=s[it*25+w*3+2];
    if(!b||m<=b||e<m||(delay>=0&&e<=s[it*25+24])){fprintf(stderr,"Bad stamp ordering\n");return 2;}
    unsigned flag=f[it*256+w*32];if(flag>1){fprintf(stderr,"Bad flag\n");return 3;}
    for(int lane=0;lane<32;lane++)if(f[it*256+w*32+lane]!=flag){fprintf(stderr,"Divergent ready flag\n");return 4;}
    if(delay<0&&!flag){fprintf(stderr,"Ready barrier returned false\n");return 5;}
    if(rep>=2&&it>=10){firsts.push_back(m-b);totals.push_back(e-b);ready_count+=flag;false_count+=!flag;
      if(delay>=0){wakes.push_back(e-s[it*25+24]);early_count+=m<s[it*25+24];}}
   }
  }
  auto mn=[](std::vector<uint64_t> a){std::sort(a.begin(),a.end());return a.empty()?0:a[0];};
  auto md=[](std::vector<uint64_t> a){std::sort(a.begin(),a.end());return a.empty()?0:a[a.size()/2];};
  printf("{\"consumers\":%d,\"delay\":%d,\"warp_samples\":%zu,\"first_min\":%llu,\"first_median\":%llu,\"total_min\":%llu,\"total_median\":%llu,\"wake_min\":%llu,\"wake_median\":%llu,\"first_true\":%u,\"first_false\":%u,\"first_finished_before_arrival\":%u}\n",consumers,delay,firsts.size(),(unsigned long long)mn(firsts),(unsigned long long)md(firsts),(unsigned long long)mn(totals),(unsigned long long)md(totals),(unsigned long long)mn(wakes),(unsigned long long)md(wakes),ready_count,false_count,early_count);fflush(stdout);
 }
 ck(cudaFree(stamps));ck(cudaFree(flags));
}
