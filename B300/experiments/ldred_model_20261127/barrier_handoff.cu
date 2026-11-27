// Independent mbarrier producer->consumer wake-up latency. Not an FA kernel.
// GPU clock64 stamps share one SM. Delayed arrival ensures consumer is waiting.
#include <cuda_runtime.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"%s\n",cudaGetErrorString(e));exit(1);}}
__global__ void handoff(uint64_t* times,int rounds,int delay){
 __shared__ uint64_t barrier;
 __shared__ volatile uint32_t ready[9];
 uint32_t addr=uint32_t(__cvta_generic_to_shared(&barrier));
 int warp=threadIdx.x/32,lane=threadIdx.x%32,n=blockDim.x/32-1;
 if(threadIdx.x==0)asm volatile("mbarrier.init.shared::cta.b64 [%0],1; fence.mbarrier_init.release.cluster;"::"r"(addr):"memory");
 __syncthreads();
 #pragma unroll 1
 for(int it=0;it<rounds;it++){
   if(threadIdx.x==0)for(int w=1;w<=n;w++)ready[w]=0;
   __syncthreads();
   if(warp>0){
     if(lane==0){ready[warp]=1;__threadfence_block();}
     uint32_t done;
     do{asm volatile("{.reg .pred p; mbarrier.try_wait.parity.shared::cta.b64 p,[%1],%2,0x989680; selp.u32 %0,1,0,p;}"
       :"=r"(done):"r"(addr),"r"(uint32_t(it&1)):"memory");}while(!done);
     uint64_t end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
     if(lane==0)times[it*11+warp+1]=end;
   }else if(lane==0){
     for(int w=1;w<=n;w++)while(ready[w]!=1){}
     uint64_t t0;asm volatile("mov.u64 %0,%%clock64;":"=l"(t0)::"memory");
     uint64_t now;
     do{asm volatile("mov.u64 %0,%%clock64;":"=l"(now)::"memory");}while(now-t0<uint32_t(delay));
     uint64_t before,after;
     asm volatile("mov.u64 %0,%%clock64;":"=l"(before)::"memory");
     asm volatile("{.reg .b64 state; mbarrier.arrive.shared::cta.b64 state,[%0];}"::"r"(addr):"memory");
     asm volatile("mov.u64 %0,%%clock64;":"=l"(after)::"memory");
     times[it*11]=before;times[it*11+1]=after;
   }
   __syncthreads();
 }
}
int main(){constexpr int rounds=256;uint64_t* out;ck(cudaMalloc(&out,rounds*11*8));
 for(int warps:{1,4,8})for(int delay:{128,512,2048,8192}){
   std::vector<uint64_t> samples,arrive;
   for(int rep=0;rep<5;rep++){
     handoff<<<1,(warps+1)*32>>>(out,rounds,delay);ck(cudaGetLastError());ck(cudaDeviceSynchronize());
     std::vector<uint64_t> h(rounds*11);ck(cudaMemcpy(h.data(),out,h.size()*8,cudaMemcpyDeviceToHost));
     for(int i=0;i<rounds;i++){
       uint64_t before=h[i*11],after=h[i*11+1];
       if(!before||after<before){fprintf(stderr,"Invalid producer stamps\n");return 2;}
       for(int w=1;w<=warps;w++)if(h[i*11+w+1]<=before){fprintf(stderr,"Consumer resumed before arrival\n");return 2;}
       if(rep>=2 && i>=10){
         uint64_t last=*std::max_element(h.begin()+i*11+2,h.begin()+i*11+2+warps);
         samples.push_back(last-before);arrive.push_back(after-before);
       }
     }
   }
   std::sort(samples.begin(),samples.end());std::sort(arrive.begin(),arrive.end());
   printf("{\"consumer_warps\":%d,\"delay_cycles\":%d,\"samples\":%zu,\"handoff_min\":%llu,\"handoff_median\":%llu,\"handoff_p90\":%llu,\"arrive_bracket_min\":%llu}\n",warps,delay,samples.size(),(unsigned long long)samples[0],(unsigned long long)samples[samples.size()/2],(unsigned long long)samples[samples.size()*9/10],(unsigned long long)arrive[0]);fflush(stdout);
 }
 ck(cudaFree(out));}
