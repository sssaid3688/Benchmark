// Independent per-load completion boundaries. No FA timing enters this probe.
// Mode: 0=x2, 1=ldred32, 2=plain32, 3=plain64, 4=2*ldred32, 5=2*plain32.
#include <cuda_runtime.h>
#include <cuda.h>
#include <cute/arch/copy_sm100.hpp>
#include <cute/arch/tmem_allocator_sm100.hpp>
#include <cutlass/arch/barrier.h>
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <cstdio>
#include <cstdlib>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA: %s\n",cudaGetErrorString(e));exit(1);}}
#ifdef STREAM_DRIVER
static CUfunction kernels[3];
static void dck(CUresult e){if(e!=CUDA_SUCCESS){const char* s=nullptr;cuGetErrorString(e,&s);fprintf(stderr,"%s\n",s);exit(1);}}
#endif
#define R32(v) v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],v[8],v[9],v[10],v[11],v[12],v[13],v[14],v[15],v[16],v[17],v[18],v[19],v[20],v[21],v[22],v[23],v[24],v[25],v[26],v[27],v[28],v[29],v[30],v[31]
#define R64(v) R32(v),v[32],v[33],v[34],v[35],v[36],v[37],v[38],v[39],v[40],v[41],v[42],v[43],v[44],v[45],v[46],v[47],v[48],v[49],v[50],v[51],v[52],v[53],v[54],v[55],v[56],v[57],v[58],v[59],v[60],v[61],v[62],v[63]

// Each timed loop has only loads, completion/accumulator work and loop control.
// Fixed address removes the previous SHFL/address dependency confound.
// stride64 matches the native two softmax groups; stride128 is a layout control.
template<int M> __global__ void tmem_stream(uint32_t* out,uint64_t* times,int iterations,int warps,int stride,uint32_t seed){
 __shared__ uint32_t tb;
 int warp=threadIdx.x/32,lane=threadIdx.x%32;
 cute::TMEM::Allocator1Sm alloc;
 if(warp==0)alloc.allocate(256,&tb);
 __syncthreads();if(warp==0)alloc.release_allocation_lock();
 uint32_t addr=tb+((warp%4)*32u<<16)+(warp/4)*stride;
 if(warp<warps){
   uint32_t values[64];
   #pragma unroll
   for(int j=0;j<64;j++)values[j]=__float_as_uint(float(seed+warp*128+lane+j));
   cute::SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b64x::copy(R64(values),addr);
   cutlass::arch::fence_view_async_tmem_store();
 }
 __syncthreads();
 if(warp<warps){
   uint32_t v[64];float m0=0,m1=0,sum=0;
   uint64_t start,end;
   asm volatile("mov.u64 %0,%%clock64;":"=l"(start)::"memory");
   #pragma unroll 1
   for(int it=0;it<iterations;it++){
     if constexpr(M==0){
       cute::SM100::TMEM::LOAD_STAT::SM100_TMEM_LOAD_STAT_32dp32b32x::copy(addr,R32(v),m0);
       uint32_t* w=v+32;
       cute::SM100::TMEM::LOAD_STAT::SM100_TMEM_LOAD_STAT_32dp32b32x::copy(addr+32,R32(w),m1);
     }else if constexpr(M==1){
       cute::SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b32x::copy(addr,R32(v));
       uint32_t* w=v+32;
       cute::SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b32x::copy(addr+32,R32(w));
     }else{
       cute::SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b64x::copy(addr,R64(v));
     }
     cutlass::arch::fence_view_async_tmem_load();
     if constexpr(M!=0){m0=__uint_as_float(v[31]);m1=__uint_as_float(v[63]);}
     // Integers encoded as floats; sum is exactly representable for all cases.
     // Every iteration feeds the observed checksum, so result work remains live.
     asm volatile("{.reg .f32 tmp; add.f32 tmp,%1,%2; add.f32 %0,tmp,%3;}":"=f"(sum):"f"(sum),"f"(m0),"f"(m1));
   }
   asm volatile("st.global.u32 [%0],%1;"::"l"(out+threadIdx.x*67+64),"r"(__float_as_uint(sum)):"memory");
   asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
   if(lane==0){times[warp*2]=start;times[warp*2+1]=end;}
   #pragma unroll
   for(int j=0;j<64;j++)out[threadIdx.x*67+j]=v[j];
   out[threadIdx.x*67+65]=__float_as_uint(m0);out[threadIdx.x*67+66]=__float_as_uint(m1);
 }
 __syncthreads();if(warp==0)alloc.free(tb,256);
}

template<int M>void run(uint32_t* out,uint64_t* times){
 for(int stride:{64,128})for(int warps:{1,2,4,8})for(int iterations:{64,256,1024}){
   std::vector<uint64_t> spans,globalspans;
   for(int rep=0;rep<20;rep++){
     uint32_t seed=17;
#ifdef STREAM_DRIVER
     void* args[]={&out,&times,&iterations,&warps,&stride,&seed};
     dck(cuLaunchKernel(kernels[M],1,1,1,512,1,1,179628,nullptr,args,nullptr));
#else
     tmem_stream<M><<<1,512,179628>>>(out,times,iterations,warps,stride,seed);
#endif
     ck(cudaDeviceSynchronize());
     std::vector<uint32_t> v(warps*32*67);ck(cudaMemcpy(v.data(),out,v.size()*4,cudaMemcpyDeviceToHost));
     std::vector<uint64_t> clocks(warps*2);ck(cudaMemcpy(clocks.data(),times,clocks.size()*8,cudaMemcpyDeviceToHost));
     for(int t=0;t<warps*32;t++){
       auto check=[&](int j,float expected){float got;uint32_t u=v[t*67+j];memcpy(&got,&u,4);if(got!=expected){fprintf(stderr,"BAD mode%d stride%d warps%d it%d thread%d j%d got%g expected%g\n",M,stride,warps,iterations,t,j,got,expected);exit(2);}};
       float a=float(seed+(t/32)*128+(t%32));
       for(int j=0;j<64;j++)check(j,a+j);
       check(64,(2*a+94)*iterations);check(65,a+31);check(66,a+63);
     }
     uint64_t lo=~uint64_t(0),hi=0,mx=0;
     for(int w=0;w<warps;w++){
       auto a=clocks[w*2],b=clocks[w*2+1];if(!a||b<=a){fprintf(stderr,"BAD CLOCK\n");exit(3);}
       lo=std::min(lo,a);hi=std::max(hi,b);mx=std::max(mx,b-a);
     }
     if(rep>=10){spans.push_back(mx);globalspans.push_back(hi-lo);}
   }
   std::sort(spans.begin(),spans.end());std::sort(globalspans.begin(),globalspans.end());
   printf("{\"mode\":%d,\"stride\":%d,\"warps\":%d,\"iterations\":%d,\"samples\":%zu,\"warp_min\":%llu,\"warp_median\":%llu,\"global_min\":%llu,\"global_median\":%llu,\"global_raw\":[",M,stride,warps,iterations,spans.size(),(unsigned long long)spans[0],(unsigned long long)spans[5],(unsigned long long)globalspans[0],(unsigned long long)globalspans[5]);
   for(size_t i=0;i<globalspans.size();i++)printf("%s%llu",i?",":"",(unsigned long long)globalspans[i]);printf("]}\n");fflush(stdout);
 }
}
int main(int argc,char** argv){
 uint32_t* out;uint64_t* times;ck(cudaMalloc(&out,256*67*4));ck(cudaMalloc(&times,8*2*8));
#ifdef STREAM_DRIVER
 if(argc!=2)return 6;CUmodule module;dck(cuModuleLoad(&module,argv[1]));
 for(int m=0;m<3;m++){
   char name[128];snprintf(name,sizeof(name),"_Z11tmem_streamILi%dEEvPjPmiiij",m);
   dck(cuModuleGetFunction(&kernels[m],module,name));
   dck(cuFuncSetAttribute(kernels[m],CU_FUNC_ATTRIBUTE_MAX_DYNAMIC_SHARED_SIZE_BYTES,179628));
 }
#endif
 run<0>(out,times);run<1>(out,times);run<2>(out,times);
 ck(cudaFree(out));ck(cudaFree(times));
}
