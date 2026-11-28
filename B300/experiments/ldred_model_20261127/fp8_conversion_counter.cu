// Same executable, runtime conversion predicate; feedback is common to both arms.
// Hardware-counter attribution only. Timings are not FA-model inputs.
#include <cuda_runtime.h>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA %s\n",cudaGetErrorString(e));exit(1);}}
static uint32_t bits(float f){uint32_t u;memcpy(&u,&f,4);return u;}
static float value(uint32_t u){float f;memcpy(&f,&u,4);return f;}
static uint8_t encode(float f){
  unsigned sign=std::signbit(f)?128:0;double a=std::fabs(double(f)),best=1e300;unsigned code=0;
  for(unsigned c=0;c<127;c++){
    unsigned e=c>>3,m=c&7;double v=e?std::ldexp(1.0+m/8.0,int(e)-7):std::ldexp(double(m),-9);
    double d=std::fabs(v-a);if(d<best||(d==best&&!(c&1))){best=d;code=c;}
  }
  return uint8_t(sign|code);
}
__device__ __forceinline__ uint32_t step(uint32_t x,float y,int enabled){
  uint32_t out;
  asm volatile("{.reg .pred p;.reg .b16 lo,hi;.reg .b32 c;"
    "setp.ne.u32 p,%3,0;mov.b32 {lo,hi},%1;"
    "@p cvt.rn.satfinite.e4m3x2.f32 lo,%1,%2;"
    "mov.b32 c,{lo,0};or.b32 %0,c,0x3f000000;}"
    :"=r"(out):"r"(x),"f"(y),"r"(enabled));
  return out;
}
__global__ void fp8_conversion_counter(const uint32_t* in,uint32_t* out,int iterations,int enabled){
  uint32_t x[8];float y[8];
  #pragma unroll
  for(int j=0;j<8;j++){x[j]=in[threadIdx.x*16+j];y[j]=__uint_as_float(in[threadIdx.x*16+8+j]);}
  __syncthreads();
  if(threadIdx.x<128){
    #pragma unroll 1
    for(int k=0;k<iterations;k++){
      #pragma unroll
      for(int i=0;i<128;i++)x[i%8]=step(x[i%8],y[i%8],enabled);
    }
  }
  #pragma unroll
  for(int j=0;j<8;j++)out[threadIdx.x*8+j]=x[j];
}
int main(int argc,char**argv){
  int iterations=argc>1?atoi(argv[1]):16,enabled=argc>2?atoi(argv[2]):1;
  if(iterations<1||iterations>2048||(enabled!=0&&enabled!=1))return 9;
  ck(cudaFuncSetAttribute(fp8_conversion_counter,cudaFuncAttributeMaxDynamicSharedMemorySize,179632));
  std::vector<uint32_t> h(512*16),want(512*8),got(512*8);uint64_t digest=1469598103934665603ull;
  for(int t=0;t<512;t++)for(int j=0;j<8;j++){
    uint32_t x=bits(0.625f+float(j)/16)+(t&15);float y=1.0f+float(j)/8;
    h[t*16+j]=x;h[t*16+8+j]=bits(y);
    if(t<128)for(int k=0;k<iterations*16;k++){
      uint32_t lo=enabled?(uint32_t(encode(value(x)))<<8)|encode(y):(x&65535);
      x=0x3f000000u|lo;
    }
    want[t*8+j]=x;
  }
  uint32_t *d_in,*d_out;ck(cudaMalloc(&d_in,h.size()*4));ck(cudaMalloc(&d_out,got.size()*4));
  ck(cudaMemcpy(d_in,h.data(),h.size()*4,cudaMemcpyHostToDevice));
  fp8_conversion_counter<<<1,512,179632>>>(d_in,d_out,iterations,enabled);
  ck(cudaGetLastError());ck(cudaDeviceSynchronize());ck(cudaMemcpy(got.data(),d_out,got.size()*4,cudaMemcpyDeviceToHost));
  for(size_t i=0;i<got.size();i++){
    if(got[i]!=want[i]){fprintf(stderr,"MISMATCH index%zu got%08x want%08x\n",i,got[i],want[i]);return 4;}
    digest=(digest^got[i])*1099511628211ull;
  }
  printf("{\"iterations\":%d,\"enabled\":%d,\"checked\":%zu,\"pass\":true,\"digest\":%llu}\n",iterations,enabled,got.size(),(unsigned long long)digest);
  ck(cudaFree(d_in));ck(cudaFree(d_out));
}
