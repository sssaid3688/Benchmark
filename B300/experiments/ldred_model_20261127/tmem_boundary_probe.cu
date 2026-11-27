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
#ifdef BOUNDARY_DRIVER
static CUfunction kernels[6];
static void dck(CUresult e){if(e!=CUDA_SUCCESS){const char* s=nullptr;cuGetErrorString(e,&s);fprintf(stderr,"%s\n",s);exit(1);}}
#endif
#define R32(v) v[0],v[1],v[2],v[3],v[4],v[5],v[6],v[7],v[8],v[9],v[10],v[11],v[12],v[13],v[14],v[15],v[16],v[17],v[18],v[19],v[20],v[21],v[22],v[23],v[24],v[25],v[26],v[27],v[28],v[29],v[30],v[31]
#define R64(v) R32(v),v[32],v[33],v[34],v[35],v[36],v[37],v[38],v[39],v[40],v[41],v[42],v[43],v[44],v[45],v[46],v[47],v[48],v[49],v[50],v[51],v[52],v[53],v[54],v[55],v[56],v[57],v[58],v[59],v[60],v[61],v[62],v[63]
template<int M> __global__ void tmem_boundary(uint32_t* out,uint64_t* times,int warps,int rounds,uint32_t seed){
 __shared__ uint32_t tb;
 extern __shared__ unsigned char padding[];
 int warp=threadIdx.x/32,lane=threadIdx.x%32;
 cute::TMEM::Allocator1Sm alloc;
 if(warp==0)alloc.allocate(256,&tb);
 __syncthreads();if(warp==0)alloc.release_allocation_lock();
 uint32_t base=tb+((warp%4)*32u<<16)+(warp/4)*128;
 if(warp<warps){
   uint32_t values[64];
   #pragma unroll
   for(int j=0;j<64;j++)values[j]=__float_as_uint(float(seed+warp*128+lane+j));
   cute::SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b64x::copy(R64(values),base);
   cutlass::arch::fence_view_async_tmem_store();
 }
 __syncthreads();
 #pragma unroll 1
 for(int r=0;r<rounds;r++){
   __syncthreads();
   if(warp<warps){
     uint32_t v[64];float m0=0,m1=0;
     uint64_t start,stop;
     asm volatile("mov.u64 %0,%%clock64;":"=l"(start)::"memory");
     if constexpr(M==0)cute::SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b2x::copy(base,v[0],v[1]);
     else if constexpr(M==1 || M==4){
       cute::SM100::TMEM::LOAD_STAT::SM100_TMEM_LOAD_STAT_32dp32b32x::copy(base,R32(v),m0);
       if constexpr(M==4){uint32_t* w=v+32;cute::SM100::TMEM::LOAD_STAT::SM100_TMEM_LOAD_STAT_32dp32b32x::copy(base+32,R32(w),m1);}
     }else if constexpr(M==2 || M==5){
       cute::SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b32x::copy(base,R32(v));
       if constexpr(M==5){uint32_t* w=v+32;cute::SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b32x::copy(base+32,R32(w));}
     }else cute::SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b64x::copy(base,R64(v));
     cutlass::arch::fence_view_async_tmem_load();
     asm volatile("mov.u64 %0,%%clock64;":"=l"(stop)::"memory");
     if(lane==0){times[(r*8+warp)*2]=start;times[(r*8+warp)*2+1]=stop;}
     constexpr int n=M==0?2:((M==1||M==2)?32:64);
     #pragma unroll
     for(int j=0;j<n;j++)out[(r*256+threadIdx.x)*66+j]=v[j];
     if constexpr(M==1||M==4)out[(r*256+threadIdx.x)*66+64]=__float_as_uint(m0);
     if constexpr(M==4)out[(r*256+threadIdx.x)*66+65]=__float_as_uint(m1);
   }
 }
 __syncthreads();if(warp==0)alloc.free(tb,256);
}
template<int M>void run(uint32_t* out,uint64_t* times){
 constexpr int rounds=128;
 for(int warps:{1,4,8}){
   std::vector<uint64_t> spans,launchmax;
   for(int rep=0;rep<6;rep++){
     uint32_t seed=17;int rarg=rounds,warg=warps;
#ifdef BOUNDARY_DRIVER
     void* args[]={&out,&times,&warg,&rarg,&seed};
     dck(cuLaunchKernel(kernels[M],1,1,1,512,1,1,179628,nullptr,args,nullptr));
#else
     tmem_boundary<M><<<1,512,179628>>>(out,times,warps,rounds,seed);
#endif
     ck(cudaGetLastError());ck(cudaDeviceSynchronize());
     std::vector<uint32_t> values(rounds*256*66);ck(cudaMemcpy(values.data(),out,values.size()*4,cudaMemcpyDeviceToHost));
     std::vector<uint64_t> clocks(rounds*8*2);ck(cudaMemcpy(clocks.data(),times,clocks.size()*8,cudaMemcpyDeviceToHost));
     constexpr int n=M==0?2:((M==1||M==2)?32:64);
     for(int r=0;r<rounds;r++)for(int th=0;th<warps*32;th++){
       for(int j=0;j<n;j++){
         float actual;uint32_t u=values[(r*256+th)*66+j];memcpy(&actual,&u,4);
         float expected=float(seed+(th/32)*128+(th%32)+j);
         if(actual!=expected){fprintf(stderr,"DATA_FAIL mode=%d warp=%d r=%d th=%d j=%d actual=%g expected=%g\n",M,warps,r,th,j,actual,expected);exit(2);}
       }
       if constexpr(M==1||M==4){
         float mx;uint32_t u=values[(r*256+th)*66+64];memcpy(&mx,&u,4);
         if(mx!=float(seed+(th/32)*128+(th%32)+31)){fprintf(stderr,"MAX0_FAIL\n");exit(3);}
       }
       if constexpr(M==4){
         float mx;uint32_t u=values[(r*256+th)*66+65];memcpy(&mx,&u,4);
         if(mx!=float(seed+(th/32)*128+(th%32)+63)){fprintf(stderr,"MAX1_FAIL\n");exit(4);}
       }
     }
     if(rep>=2)for(int r=10;r<rounds;r++){
       uint64_t lo=~uint64_t(0),hi=0;
       for(int w=0;w<warps;w++){
         uint64_t a=clocks[(r*8+w)*2],b=clocks[(r*8+w)*2+1];
         if(b<a){fprintf(stderr,"CLOCK_FAIL\n");exit(5);}
         spans.push_back(b-a);lo=std::min(lo,a);hi=std::max(hi,b);
       }
       launchmax.push_back(hi-lo);
     }
   }
   auto summary=[](std::vector<uint64_t> v){std::sort(v.begin(),v.end());printf("{\"min\":%llu,\"median\":%llu,\"p90\":%llu,\"max\":%llu}",(unsigned long long)v.front(),(unsigned long long)v[v.size()/2],(unsigned long long)v[v.size()*9/10],(unsigned long long)v.back());};
   printf("{\"mode\":%d,\"warps\":%d,\"samples\":%zu,\"individual_span\":",M,warps,spans.size());summary(spans);printf(",\"all_warps_span\":");summary(launchmax);
   printf(",\"individual_raw\":[");for(size_t i=0;i<spans.size();i++)printf("%s%llu",i?",":"",(unsigned long long)spans[i]);
   printf("],\"all_warps_raw\":[");for(size_t i=0;i<launchmax.size();i++)printf("%s%llu",i?",":"",(unsigned long long)launchmax[i]);printf("]}\n");fflush(stdout);
 }
}
int main(int argc,char** argv){
 uint32_t* out;uint64_t* times;ck(cudaMalloc(&out,128*256*66*4));ck(cudaMalloc(&times,128*8*2*8));
#ifdef BOUNDARY_DRIVER
 if(argc!=2)return 6;CUmodule module;dck(cuModuleLoad(&module,argv[1]));
 for(int m=0;m<6;m++){
   char name[128];snprintf(name,sizeof(name),"_Z13tmem_boundaryILi%dEEvPjPmiij",m);
   dck(cuModuleGetFunction(&kernels[m],module,name));
   dck(cuFuncSetAttribute(kernels[m],CU_FUNC_ATTRIBUTE_MAX_DYNAMIC_SHARED_SIZE_BYTES,179628));
 }
#endif
 run<0>(out,times);run<1>(out,times);run<2>(out,times);run<3>(out,times);run<4>(out,times);run<5>(out,times);
 ck(cudaFree(out));ck(cudaFree(times));
}
