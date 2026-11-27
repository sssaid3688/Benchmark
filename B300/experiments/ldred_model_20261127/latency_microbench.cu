// Additional primitive dependencies for a SASS-derived model, not a timed FA.
#include <cuda_runtime.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"%s\n",cudaGetErrorString(e));exit(1);}}
enum Primitive { CVT_MERGE, SHFL_CHAIN, READY_MBAR, NAMED_BAR, CVT_RAW };
template<Primitive P,int ILP> __global__ void probe(uint32_t* sink,uint64_t* cycles,int iterations,uint32_t seed){
  __shared__ uint64_t barriers[2];
  uint32_t base=uint32_t(__cvta_generic_to_shared(barriers));
  if(threadIdx.x==0){
    asm volatile("mbarrier.init.shared::cta.b64 [%0],1;\n"
                 "mbarrier.init.shared::cta.b64 [%1],1;\n"
                 "fence.mbarrier_init.release.cluster;"::"r"(base),"r"(base+8):"memory");
  }
  __syncthreads();
  if(threadIdx.x==0){
    asm volatile("{.reg .b64 s; mbarrier.arrive.shared::cta.b64 s,[%0];\n"
                 "mbarrier.arrive.shared::cta.b64 s,[%1];}"::"r"(base),"r"(base+8):"memory");
  }
  __syncthreads();
  uint64_t t0;asm volatile("mov.u64 %0,%%clock64;":"=l"(t0)::"memory");
  uint32_t x[ILP];
  #pragma unroll
  for(int j=0;j<ILP;j++)x[j]=(P==READY_MBAR?base+uint32_t(t0&1)*8:seed+uint32_t(t0&1)+j+(P==SHFL_CHAIN?threadIdx.x:0));
  #pragma unroll 1
  for(int it=0;it<iterations;it++){
    #pragma unroll
    for(int k=0;k<64;k++){
      #pragma unroll
      for(int j=0;j<ILP;j++){
        if constexpr(P==CVT_MERGE){
          // Normal-input control: final SASS contains F2FP + PRMT per step.
          // This is a COMPOSITE chain, not isolated conversion latency.
          asm volatile("{.reg .b16 packed; cvt.rn.satfinite.e4m3x2.f32 packed,%1,%2;\n"
                       "mov.b32 %0,{packed,0x3f00};}" :"=r"(x[j]):"f"(__uint_as_float(x[j])),"f"(.5f));
        }else if constexpr(P==SHFL_CHAIN){
          // Dynamic source lane prevents idempotent broadcast CSE. Fixed lane
          // 0 caused ptxas to collapse the 64 shuffles to one; reject that build.
          asm volatile("shfl.sync.idx.b32 %0,%1,%1,31,0xffffffff;":"=r"(x[j]):"r"(x[j]));
        }else if constexpr(P==READY_MBAR){
          asm volatile("{.reg .pred p; mbarrier.try_wait.parity.shared::cta.b64 p,[%1],0,0x989680;\n"
                       "selp.u32 %0,%2,%3,p;}" :"=r"(x[j]):"r"(x[j]),"r"(base),"r"(base+8):"memory");
        }else if constexpr(P==CVT_RAW){
          // Direct packed-bit feedback. Inputs become subnormal after the
          // first step; report this domain explicitly, alongside normal control.
          asm volatile("{.reg .b16 packed; cvt.rn.satfinite.e4m3x2.f32 packed,%1,%2;\n"
                       "mov.b32 %0,{packed,0};}" :"=r"(x[j]):"f"(__uint_as_float(x[j])),"f"(.5f));
        }else{
          asm volatile("bar.sync 3,%0;"::"r"(uint32_t(blockDim.x)):"memory");
        }
      }
    }
  }
  #pragma unroll
  for(int j=0;j<ILP;j++)asm volatile("st.global.u32 [%0],%1;"::"l"(sink+threadIdx.x*ILP+j),"r"(x[j]):"memory");
  uint64_t t1;asm volatile("mov.u64 %0,%%clock64;":"=l"(t1)::"memory");
  if(threadIdx.x%32==0)cycles[threadIdx.x/32]=t1-t0;
  if(threadIdx.x==0)sink[8192]=base;
}
template<Primitive P,int ILP>void run(const char* name,uint32_t* out,uint64_t* cyc){
  for(int warps:{1,4,8,16,32})for(int iters:{16,64,256}){
    std::vector<uint64_t> samples;
    for(int rep=0;rep<9;rep++){
      probe<P,ILP><<<1,warps*32>>>(out,cyc,iters,0x3f000000);
      ck(cudaGetLastError());ck(cudaDeviceSynchronize());
      std::vector<uint64_t> h(warps);ck(cudaMemcpy(h.data(),cyc,warps*8,cudaMemcpyDeviceToHost));
      if(rep>=2)samples.push_back(*std::max_element(h.begin(),h.end()));
    }
    std::vector<uint32_t> values(warps*32*ILP);uint32_t barrier_base=0;
    ck(cudaMemcpy(values.data(),out,values.size()*4,cudaMemcpyDeviceToHost));
    ck(cudaMemcpy(&barrier_base,out+8192,4,cudaMemcpyDeviceToHost));
    for(size_t k=0;k<values.size();k++){
      uint32_t x=values[k];bool ok=true;
      if constexpr(P==CVT_MERGE)ok=(x&0xffff0000u)==0x3f000000u;
      if constexpr(P==CVT_RAW)ok=x<=0xffffu;
      if constexpr(P==READY_MBAR)ok=x==barrier_base;
      if constexpr(P==SHFL_CHAIN)ok=x>=0x3f000000u && x<=0x3f000000u+warps*32+ILP;
      if(!ok){fprintf(stderr,"Primitive output validation failed op=%d at=%zu value=%u\n",int(P),k,x);exit(2);}
    }
    std::sort(samples.begin(),samples.end());
    printf("{\"op\":\"%s\",\"ilp\":%d,\"warps\":%d,\"iterations\":%d,\"unroll\":64,\"min_cycles\":%llu,\"median_cycles\":%llu}\n",name,ILP,warps,iters,(unsigned long long)samples[0],(unsigned long long)samples[3]);fflush(stdout);
  }
}
int main(){
  uint32_t* out;uint64_t* cyc;ck(cudaMalloc(&out,(1024*8+1)*4));ck(cudaMalloc(&cyc,32*8));
  run<CVT_MERGE,1>("CVT_WITH_PRMT_NORMAL",out,cyc);run<CVT_MERGE,8>("CVT_WITH_PRMT_NORMAL",out,cyc);
  run<SHFL_CHAIN,1>("SHFL_CHAIN",out,cyc);run<SHFL_CHAIN,8>("SHFL_CHAIN",out,cyc);
  run<READY_MBAR,1>("READY_MBAR_WITH_SELP",out,cyc);
  run<NAMED_BAR,1>("NAMED_BAR",out,cyc);
  run<CVT_RAW,1>("CVT_RAW_SUBNORMAL_FEEDBACK",out,cyc);run<CVT_RAW,8>("CVT_RAW_SUBNORMAL_FEEDBACK",out,cyc);
  ck(cudaFree(out));ck(cudaFree(cyc));
}
