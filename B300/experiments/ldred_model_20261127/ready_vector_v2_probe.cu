// Independent single PHASECHK result boundary. No FA runtime input.
// The compiler TEST form is the common source; paired native variants are
// statically audited before any launch. Every predicate is saved and checked.
#include <cuda_runtime.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA %s\n",cudaGetErrorString(e));exit(2);}}
__global__ void ready_single_check(unsigned* flags,unsigned long long* clocks,
                                 int windows,unsigned mask,int complete,unsigned offset,unsigned phase){
  extern __shared__ __align__(16) unsigned char arena[];
  unsigned base=unsigned(__cvta_generic_to_shared(arena))+offset;
  // Every destination lane L reads lane L xor L = 0. Lane0 has base xor0.
  // This keeps the address unchanged but prevents trivial identity-shuffle
  // elimination. Entire transformation is before the first barrier/timestamp.
  unsigned lane;
  asm volatile("mov.u32 %0,%%laneid;":"=r"(lane));
  base ^= lane;
  asm volatile("shfl.sync.bfly.b32 %0,%0,%1,31,-1;":"+r"(base):"r"(lane));
  unsigned addr=base+0x2bc20;
  if(threadIdx.x==0){
    asm volatile("mbarrier.init.shared::cta.b64 [%0],1; fence.mbarrier_init.release.cluster;"::"r"(addr):"memory");
  }
  __syncthreads();
  if(threadIdx.x==0 && complete){
    asm volatile("{.reg .b64 s; mbarrier.arrive.shared::cta.b64 s,[%0];}"::"r"(addr):"memory");
  }
  __syncthreads();
  unsigned warp=threadIdx.x/32;
  if((mask>>warp)&1){
    #pragma unroll 1
    for(int i=0;i<windows;i++){
      unsigned long long begin,end;
      unsigned flag;
      asm volatile("{.reg .pred p; mov.u64 %0,%%clock64; "
                   "mbarrier.test_wait.parity.shared::cta.b64 p,[%3],%4; "
                   "mov.u64 %1,%%clock64; selp.u32 %2,1,0,p;}"
                   :"=l"(begin),"=l"(end),"=r"(flag):"r"(addr),"r"(phase):"memory");
      flags[i*512+threadIdx.x]=flag;
      if(threadIdx.x%32==0){
        clocks[(i*16+warp)*2]=begin;
        clocks[(i*16+warp)*2+1]=end;
      }
    }
  }
}
static uint64_t fnv(const void* data,size_t n){uint64_t h=14695981039346656037ull;const auto* b=(const unsigned char*)data;for(size_t i=0;i<n;i++){h^=b[i];h*=1099511628211ull;}return h;}
int main(int argc,char** argv){
  if(argc!=3)return 1;std::string dir=argv[1];bool smoke=!strcmp(argv[2],"smoke"),reverse=bool(strstr(argv[2],"reverse"));
  unsigned* flags;unsigned long long* clocks;ck(cudaMalloc(&flags,128*512*4));ck(cudaMalloc(&clocks,128*16*2*8));
  cudaFuncAttributes attr{};ck(cudaFuncGetAttributes(&attr,ready_single_check));
  int dynamic=179632-int(attr.sharedSizeBytes);ck(cudaFuncSetAttribute(ready_single_check,cudaFuncAttributeMaxDynamicSharedMemorySize,dynamic));
  if(dynamic<0x2bc20+16)return 3;
  printf("REGS=%d LOCAL=%zu STATIC=%zu DYNAMIC=%d\n",attr.numRegs,attr.localSizeBytes,attr.sharedSizeBytes,dynamic);fflush(stdout);
  // Runtime-only heldouts: nonzero address offsets, both ready parities,
  // and two window lengths. Device function is byte-for-byte unchanged.
  struct Config { unsigned offset,phase; int n,complete; };
  std::vector<Config> configs;
  if(smoke){
    for(unsigned offset:{0u,64u})for(unsigned phase:{0u,1u})for(int complete:{0,1})
      configs.push_back({offset,phase,2,complete});
  }else{
    configs={{0,0,32,1},{64,0,128,1},{0,1,128,0},{64,1,32,0}};
  }
  if(reverse)std::reverse(configs.begin(),configs.end());
  for(auto cfg:configs){
    unsigned mask=1,offset=cfg.offset,phase=cfg.phase;
    int n=cfg.n,complete=cfg.complete,expected_active=complete^int(phase);
    std::string key="m1_n"+std::to_string(n)+"_c"+std::to_string(expected_active)+
      "_o"+std::to_string(offset)+"_p"+std::to_string(phase);
    FILE* raw=fopen((dir+"/"+key+".bin").c_str(),"wb");if(!raw)return 4;
    std::vector<unsigned> out(n*512);std::vector<unsigned long long> times(n*32);
    int reps=smoke?1:20;
    for(int rep=0;rep<reps;rep++){
      ck(cudaMemset(flags,0xff,out.size()*4));ck(cudaMemset(clocks,0,times.size()*8));
      ready_single_check<<<1,512,dynamic>>>(flags,clocks,n,mask,complete,offset,phase);
      ck(cudaGetLastError());ck(cudaDeviceSynchronize());
      ck(cudaMemcpy(out.data(),flags,out.size()*4,cudaMemcpyDeviceToHost));ck(cudaMemcpy(times.data(),clocks,times.size()*8,cudaMemcpyDeviceToHost));
      if(fwrite(out.data(),4,out.size(),raw)!=out.size()||fwrite(times.data(),8,times.size(),raw)!=times.size())return 8;
      fflush(raw); // Preserve complete raw buffers even if a check fails.
      unsigned long long lo=~0ull,hi=0;
      for(int i=0;i<n;i++)for(int t=0;t<512;t++){
        unsigned expected=((mask>>(t/32))&1)?unsigned(expected_active):~0u;
        if(out[i*512+t]!=expected){fprintf(stderr,"BAD PREDICATE i=%d t=%d actual=%u expected=%u\n",i,t,out[i*512+t],expected);return 5;}
      }
      for(int i=0;i<n;i++)for(int w=0;w<16;w++){
        auto a=times[(i*16+w)*2],b=times[(i*16+w)*2+1];
        if((mask>>w)&1){if(!a||b<=a||b-a>1000000)return 6;lo=std::min(lo,b-a);hi=std::max(hi,b-a);}
        else if(a||b)return 7;
      }
      printf("{\"key\":\"%s\",\"mask\":%u,\"windows\":%d,\"complete\":%d,\"rep\":%d,\"warmup\":%s,\"min_span\":%llu,\"max_span\":%llu,\"flags_fnv\":\"%llu\",\"clocks_fnv\":\"%llu\",\"pass\":true}\n",key.c_str(),mask,n,expected_active,rep,(!smoke&&rep<10)?"true":"false",lo,hi,(unsigned long long)fnv(out.data(),out.size()*4),(unsigned long long)fnv(times.data(),times.size()*8));fflush(stdout);
    }
    fclose(raw);
  }
  ck(cudaFree(flags));ck(cudaFree(clocks));printf("READY_SINGLE_CHECK_ALL_PASS\n");
}
