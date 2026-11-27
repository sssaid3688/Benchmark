// Independent local/peer/all-producer arrival to SM0, using global timestamps.
// Target-specific globaltimer behavior is checked against same-kernel SM clocks.
#include <cuda_runtime.h>
#include <cooperative_groups.h>
#include <cute/tensor.hpp>
#include <cutlass/arch/barrier.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"%s\n",cudaGetErrorString(e));exit(1);}}
__global__ void global_handoff(uint64_t* stamps,uint64_t* calibration,unsigned* checks,
                              int rounds,int producers,int mode,int delay){
  __shared__ __align__(16) uint64_t returned;
  __shared__ volatile unsigned payload[256];
  auto cluster=cooperative_groups::this_cluster();
  int rank=cluster.block_rank(),warp=threadIdx.x/32,lane=threadIdx.x%32;
  if(threadIdx.x==0)cutlass::arch::ClusterBarrier::init(&returned,producers*32*(mode==2?2:1));
  cutlass::arch::fence_barrier_init();cluster.sync();
  unsigned arrival_count=0,data_sum=0;
  #pragma unroll 1
  for(int it=0;it<rounds;it++){
    cluster.sync();
    if(rank==0&&warp==12){
      cutlass::arch::ClusterBarrier::wait(&returned,it&1);
      uint64_t end;asm volatile("mov.u64 %0,%%globaltimer;":"=l"(end)::"memory");
      for(int r=0;r<2;r++)if(mode==2||mode==r){
        auto remote=cluster.map_shared_rank(const_cast<unsigned*>(payload),r);
        for(int w=0;w<producers;w++)data_sum+=remote[w*32+lane];
      }
      if(lane==0)stamps[it*17+16]=end;
    }else if(warp<producers&&(mode==2||rank==mode)){
      uint64_t a=clock64();while(clock64()-a<unsigned(delay)){}
      payload[threadIdx.x]=it+1;
      uint32_t addr=cute::cast_smem_ptr_to_uint(&returned)&0xfeffffffu;
      uint64_t begin;
      asm volatile("mov.u64 %0,%%globaltimer;\n"
                   "mbarrier.arrive.shared::cluster.b64 _,[%1];\n"
                   :"=l"(begin):"r"(addr):"memory");
      arrival_count++;
      if(lane==0)stamps[it*17+rank*8+warp]=begin;
    }
    cluster.sync();
  }
  // Long same-SM clock/globaltimer bracket on each SM, outside all samples.
  if(warp==15){
    uint64_t c0,g0,g1,c1,now;
    asm volatile("mov.u64 %0,%%clock64; mov.u64 %1,%%globaltimer;":"=l"(c0),"=l"(g0)::"memory");
    do{now=clock64();}while(now-c0<100000u);
    asm volatile("mov.u64 %0,%%globaltimer; mov.u64 %1,%%clock64;":"=l"(g1),"=l"(c1)::"memory");
    if(lane==0){calibration[rank*4]=c0;calibration[rank*4+1]=g0;calibration[rank*4+2]=g1;calibration[rank*4+3]=c1;}
  }
  checks[(rank*512+threadIdx.x)*2]=arrival_count;
  checks[(rank*512+threadIdx.x)*2+1]=data_sum;
  cluster.sync();
}
int main(){
  int rounds=128;uint64_t *stamps,*cal;unsigned* checks;
  ck(cudaMalloc(&stamps,rounds*17*8));ck(cudaMalloc(&cal,8*8));ck(cudaMalloc(&checks,1024*2*4));
  cudaFuncAttributes fn{};ck(cudaFuncGetAttributes(&fn,global_handoff));int dynamic=179632-int(fn.sharedSizeBytes);
  ck(cudaFuncSetAttribute(global_handoff,cudaFuncAttributeMaxDynamicSharedMemorySize,dynamic));
  cudaLaunchConfig_t cfg{};cfg.gridDim=dim3(2);cfg.blockDim=dim3(512);cfg.dynamicSmemBytes=dynamic;
  cudaLaunchAttribute attr{};attr.id=cudaLaunchAttributeClusterDimension;attr.val.clusterDim={2,1,1};cfg.attrs=&attr;cfg.numAttrs=1;
  fprintf(stderr,"STATIC_SHARED=%zu DYNAMIC_SHARED=%d REGISTERS=%d\n",fn.sharedSizeBytes,dynamic,fn.numRegs);
  for(int producers:{1,4,8})for(int delay:{128,512,2048})for(int mode:{0,1,2}){
    std::vector<uint64_t> samples;std::vector<double> ratio0,ratio1;
    for(int rep=0;rep<20;rep++){
      ck(cudaMemset(stamps,0,rounds*17*8));
      ck(cudaLaunchKernelEx(&cfg,global_handoff,stamps,cal,checks,rounds,producers,mode,delay));ck(cudaDeviceSynchronize());
      std::vector<uint64_t> t(rounds*17),c(8);std::vector<unsigned> out(2048);
      ck(cudaMemcpy(t.data(),stamps,t.size()*8,cudaMemcpyDeviceToHost));ck(cudaMemcpy(c.data(),cal,64,cudaMemcpyDeviceToHost));
      ck(cudaMemcpy(out.data(),checks,out.size()*4,cudaMemcpyDeviceToHost));
      for(int r=0;r<2;r++)for(int tid=0;tid<512;tid++){
        unsigned count=(tid/32<producers&&(mode==2||r==mode))?rounds:0;
        unsigned sum=(r==0&&tid/32==12)?producers*(mode==2?2:1)*rounds*(rounds+1)/2:0;
        if(out[(r*512+tid)*2]!=count||out[(r*512+tid)*2+1]!=sum){fprintf(stderr,"BAD DATA r%d t%d\n",r,tid);return 2;}
      }
      for(int r=0;r<2;r++)if(c[r*4+2]<=c[r*4+1]||c[r*4+3]<=c[r*4]){fprintf(stderr,"BAD CALIBRATION\n");return 3;}
      if(rep>=10){ratio0.push_back(double(c[3]-c[0])/double(c[2]-c[1]));ratio1.push_back(double(c[7]-c[4])/double(c[6]-c[5]));}
      for(int it=0;it<rounds;it++){
        uint64_t last=0;
        for(int r=0;r<2;r++)for(int w=0;w<8;w++){
          bool active=w<producers&&(mode==2||r==mode);uint64_t v=t[it*17+r*8+w];
          if(bool(v)!=active){fprintf(stderr,"BAD TIMESTAMP PARTICIPATION\n");return 4;}
          last=std::max(last,v);
        }
        if(t[it*17+16]<last||!last){fprintf(stderr,"EARLY RECEIVER CLOCK delta=%lld\n",(long long)(t[it*17+16]-last));return 5;}
        if(rep>=10&&it>=10)samples.push_back(t[it*17+16]-last);
      }
    }
    auto sorted=samples;std::sort(sorted.begin(),sorted.end());std::sort(ratio0.begin(),ratio0.end());std::sort(ratio1.begin(),ratio1.end());
    printf("{\"producers\":%d,\"delay\":%d,\"mode\":%d,\"samples\":%zu,\"min_ns\":%llu,\"median_ns\":%llu,\"p90_ns\":%llu,\"cycles_per_ns_rank0\":[%.9f,%.9f,%.9f],\"cycles_per_ns_rank1\":[%.9f,%.9f,%.9f],\"raw_ns\":[",producers,delay,mode,samples.size(),(unsigned long long)sorted[0],(unsigned long long)sorted[sorted.size()/2],(unsigned long long)sorted[sorted.size()*9/10],ratio0[0],ratio0[5],ratio0[9],ratio1[0],ratio1[5],ratio1[9]);
    for(size_t j=0;j<samples.size();j++)printf("%s%llu",j?",":"",(unsigned long long)samples[j]);printf("]}\n");fflush(stdout);
  }
  ck(cudaFree(stamps));ck(cudaFree(cal));ck(cudaFree(checks));
}
