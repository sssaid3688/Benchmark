// Dependent TMEM load/max chains. The next load address depends on the previous
// max, and all final loaded values reach HBM. Allocation/init are outside clocks.
#include <cuda_runtime.h>
#include <cuda.h>
#include <cute/arch/copy_sm100.hpp>
#include <cute/arch/tmem_allocator_sm100.hpp>
#include <cutlass/arch/barrier.h>
#include <algorithm>
#include <cstdint>
#include <cmath>
#include <cstring>
#include <cstdio>
#include <cstdlib>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"%s\n",cudaGetErrorString(e));exit(1);}}
#ifdef TMEM_DRIVER_MODULE
static CUfunction external_kernels[5];
static void dck(CUresult e){if(e!=CUDA_SUCCESS){const char* s=nullptr;cuGetErrorString(e,&s);fprintf(stderr,"%s\n",s);exit(1);}}
#endif

#define R32(v) v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],v[8],v[9],v[10],v[11],v[12],v[13],v[14],v[15],v[16],v[17],v[18],v[19],v[20],v[21],v[22],v[23],v[24],v[25],v[26],v[27],v[28],v[29],v[30],v[31]
#define R64(v) R32(v),v[32],v[33],v[34],v[35],v[36],v[37],v[38],v[39],v[40],v[41],v[42],v[43],v[44],v[45],v[46],v[47],v[48],v[49],v[50],v[51],v[52],v[53],v[54],v[55],v[56],v[57],v[58],v[59],v[60],v[61],v[62],v[63]
template<int Mode> __global__ void tmem_chain(uint32_t* sink,uint64_t* times,int iterations,uint32_t salt){
  __shared__ uint32_t tb;
  int warp=threadIdx.x/32,lane=threadIdx.x%32;
  cute::TMEM::Allocator1Sm alloc;
  if(warp==0)alloc.allocate(256,&tb);
  __syncthreads();
  if(warp==0)alloc.release_allocation_lock();
  // Every active warp writes disjoint TMEM rows/columns, no benign data races.
  uint32_t base=tb+((warp%4)*32u<<16)+(warp/4)*128;
  uint32_t v[64];
  #pragma unroll
  for(int j=0;j<64;j++)v[j]=__float_as_uint(.25f+(lane+1)*.0001f+j*.001f+(salt&3)*.00001f);
  cute::SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b64x::copy(R64(v),base);
  cute::SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b64x::copy(R64(v),base+64);
  cutlass::arch::fence_view_async_tmem_store();
  __syncthreads();
  uint32_t addr=base;
  uint64_t start;
  asm volatile("mov.u64 %0,%%clock64;":"=l"(start)::"memory");
  addr+=uint32_t(start&1)*32;
  float mx=0;
  #pragma unroll 1
  for(int i=0;i<iterations;i++){
    // build_tmem.py also places nounroll at PTX MODULE scope: the emitted
    // statement-level pragma alone did not prevent backend loop unrolling.
    float m0,m1;
    if constexpr(Mode==0 || Mode==3){
      cute::SM100::TMEM::LOAD_STAT::SM100_TMEM_LOAD_STAT_32dp32b32x::copy(addr,R32(v),m0);
      if constexpr(Mode==0){
        uint32_t* w=v+32;
        cute::SM100::TMEM::LOAD_STAT::SM100_TMEM_LOAD_STAT_32dp32b32x::copy(addr+32,R32(w),m1);
      }
    }else if constexpr(Mode==1 || Mode==4){
      cute::SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b32x::copy(addr,R32(v));
      if constexpr(Mode==1){uint32_t* w=v+32;cute::SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b32x::copy(addr+32,R32(w));}
    }else{
      cute::SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b64x::copy(addr,R64(v));
    }
    cutlass::arch::fence_view_async_tmem_load();
    if constexpr(Mode==0)mx=fmaxf(m0,m1);
    else if constexpr(Mode==3)mx=m0;
    else{
      float a=-INFINITY,b=-INFINITY,c=-INFINITY,d=-INFINITY;
      #pragma unroll
      for(int j=0;j<(Mode==4?32:64);j+=4){
        a=fmaxf(a,__uint_as_float(v[j])); b=fmaxf(b,__uint_as_float(v[j+1]));
        c=fmaxf(c,__uint_as_float(v[j+2]));d=fmaxf(d,__uint_as_float(v[j+3]));
      }
      mx=fmaxf(fmaxf(a,b),fmaxf(c,d));
    }
    // Data-dependent uniform-per-warp address. SHFL adds a documented part of
    // this chain; all modes have the same address path, so report raw slopes.
    uint32_t next=__shfl_sync(0xffffffff,__float_as_uint(mx)&32u,0);
    addr=base+next;
  }
  asm volatile("st.global.u32 [%0],%1;"::"l"(sink+threadIdx.x*66+64),"r"(addr):"memory");
  asm volatile("st.global.u32 [%0],%1;"::"l"(sink+threadIdx.x*66+65),"r"(__float_as_uint(mx)):"memory");
  uint64_t end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
  if(lane==0)times[warp]=end-start;
  #pragma unroll
  for(int j=0;j<(Mode>=3?32:64);j++)sink[threadIdx.x*66+j]=v[j];
  __syncthreads();
  if(warp==0)alloc.free(tb,256);
}
template<int M>void run(uint32_t* out,uint64_t* cyc){
  for(int warps:{1,4,8})for(int iters:{64,256,1024}){
    std::vector<uint64_t> samples;
    for(int rep=0;rep<9;rep++){
#ifdef TMEM_DRIVER_MODULE
      uint32_t salt=17;
      void* args[]={&out,&cyc,&iters,&salt};
      dck(cuLaunchKernel(external_kernels[M],1,1,1,warps*32,1,1,0,nullptr,args,nullptr));
#else
      tmem_chain<M><<<1,warps*32>>>(out,cyc,iters,17);
#endif
      ck(cudaGetLastError());ck(cudaDeviceSynchronize());
      std::vector<uint64_t> v(warps);ck(cudaMemcpy(v.data(),cyc,warps*8,cudaMemcpyDeviceToHost));
      std::vector<uint32_t> h(warps*32*66);ck(cudaMemcpy(h.data(),out,h.size()*4,cudaMemcpyDeviceToHost));
      for(int th=0;th<warps*32;th++){
        bool match=false;
        for(int offset:{0,32}){
          bool good=true;
          for(int j=0;j<(M>=3?32:64);j++){
            float actual;uint32_t u=h[th*66+j];std::memcpy(&actual,&u,4);
            float expect=.25f+((th%32)+1)*.0001f+((j+offset)%64)*.001f+.00001f;
            if(!std::isfinite(actual)||std::abs(actual-expect)>1e-6f)good=false;
          }
          match|=good;
        }
        if(!match){fprintf(stderr,"TMEM data validation failed mode=%d thread=%d\n",M,th);exit(2);}
        float actual_max;uint32_t mx_bits=h[th*66+65];std::memcpy(&actual_max,&mx_bits,4);
        float expected_max=-INFINITY;
        for(int j=0;j<(M>=3?32:64);j++){
          float value;uint32_t u=h[th*66+j];std::memcpy(&value,&u,4);
          expected_max=std::max(expected_max,value);
        }
        if(!std::isfinite(actual_max)||std::abs(actual_max-expected_max)>1e-6f){
          fprintf(stderr,"TMEM max validation failed mode=%d thread=%d actual=%g expected=%g\n",M,th,actual_max,expected_max);exit(3);
        }
      }
      if(rep>=2)samples.push_back(*std::max_element(v.begin(),v.end()));
    }
    std::sort(samples.begin(),samples.end());
    printf("{\"mode\":%d,\"warps\":%d,\"iterations\":%d,\"min_cycles\":%llu,\"median_cycles\":%llu}\n",M,warps,iters,(unsigned long long)samples[0],(unsigned long long)samples[3]);fflush(stdout);
  }
}
int main(int argc,char** argv){
  uint32_t* out;uint64_t* cyc;ck(cudaMalloc(&out,256*66*4));ck(cudaMalloc(&cyc,8*8));
#ifdef TMEM_DRIVER_MODULE
  if(argc!=2){fprintf(stderr,"Usage: %s tmem_microbench.cubin\n",argv[0]);return 1;}
  CUmodule module;dck(cuModuleLoad(&module,argv[1]));
  for(int mode=0;mode<5;mode++){
    char name[128];snprintf(name,sizeof(name),"_Z10tmem_chainILi%dEEvPjPmij",mode);
    dck(cuModuleGetFunction(&external_kernels[mode],module,name));
  }
#endif
  run<0>(out,cyc);run<1>(out,cyc);run<2>(out,cyc);run<3>(out,cyc);run<4>(out,cyc);
#ifdef TMEM_DRIVER_MODULE
  dck(cuModuleUnload(module));
#endif
  ck(cudaFree(out));ck(cudaFree(cyc));
}
