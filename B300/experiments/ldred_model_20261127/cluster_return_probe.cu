// Same-binary local/remote/both CTA arrival quorum, matching FA SM0 returns.
// Timing is a complete go -> producers -> SM0 roundtrip, on ONE SM clock.
#include <cuda_runtime.h>
#include <cooperative_groups.h>
#include <cute/tensor.hpp>
#include <cutlass/arch/barrier.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"%s\n",cudaGetErrorString(e));exit(1);}}
__global__ void cluster_return(unsigned long long* spans,unsigned* counts,
                               int iterations,int producers,int mode,int delay){
  __shared__ __align__(16) uint64_t go;
  __shared__ __align__(16) uint64_t returned;
  auto cluster=cooperative_groups::this_cluster();
  int rank=cluster.block_rank(),warp=threadIdx.x/32,lane=threadIdx.x%32;
  if(threadIdx.x==0){
    cutlass::arch::ClusterBarrier::init(&go,1);
    cutlass::arch::ClusterBarrier::init(&returned,producers*32*(mode==2?2:1));
  }
  cutlass::arch::fence_barrier_init();cluster.sync();
  unsigned arrivals=0;
  #pragma unroll 1
  for(int it=0;it<iterations;it++){
    cluster.sync();
    if(rank==0 && warp==12){
      auto d0=clock64();while(clock64()-d0<(unsigned)delay){}
      unsigned long long begin;asm volatile("mov.u64 %0,%%clock64;":"=l"(begin)::"memory");
      if(cute::elect_one_sync()){
        cutlass::arch::ClusterBarrier::arrive(&go,0,1);
        cutlass::arch::ClusterBarrier::arrive(&go,1,1);
      }
      cutlass::arch::ClusterBarrier::wait(&returned,it&1);
      unsigned long long end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
      if(lane==0)spans[it]=end-begin;
    }else if(warp<producers){
      cutlass::arch::ClusterBarrier::wait(&go,it&1);
      if(mode==2 || rank==mode){
        cutlass::arch::umma_arrive_2x1SM_sm0(&returned);
        arrivals++;
      }
    }
    cluster.sync();
  }
  counts[rank*512+threadIdx.x]=arrivals;
}
int main(){
  constexpr int iterations=128;
  unsigned long long* spans;unsigned* counts;
  ck(cudaMalloc(&spans,iterations*sizeof(unsigned long long)));ck(cudaMalloc(&counts,1024*sizeof(unsigned)));
  cudaLaunchConfig_t config{};config.gridDim=dim3(2);config.blockDim=dim3(512);
  cudaLaunchAttribute attr{};attr.id=cudaLaunchAttributeClusterDimension;attr.val.clusterDim={2,1,1};config.attrs=&attr;config.numAttrs=1;
  for(int producers:{1,4,8})for(int delay:{128,512,2048})for(int mode:{0,1,2}){
    std::vector<unsigned long long> samples;
    for(int rep=0;rep<5;rep++){
      ck(cudaMemset(spans,0,iterations*sizeof(unsigned long long)));
      ck(cudaLaunchKernelEx(&config,cluster_return,spans,counts,iterations,producers,mode,delay));ck(cudaDeviceSynchronize());
      std::vector<unsigned> got(1024);ck(cudaMemcpy(got.data(),counts,got.size()*sizeof(unsigned),cudaMemcpyDeviceToHost));
      for(int r=0;r<2;r++)for(int t=0;t<512;t++){
        unsigned expected=(t/32<producers && (mode==2 || r==mode))?iterations:0;
        if(got[r*512+t]!=expected){fprintf(stderr,"Incorrect arrival count rank%d thread%d got%u expected%u\n",r,t,got[r*512+t],expected);return 2;}
      }
      std::vector<unsigned long long> times(iterations);ck(cudaMemcpy(times.data(),spans,times.size()*sizeof(unsigned long long),cudaMemcpyDeviceToHost));
      for(auto t:times)if(!t || t>1000000){fprintf(stderr,"Invalid same-SM span\n");return 3;}
      if(rep>=2)samples.insert(samples.end(),times.begin()+10,times.end());
    }
    std::sort(samples.begin(),samples.end());
    printf("{\"producer_warps_per_cta\":%d,\"mode\":%d,\"pre_delay\":%d,\"samples\":%zu,\"min_cycles\":%llu,\"median_cycles\":%llu,\"p90_cycles\":%llu}\n",producers,mode,delay,samples.size(),samples[0],samples[samples.size()/2],samples[samples.size()*9/10]);fflush(stdout);
  }
  ck(cudaFree(spans));ck(cudaFree(counts));
}
