// Independent instruction calibration; never infer primitive costs from FA latency.
// Runtime input, asm volatile, loop-count slopes, and global output keep work live.
// Inspect generated SASS before interpreting any cycle measurements.
#include <cuda_runtime.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>

static void ck(cudaError_t e) { if(e!=cudaSuccess){fprintf(stderr,"%s\n",cudaGetErrorString(e));exit(1);} }
enum Op { EX2, FMAX3, FFMA, FFMA2, FADD2, CVT2 };
template<Op O> __device__ __forceinline__ uint64_t step(uint64_t bits) {
  union { uint64_t u; float2 f; } a{bits}, b;
  if constexpr(O==EX2) {
    // 2^(-x) remains finite and converges. ptxas should fold NEG into MUFU.
    asm volatile("{ .reg .f32 n; neg.f32 n,%1; ex2.approx.ftz.f32 %0,n; }"
                 :"=f"(b.f.x):"f"(a.f.x));
    b.f.y=a.f.y;
  } else if constexpr(O==FMAX3) {
    asm volatile("max.ftz.f32 %0,%1,%2,%3;" :"=f"(b.f.x):"f"(a.f.x),"f"(a.f.y),"f"(-0.3f));
    b.f.y=a.f.y;
  } else if constexpr(O==FFMA) {
    asm volatile("fma.rn.ftz.f32 %0,%1,0f3F7FBE77,0f38D1B717;" :"=f"(b.f.x):"f"(a.f.x));
    b.f.y=a.f.y;
  } else if constexpr(O==FFMA2) {
    asm volatile("fma.rn.ftz.f32x2 %0,%1,%2,%3;" :"=l"(b.u):"l"(a.u),"l"(0x3f7fbe773f7fbe77ull),"l"(0x38d1b71738d1b717ull));
  } else if constexpr(O==FADD2) {
    asm volatile("add.rn.ftz.f32x2 %0,%1,%2;" :"=l"(b.u):"l"(a.u),"l"(0x38d1b71738d1b717ull));
  } else if constexpr(O==CVT2) {
    // Packed output becomes the next finite-normal input through AND+OR.
    // Report this as a combined chain; do not label it isolated CVT latency.
    uint16_t packed;
    asm volatile("cvt.rn.satfinite.e4m3x2.f32 %0,%1,%2;" :"=h"(packed):"f"(a.f.x),"f"(a.f.y));
    uint32_t u=(uint32_t(packed)&0x007fffffu)|0x3f000000u;
    b.f.x=__uint_as_float(u); b.f.y=a.f.y;
  }
  return b.u;
}

template<Op O,int ILP> __global__ void arithmetic(const uint64_t* input,uint64_t* sink,
                                                uint64_t* cycles,int iterations) {
  uint64_t x[ILP];
  #pragma unroll
  for(int j=0;j<ILP;j++) x[j]=input[threadIdx.x*ILP+j];
  __syncthreads();
  uint64_t t0;
  asm volatile("mov.u64 %0,%%clock64;":"=l"(t0)::"memory");
  // Start timestamp has a live dependency into every chain. Constant cost
  // disappears in the iteration-count slope; it prevents code motion before t0.
  #pragma unroll
  for(int j=0;j<ILP;j++) x[j]^=(t0&1ull);
  #pragma unroll 1
  for(int i=0;i<iterations;i++) {
    #pragma unroll
    for(int r=0;r<64;r++) {
      #pragma unroll
      for(int j=0;j<ILP;j++) x[j]=step<O>(x[j]);
    }
  }
  #pragma unroll
  for(int j=0;j<ILP;j++) {
    // Volatile store consumes every final dependency chain before the end clock.
    asm volatile("st.global.u64 [%0],%1;"::"l"(sink+threadIdx.x*ILP+j),"l"(x[j]):"memory");
  }
  uint64_t t1;
  asm volatile("mov.u64 %0,%%clock64;":"=l"(t1)::"memory");
  if((threadIdx.x&31)==0) cycles[threadIdx.x>>5]=t1-t0;
}

template<Op O,int ILP> void run(const char* name,uint64_t* in,uint64_t* out,uint64_t* cyc) {
  for(int warps: {1,4,8,16,32}) {
    for(int iters: {16,64,256}) {
      std::vector<uint64_t> samples;
      for(int rep=0;rep<9;rep++) {
        arithmetic<O,ILP><<<1,warps*32>>>(in,out,cyc,iters);
        ck(cudaGetLastError()); ck(cudaDeviceSynchronize());
        std::vector<uint64_t> v(warps); ck(cudaMemcpy(v.data(),cyc,warps*sizeof(uint64_t),cudaMemcpyDeviceToHost));
        if(rep>=2) samples.push_back(*std::max_element(v.begin(),v.end()));
      }
      std::sort(samples.begin(),samples.end());
      printf("{\"op\":\"%s\",\"ilp\":%d,\"warps\":%d,\"iterations\":%d,\"unroll\":64,\"min_cycles\":%llu,\"median_cycles\":%llu}\n",
              name,ILP,warps,iters,(unsigned long long)samples[0],(unsigned long long)samples[samples.size()/2]);
      fflush(stdout);
    }
  }
}
int main(int argc,char** argv){
  cudaDeviceProp p{};ck(cudaGetDeviceProperties(&p,0));
  int clock_khz=0;ck(cudaDeviceGetAttribute(&clock_khz,cudaDevAttrClockRate,0));
  printf("{\"gpu\":\"%s\",\"sm\":%d,\"cc\":\"%d.%d\",\"clock_khz\":%d}\n",p.name,p.multiProcessorCount,p.major,p.minor,clock_khz);
  uint64_t *in,*out,*cyc; size_t bytes=1024*8*sizeof(uint64_t);
  ck(cudaMalloc(&in,bytes));ck(cudaMalloc(&out,bytes));ck(cudaMalloc(&cyc,32*sizeof(uint64_t)));
  std::vector<uint64_t> host(bytes/8);
  for(size_t i=0;i<host.size();i++) host[i]=0x3f0000013f000001ull+uint64_t(i&255);
  ck(cudaMemcpy(in,host.data(),bytes,cudaMemcpyHostToDevice));
  if(argc==2 && std::strcmp(argv[1],"--ncu-suite")==0){
    // One launch per operation, same ILP/warp/iteration counts. The counters
    // reveal which execution pipes are shared (especially EX2 vs FP8 CVT).
    // NCU replay timing is deliberately excluded from parameter fitting.
#define NCU_TEST(OP) arithmetic<OP,8><<<1,256>>>(in,out,cyc,64);ck(cudaGetLastError());ck(cudaDeviceSynchronize())
    NCU_TEST(EX2);NCU_TEST(FMAX3);NCU_TEST(FFMA);NCU_TEST(FFMA2);NCU_TEST(FADD2);NCU_TEST(CVT2);
#undef NCU_TEST
    ck(cudaMemcpy(host.data(),out,bytes,cudaMemcpyDeviceToHost));
    uint64_t digest=0;for(auto x:host)digest^=x;
    printf("{\"ncu_suite_sink_xor\":%llu}\n",(unsigned long long)digest);
    ck(cudaFree(in));ck(cudaFree(out));ck(cudaFree(cyc));return 0;
  }
#define TEST(OP) run<OP,1>(#OP,in,out,cyc);run<OP,8>(#OP,in,out,cyc)
  TEST(EX2);TEST(FMAX3);TEST(FFMA);TEST(FFMA2);TEST(FADD2);TEST(CVT2);
  ck(cudaMemcpy(host.data(),out,bytes,cudaMemcpyDeviceToHost));
  uint64_t digest=0;for(auto x:host)digest^=x;
  printf("{\"final_sink_xor\":%llu}\n",(unsigned long long)digest);
  ck(cudaFree(in));ck(cudaFree(out));ck(cudaFree(cyc));
}
