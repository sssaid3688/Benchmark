// Independent branch issue experiment. The host loads audited native modules.
// The raw compiled IMAD body is a patch scaffold, never a measured variant.
#include <cuda_runtime.h>
#include <cuda.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"%s\n",cudaGetErrorString(e));exit(1);}}
static void dc(CUresult e){if(e!=CUDA_SUCCESS){const char* s=nullptr;cuGetErrorString(e,&s);fprintf(stderr,"%s\n",s);exit(2);}}
template<int PAIRS> __global__ void uniform_branch(uint32_t* out,uint64_t* clocks,int iterations,unsigned mask,unsigned mul,unsigned add){
  int w=threadIdx.x/32;unsigned total=threadIdx.x+1;
  uint64_t begin=0,end=0;
  __syncthreads();
  if(mask&(1u<<w)){
    asm volatile("mov.u64 %0,%%clock64;":"=l"(begin)::"memory");
    #pragma unroll 1
    for(int it=0;it<iterations;it++){
      #pragma unroll
      for(int j=0;j<2*PAIRS;j++)asm volatile("mad.lo.u32 %0,%0,%1,%2;":"+r"(total):"r"(mul),"r"(add));
    }
    asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
  }
  out[threadIdx.x]=total;
  if(threadIdx.x%32==0)clocks[w]=end-begin;
}
// Force all three native kernels into the cubin while driver host uses names.
void instantiate(uint32_t* p,uint64_t* t){
  uniform_branch<16><<<1,512>>>(p,t,1,1,3,7);
  uniform_branch<32><<<1,512>>>(p,t,1,1,3,7);
  uniform_branch<64><<<1,512>>>(p,t,1,1,3,7);
}
int main(int argc,char**argv){
  if(argc!=2)return 3;
  uint32_t* out;uint64_t* clocks;ck(cudaMalloc(&out,512*4));ck(cudaMalloc(&clocks,16*8));
  CUmodule mod;dc(cuModuleLoad(&mod,argv[1]));
  for(int pairs:{16,32,64}){
    char name[96];snprintf(name,sizeof(name),"_Z14uniform_branchILi%dEEvPjPmijjj",pairs);
    CUfunction fn;dc(cuModuleGetFunction(&fn,mod,name));int stat,regs;
    dc(cuFuncGetAttribute(&stat,CU_FUNC_ATTRIBUTE_SHARED_SIZE_BYTES,fn));
    dc(cuFuncGetAttribute(&regs,CU_FUNC_ATTRIBUTE_NUM_REGS,fn));int dynamic=179632-stat;
    dc(cuFuncSetAttribute(fn,CU_FUNC_ATTRIBUTE_MAX_DYNAMIC_SHARED_SIZE_BYTES,dynamic));
    for(unsigned mask:{1u,15u,4369u})for(int iterations:{64,256,1024}){
      std::vector<uint64_t> samples;
      for(int rep=0;rep<20;rep++){
        unsigned mul=3,add=7;void* args[]={&out,&clocks,&iterations,&mask,&mul,&add};
        dc(cuLaunchKernel(fn,1,1,1,512,1,1,dynamic,nullptr,args,nullptr));ck(cudaDeviceSynchronize());
        std::vector<uint32_t> got(512);std::vector<uint64_t> times(16);
        ck(cudaMemcpy(got.data(),out,512*4,cudaMemcpyDeviceToHost));ck(cudaMemcpy(times.data(),clocks,16*8,cudaMemcpyDeviceToHost));
        for(int i=0;i<512;i++)if(got[i]!=unsigned(i+1)){fprintf(stderr,"BAD DATA %d %u\n",i,got[i]);return 4;}
        for(int w=0;w<16;w++)if(bool(times[w])!=bool(mask&(1u<<w))){fprintf(stderr,"BAD PARTICIPATION\n");return 5;}
        if(rep>=10)samples.push_back(*std::max_element(times.begin(),times.end()));
      }
      std::sort(samples.begin(),samples.end());
      printf("{\"pairs\":%d,\"mask\":%u,\"iterations\":%d,\"samples\":10,\"min\":%llu,\"median\":%llu,\"max\":%llu,\"registers\":%d,\"static_shared\":%d,\"dynamic_shared\":%d}\n",pairs,mask,iterations,(unsigned long long)samples.front(),(unsigned long long)samples[5],(unsigned long long)samples.back(),regs,stat,dynamic);fflush(stdout);
    }
  }
  ck(cudaFree(out));ck(cudaFree(clocks));
}
