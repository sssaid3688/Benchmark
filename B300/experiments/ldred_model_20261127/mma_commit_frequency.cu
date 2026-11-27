// Independent command-queue probe: only commit frequency is changed.
// Barrier arrival count is set before timing, matching the intended commits.
// Both CTAs receive multicast; every MMA contributes to checked C.
// Independent 2-SM MXFP8 MMA service/completion calibration. No FA timing input.
// SS models QK, TS models PV. Runtime batch size separates service throughput
// from commit/wait overhead. Every MMA contributes to a checked accumulator.
#include <cuda_runtime.h>
#include <cooperative_groups.h>
#include <cute/tensor.hpp>
#include <cute/arch/tmem_allocator_sm100.hpp>
#include <cutlass/gemm/collective/collective_builder.hpp>
#include <cutlass/arch/barrier.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <vector>
#ifdef MMA_DEBUG
#include <thread>
#include <chrono>
#define MARK(v) do{if(threadIdx.x==0){cycles[rank+1]=(v);__threadfence_system();}}while(0)
#else
#define MARK(v) do{}while(0)
#endif
using namespace cute;
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA: %s\n",cudaGetErrorString(e));exit(1);}}

template<int N> using Coll = typename cutlass::gemm::collective::CollectiveBuilder<
 cutlass::arch::Sm100,cutlass::arch::OpClassBlockScaledTensorOp,
 cutlass::mx_float8_t<cutlass::float_e4m3_t>,Stride<int,_1,int>,16,
 cutlass::mx_float8_t<cutlass::float_e4m3_t>,Stride<int,_1,int>,16,
 float,Shape<_256,Int<N>,_128>,Shape<_2,_1,_1>,
 cutlass::gemm::collective::StageCount<1>,
 cutlass::gemm::KernelTmaWarpSpecialized2SmMxf8f6f4Sm100>::CollectiveOp;

template<int N, bool TS, int COMMITS> __global__ void mma_probe(float* output,unsigned long long* cycles,
 int iterations,int batch,unsigned char input_byte){
 using C=Coll<N>;using MMA=typename C::TiledMma;
 using LA=typename C::SmemLayoutA;using LB=typename C::SmemLayoutB;
 __shared__ __align__(128) cutlass::float_e4m3_t sa[cosize_v<LA>];
 __shared__ __align__(128) cutlass::float_e4m3_t sb[cosize_v<LB>];
 __shared__ __align__(16) uint64_t bar;
 __shared__ uint32_t tb;
 auto cluster=cooperative_groups::this_cluster();
 int rank=cluster.block_rank(),warp=threadIdx.x/32;
 MARK(1);
 for(int i=threadIdx.x;i<cosize_v<LA>;i+=blockDim.x)reinterpret_cast<unsigned char*>(sa)[i]=input_byte;
 for(int i=threadIdx.x;i<cosize_v<LB>;i+=blockDim.x)reinterpret_cast<unsigned char*>(sb)[i]=input_byte;
 if(threadIdx.x==0)cutlass::arch::ClusterBarrier::init(&bar,COMMITS?batch*COMMITS:1);
 TMEM::Allocator2Sm allocator;
 if(warp==0)allocator.allocate(512,&tb);
 __syncthreads();
 MARK(2);
 if(warp==0)allocator.release_allocation_lock();
 // Four warps own disjoint 32-row TMEM slices. Uniform scale bytes encode 1.
 uint32_t row=tb+(warp*32u<<16),packed=uint32_t(input_byte)*0x01010101u;
 for(int col=0;col<N;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0u,row+col);
 for(int col=320;col<352;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0x7f7f7f7fu,row+col);
 for(int col=384;col<416;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(packed,row+col);
 cutlass::arch::fence_view_async_tmem_store();
 cutlass::arch::fence_view_async_shared();
 MARK(3);
 cluster.sync();
 MARK(4);
 MMA mma;auto thr=mma.get_slice(0);
 auto ta=thr.make_fragment_A(make_tensor(make_smem_ptr(sa),LA{}))(_,_,_,0);
 auto tv=thr.make_fragment_B(make_tensor(make_smem_ptr(sb),LB{}))(_,_,_,0);
 auto accum=partition_fragment_C(mma,make_shape(_128{},Int<N>{}));accum.data()=tb;
 auto sfa=make_tensor<typename MMA::FrgTypeSFA>(shape(typename C::SmemLayoutAtomSFA{}));sfa.data()=tb+320;
 auto sfb=make_tensor<typename MMA::FrgTypeSFB>(shape(typename C::SmemLayoutAtomSFB{}));sfb.data()=tb+336;
 int phase=0;
 if(rank==0 && warp==0){
   MARK(5);
   uint64_t da[4],db[4];uint32_t ids[4],fa[4],fb[4];
   uint32_t dst=tb,src=tb+384;
   #pragma unroll
   for(int k=0;k<4;k++){
     auto atom=mma.with(UMMA::ScaleOut::One,sfa(_,_,k),sfb(_,_,k));
     auto ak=ta(_,_,k);auto bk=tv(_,_,k);
     da[k]=ak(_0{});db[k]=bk(_0{});fa[k]=atom.tsfa_addr_;fb[k]=atom.tsfb_addr_;
     ids[k]=uint32_t(UMMA::make_runtime_instr_desc_block_scaled<>(atom.idesc_,fa[k],fb[k])>>32);
   }
   MARK(51);
   if(elect_one_sync()){
   uint64_t start;asm volatile("mov.u64 %0,%%clock64;":"=l"(start)::"memory");
   // The common volatile clock fence and final completion are audited in SASS.
   #pragma unroll 1
   for(int it=0;it<iterations;it++){
     #pragma unroll 1
     for(int b=0;b<batch;b++){
       #pragma unroll
       for(int k=0;k<4;k++){
         MARK(52+k*2);
         if constexpr(!TS){
           asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::2.kind::mxf8f6f4.block_scale [%0],%1,%2,%3,[%4],[%5],p;}"
            ::"r"(dst),"l"(da[k]),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));
         }else{
           asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::2.kind::mxf8f6f4.block_scale [%0],[%1],%2,%3,[%4],[%5],p;}"
            ::"r"(dst),"r"(src+k*8),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));
         }
         MARK(53+k*2);
       }
       if constexpr(COMMITS>0){
         #pragma unroll
         for(int c=0;c<COMMITS;c++)cutlass::arch::umma_arrive_multicast_2x1SM_no_elect(&bar,3);
       }
     }
     if constexpr(COMMITS==0)cutlass::arch::umma_arrive_multicast_2x1SM_no_elect(&bar,3);
     MARK(6);
     cutlass::arch::ClusterBarrier::wait(&bar,phase);phase^=1;
     MARK(7);
   }
   uint64_t end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
   if(threadIdx.x==0)cycles[0]=end-start;
   }
 }
 cluster.sync();
 MARK(8);
 for(int col=0;col<N;col++){
   uint32_t value;SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b1x::copy(row+col,value);
   cutlass::arch::fence_view_async_tmem_load();
   output[(rank*128+threadIdx.x)*N+col]=__uint_as_float(value);
 }
 cluster.sync();if(warp==0)allocator.free(tb,512);
}

template<int N,bool TS,int COMMITS>void run(float* output,unsigned long long* cycles){
 cudaLaunchConfig_t conf{};conf.gridDim=dim3(2);conf.blockDim=dim3(128);
 cudaLaunchAttribute attr{};attr.id=cudaLaunchAttributeClusterDimension;attr.val.clusterDim={2,1,1};conf.attrs=&attr;conf.numAttrs=1;
 for(int batch:{1,4,16,64})for(int iterations:{8,32,128}){
   std::vector<unsigned long long> samples;
   for(int rep=0;rep<7;rep++){
     ck(cudaLaunchKernelEx(&conf,mma_probe<N,TS,COMMITS>,output,cycles,iterations,batch,(unsigned char)0x38));
#ifdef MMA_DEBUG
     std::this_thread::sleep_for(std::chrono::seconds(2));
     fprintf(stderr,"DEBUG ranks=%llu,%llu\n",cycles[1],cycles[2]);fflush(stderr);
#endif
     ck(cudaDeviceSynchronize());
     unsigned long long elapsed;ck(cudaMemcpy(&elapsed,cycles,8,cudaMemcpyDeviceToHost));
     std::vector<float> values(256*N);ck(cudaMemcpy(values.data(),output,values.size()*4,cudaMemcpyDeviceToHost));
     float expected=float(iterations*batch*128);
     for(int j=0;j<int(values.size());j++)if(values[j]!=expected){fprintf(stderr,"FAILED N=%d TS=%d batch=%d iterations=%d index=%d actual=%g expected=%g\n",N,TS,batch,iterations,j,values[j],expected);exit(2);}
     if(rep>=2)samples.push_back(elapsed);
   }
   std::sort(samples.begin(),samples.end());
   printf("{\"commits_per_tile\":%d,\"n\":%d,\"ts\":%d,\"batch\":%d,\"iterations\":%d,\"min_cycles\":%llu,\"median_cycles\":%llu}\n",COMMITS,N,TS,batch,iterations,samples[0],samples[2]);fflush(stdout);
 }
}
int main(){float* o;unsigned long long* c;ck(cudaMalloc(&o,256*256*4));
#ifdef MMA_DEBUG
 ck(cudaHostAlloc(&c,24,cudaHostAllocMapped));c[0]=c[1]=c[2]=0;
#else
 ck(cudaMalloc(&c,8));
#endif
 run<128,false,0>(o,c);run<128,false,1>(o,c);run<128,false,3>(o,c);
 run<128,true,0>(o,c);run<128,true,1>(o,c);run<128,true,3>(o,c);
 ck(cudaFree(o));ck(cudaFree(c));}
