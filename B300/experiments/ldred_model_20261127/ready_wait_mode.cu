// Independent ready-barrier dependency stream, with full per-launch outputs.
// Build TEST_WAIT once; the paired TRYWAIT changes only the SASS mode bit.
#include <cuda_runtime.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA %s\n",cudaGetErrorString(e));exit(2);}}
__global__ void ready_wait_mode(unsigned* output,unsigned long long* times,int iterations,int active,int complete){
  __shared__ __align__(16) unsigned long long barriers[2];
  unsigned base=unsigned(__cvta_generic_to_shared(barriers));
  if(threadIdx.x==0){
    asm volatile("mbarrier.init.shared::cta.b64 [%0],1; mbarrier.init.shared::cta.b64 [%1],1; fence.mbarrier_init.release.cluster;"::"r"(base),"r"(base+8):"memory");
  }
  __syncthreads();
  if(threadIdx.x==0 && complete){
    asm volatile("{.reg .b64 s; mbarrier.arrive.shared::cta.b64 s,[%0]; mbarrier.arrive.shared::cta.b64 s,[%1];}"::"r"(base),"r"(base+8):"memory");
  }
  __syncthreads();
  unsigned warp=threadIdx.x/32,addr=base,sum=0;
  unsigned long long begin=0,end=0;
  if(warp<unsigned(active)){
    asm volatile("mov.u64 %0,%%clock64;":"=l"(begin)::"memory");
    #pragma unroll 1
    for(int it=0;it<iterations;it++){
      #pragma unroll
      for(int j=0;j<64;j++){
        unsigned flag,next;
        asm volatile("{.reg .pred p; mbarrier.test_wait.parity.shared::cta.b64 p,[%2],0; selp.u32 %0,%3,%4,p; selp.u32 %1,1,0,p;}"
                     :"=r"(next),"=r"(flag):"r"(addr),"r"(base),"r"(base+8):"memory");
        addr=next;sum+=flag;
      }
    }
  }
  // Fixed exit stores force every counted predicate and final selected address
  // to be consumed. They are a fitted intercept, not a per-test latency.
  asm volatile("st.global.u32 [%0],%1; st.global.u32 [%2],%3; st.global.u32 [%4],%5;"
      ::"l"(output+threadIdx.x*3),"r"(sum),"l"(output+threadIdx.x*3+1),"r"(addr),"l"(output+threadIdx.x*3+2),"r"(base):"memory");
  if(warp<unsigned(active))asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
  if(threadIdx.x%32==0){times[warp*2]=begin;times[warp*2+1]=end;}
}
static uint64_t hash_bytes(const void* data,size_t count){const auto* b=(const unsigned char*)data;uint64_t h=14695981039346656037ull;for(size_t i=0;i<count;i++){h^=b[i];h*=1099511628211ull;}return h;}
int main(int argc,char** argv){
  if(argc!=3)return 1;std::string dir=argv[1];bool smoke=!strcmp(argv[2],"smoke");bool reverse=!strcmp(argv[2],"reverse");
  unsigned* output;unsigned long long* times;ck(cudaMalloc(&output,512*3*4));ck(cudaMalloc(&times,16*2*8));
  cudaFuncAttributes attr{};ck(cudaFuncGetAttributes(&attr,ready_wait_mode));
  int dynamic=179632-int(attr.sharedSizeBytes);ck(cudaFuncSetAttribute(ready_wait_mode,cudaFuncAttributeMaxDynamicSharedMemorySize,dynamic));
  printf("REGS=%d LOCAL=%zu STATIC=%zu DYNAMIC=%d\n",attr.numRegs,attr.localSizeBytes,attr.sharedSizeBytes,dynamic);fflush(stdout);
  std::vector<int> ws=smoke?std::vector<int>{1}:std::vector<int>{1,4,8,16};
  std::vector<int> ns=smoke?std::vector<int>{1}:std::vector<int>{16,64,256};
  std::vector<int> states=smoke?std::vector<int>{0,1}:std::vector<int>{1};
  if(reverse){std::reverse(ws.begin(),ws.end());std::reverse(ns.begin(),ns.end());}
  for(int complete:states)for(int active:ws)for(int iterations:ns){
    std::string key="w"+std::to_string(active)+"_n"+std::to_string(iterations)+"_c"+std::to_string(complete);
    FILE* raw=fopen((dir+"/"+key+".bin").c_str(),"wb");if(!raw)return 3;
    int repetitions=smoke?1:20;
    std::vector<unsigned> host(512*3);std::vector<unsigned long long> clocks(32);
    for(int rep=0;rep<repetitions;rep++){
      ready_wait_mode<<<1,512,dynamic>>>(output,times,iterations,active,complete);ck(cudaGetLastError());ck(cudaDeviceSynchronize());
      ck(cudaMemcpy(host.data(),output,host.size()*4,cudaMemcpyDeviceToHost));ck(cudaMemcpy(clocks.data(),times,clocks.size()*8,cudaMemcpyDeviceToHost));
      unsigned base=host[2];if(base%8)return 4;
      for(int t=0;t<512;t++){
        bool participating=t/32<active;unsigned expected=participating?unsigned(64*iterations*complete):0;
        unsigned address=base+(participating && !complete?8:0);
        if(host[t*3]!=expected||host[t*3+1]!=address||host[t*3+2]!=base){fprintf(stderr,"BAD OUTPUT t=%d got=%u addr=%u expected=%u addr=%u\n",t,host[t*3],host[t*3+1],expected,address);return 5;}
      }
      unsigned long long maximum=0;
      for(int w=0;w<16;w++){
        if(w<active){if(!clocks[w*2]||clocks[w*2+1]<=clocks[w*2])return 6;maximum=std::max(maximum,clocks[w*2+1]-clocks[w*2]);}
        else if(clocks[w*2]||clocks[w*2+1])return 7;
      }
      if(fwrite(host.data(),4,host.size(),raw)!=host.size()||fwrite(clocks.data(),8,clocks.size(),raw)!=clocks.size())return 8;
      printf("{\"key\":\"%s\",\"active\":%d,\"iterations\":%d,\"complete\":%d,\"rep\":%d,\"warmup\":%s,\"max_span\":%llu,\"output_fnv\":\"%llu\",\"clock_fnv\":\"%llu\",\"pass\":true}\n",key.c_str(),active,iterations,complete,rep,(!smoke&&rep<10)?"true":"false",maximum,(unsigned long long)hash_bytes(host.data(),host.size()*4),(unsigned long long)hash_bytes(clocks.data(),clocks.size()*8));fflush(stdout);
    }
    fclose(raw);
  }
  ck(cudaFree(output));ck(cudaFree(times));printf("READY_WAIT_ALL_PASS\n");
}
