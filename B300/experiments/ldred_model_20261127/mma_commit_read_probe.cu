// Commit read-scoreboard boundary. Full TC completion and consumer returns still checked.
// Complete TC -> consumer CTA(s) -> leader return feedback, SAME-SM timestamps.
// Runtime mode 0/1/2 = local/peer/both quorum. No FA timing or softmax input.
// Independent MMA command -> consumer-ready latency, same-SM timestamps only.
// No FA code, times or softmax dataflow are used. Every accumulator is checked.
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

template<int N, bool TS, int COMMANDS> __global__ void mma_commit_read_probe(float* output,unsigned long long* cycles,unsigned* arrival_counts,
 int iterations,int consumers,int mode,unsigned char input_byte){
 using C=Coll<N>;using MMA=typename C::TiledMma;
 using LA=typename C::SmemLayoutA;using LB=typename C::SmemLayoutB;
 __shared__ __align__(128) cutlass::float_e4m3_t sa[cosize_v<LA>];
 __shared__ __align__(128) cutlass::float_e4m3_t sb[cosize_v<LB>];
 __shared__ __align__(16) uint64_t bar;
 __shared__ __align__(16) uint64_t returned;
 __shared__ uint32_t tb;
 auto cluster=cooperative_groups::this_cluster();
 int rank=cluster.block_rank(),warp=threadIdx.x/32;
 MARK(1);
 for(int i=threadIdx.x;i<cosize_v<LA>;i+=blockDim.x)reinterpret_cast<unsigned char*>(sa)[i]=input_byte;
 for(int i=threadIdx.x;i<cosize_v<LB>;i+=blockDim.x)reinterpret_cast<unsigned char*>(sb)[i]=input_byte;
 if(threadIdx.x==0){
 cutlass::arch::ClusterBarrier::init(&bar,1);
 cutlass::arch::ClusterBarrier::init(&returned,consumers*32*(mode==2?2:1));
 }
 TMEM::Allocator2Sm allocator;
 if(warp==0)allocator.allocate(512,&tb);
 __syncthreads();
 MARK(2);
 if(warp==0)allocator.release_allocation_lock();
 // Four warps own disjoint 32-row TMEM slices. Uniform scale bytes encode 1.
 uint32_t row=tb+(warp*32u<<16),packed=uint32_t(input_byte)*0x01010101u;
 if(warp<4)for(int col=0;col<N;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0u,row+col);
 if(warp<4)for(int col=320;col<352;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0x7f7f7f7fu,row+col);
 if(warp<4)for(int col=384;col<416;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(packed,row+col);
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

 unsigned arrivals=0;
 uint64_t da[4],db[4];uint32_t ids[4],fa[4],fb[4];
 uint32_t dst=tb,src=tb+384;
 #pragma unroll
 for(int k=0;k<4;k++){
   auto atom=mma.with(UMMA::ScaleOut::One,sfa(_,_,k),sfb(_,_,k));
   auto ak=ta(_,_,k);auto bk=tv(_,_,k);
   da[k]=ak(_0{});db[k]=bk(_0{});fa[k]=atom.tsfa_addr_;fb[k]=atom.tsfb_addr_;
   ids[k]=uint32_t(UMMA::make_runtime_instr_desc_block_scaled<>(atom.idesc_,fa[k],fb[k])>>32);
 }
 #pragma unroll 1
 for(int it=0;it<iterations;it++){
   cluster.sync();
   if(rank==0 && warp==12){
     uint64_t delay_start=clock64();while(clock64()-delay_start<512){}
     uint64_t start=0,submitted=0;
     bool issuer=elect_one_sync();
     if(issuer){
       #pragma unroll
       for(int j=0;j<COMMANDS;j++){
         int k=j%4;
         if constexpr(!TS){
           asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::2.kind::mxf8f6f4.block_scale [%0],%1,%2,%3,[%4],[%5],p;}"
            ::"r"(dst),"l"(da[k]),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));
         }else{
           asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::2.kind::mxf8f6f4.block_scale [%0],[%1],%2,%3,[%4],[%5],p;}"
            ::"r"(dst),"r"(src+k*8),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));
         }
       }
       asm volatile("mov.u64 %0,%%clock64;":"=l"(start)::"memory");
       cutlass::arch::umma_arrive_multicast_2x1SM_no_elect(&bar,3);
       asm volatile("mov.u64 %0,%%clock64;":"=l"(submitted)::"memory");
     }
     cutlass::arch::ClusterBarrier::wait(&returned,it&1);
     uint64_t end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
     if(issuer){cycles[it*3]=start;cycles[it*3+1]=submitted;cycles[it*3+2]=end;}
   }else if(warp<consumers){
     cutlass::arch::ClusterBarrier::wait(&bar,it&1);
     if(mode==2 || mode==rank){
       cutlass::arch::umma_arrive_2x1SM_sm0(&returned);
       arrivals++;
     }
   }
   cluster.sync();
 }
 arrival_counts[rank*512+threadIdx.x]=arrivals;
 if(threadIdx.x<128)for(int col=0;col<N;col++){
   uint32_t value;SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b1x::copy(row+col,value);
   cutlass::arch::fence_view_async_tmem_load();
   output[(rank*128+threadIdx.x)*N+col]=__uint_as_float(value);
 }
 cluster.sync();if(warp==0)allocator.free(tb,512);
}

template<bool TS,int COMMANDS>void run(float* output,unsigned long long* cycles,unsigned* counts){
 constexpr int N=128,iterations=128;
 cudaLaunchConfig_t conf{};conf.gridDim=dim3(2);conf.blockDim=dim3(512);
 cudaLaunchAttribute attr{};attr.id=cudaLaunchAttributeClusterDimension;attr.val.clusterDim={2,1,1};conf.attrs=&attr;conf.numAttrs=1;
 cudaFuncAttributes resource{};ck(cudaFuncGetAttributes(&resource,mma_commit_read_probe<N,TS,COMMANDS>));
 conf.dynamicSmemBytes=179632-resource.sharedSizeBytes;
 ck(cudaFuncSetAttribute(mma_commit_read_probe<N,TS,COMMANDS>,cudaFuncAttributeMaxDynamicSharedMemorySize,conf.dynamicSmemBytes));
 for(int consumers:{1})for(int mode:{2}){
   std::vector<unsigned long long> spans;
   for(int rep=0;rep<20;rep++){
     ck(cudaMemset(cycles,0,iterations*3*8));
     ck(cudaLaunchKernelEx(&conf,mma_commit_read_probe<N,TS,COMMANDS>,output,cycles,counts,iterations,consumers,mode,(unsigned char)0x38));
     ck(cudaDeviceSynchronize());
     std::vector<unsigned long long> times(iterations*3);ck(cudaMemcpy(times.data(),cycles,times.size()*8,cudaMemcpyDeviceToHost));
     std::vector<float> values(256*N);ck(cudaMemcpy(values.data(),output,values.size()*4,cudaMemcpyDeviceToHost));
     float expected=float(iterations*COMMANDS*32);
     for(int j=0;j<int(values.size());j++)if(values[j]!=expected){fprintf(stderr,"BAD ACCUM TS=%d n=%d index=%d actual=%g expected=%g\n",TS,COMMANDS,j,values[j],expected);exit(2);}
     std::vector<unsigned> got(1024);ck(cudaMemcpy(got.data(),counts,got.size()*4,cudaMemcpyDeviceToHost));
     for(int rank=0;rank<2;rank++)for(int t=0;t<512;t++){
       unsigned expected_count=(t/32<consumers && (mode==2 || mode==rank))?iterations:0;
       if(got[rank*512+t]!=expected_count){fprintf(stderr,"BAD ARRIVAL rank=%d t=%d got=%u expected=%u\n",rank,t,got[rank*512+t],expected_count);exit(3);}
     }
     for(int it=0;it<iterations;it++){
       auto begin=times[it*3],submitted=times[it*3+1],end=times[it*3+2];
       if(!begin || submitted<=begin || end<submitted || end-begin>1000000){fprintf(stderr,"BAD SAME-SM STAMPS\n");exit(4);}
       if(rep>=10 && it>=10)spans.push_back(submitted-begin);
     }
   }
   std::sort(spans.begin(),spans.end());
   printf("{\"ts\":%d,\"commands\":%d,\"consumers\":%d,\"mode\":%d,\"samples\":%zu,\"min\":%llu,\"median\":%llu,\"p90\":%llu,\"max\":%llu,\"registers\":%d,\"static_smem\":%zu,\"dynamic_smem\":%zu}\n",int(TS),COMMANDS,consumers,mode,spans.size(),spans[0],spans[spans.size()/2],spans[spans.size()*9/10],spans.back(),resource.numRegs,resource.sharedSizeBytes,conf.dynamicSmemBytes);fflush(stdout);
 }
}
int main(){float* o;unsigned long long* c;unsigned* a;
 ck(cudaMalloc(&o,256*128*4));ck(cudaMalloc(&c,128*3*8));ck(cudaMalloc(&a,1024*4));
 run<false,1>(o,c,a);run<false,2>(o,c,a);run<false,4>(o,c,a);run<false,8>(o,c,a);
 run<true,1>(o,c,a);run<true,2>(o,c,a);run<true,4>(o,c,a);run<true,8>(o,c,a);
 ck(cudaFree(o));ck(cudaFree(c));ck(cudaFree(a));
}
