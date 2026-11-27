// Independent SS/TS mixing probe. All addresses are disjoint except same-kind
// accumulator dependencies. Runtime group size changes ordering, not work.
// No FA timing is an input. All outputs of BOTH accumulators are checked.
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
using namespace cute;
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA: %s\n",cudaGetErrorString(e));exit(1);}}
using MixedCollective=typename cutlass::gemm::collective::CollectiveBuilder<
 cutlass::arch::Sm100,cutlass::arch::OpClassBlockScaledTensorOp,
 cutlass::mx_float8_t<cutlass::float_e4m3_t>,Stride<int,_1,int>,16,
 cutlass::mx_float8_t<cutlass::float_e4m3_t>,Stride<int,_1,int>,16,
 float,Shape<_256,_128,_128>,Shape<_2,_1,_1>,
 cutlass::gemm::collective::StageCount<1>,
 cutlass::gemm::KernelTmaWarpSpecialized2SmMxf8f6f4Sm100>::CollectiveOp;

__global__ void mma_mixed(float* output,unsigned long long* cycles,
 int rounds,int tiles,int grouping,unsigned char input_byte){
 using MMA=typename MixedCollective::TiledMma;using LA=typename MixedCollective::SmemLayoutA;using LB=typename MixedCollective::SmemLayoutB;
 __shared__ __align__(128) cutlass::float_e4m3_t sa[cosize_v<LA>];
 __shared__ __align__(128) cutlass::float_e4m3_t sb[cosize_v<LB>];
 __shared__ __align__(16) uint64_t bar;
 __shared__ uint32_t tb;
 extern __shared__ unsigned char occupancy_padding[];
 auto cluster=cooperative_groups::this_cluster();
 int rank=cluster.block_rank(),warp=threadIdx.x/32;
 for(int i=threadIdx.x;i<cosize_v<LA>;i+=blockDim.x)reinterpret_cast<unsigned char*>(sa)[i]=input_byte;
 for(int i=threadIdx.x;i<cosize_v<LB>;i+=blockDim.x)reinterpret_cast<unsigned char*>(sb)[i]=input_byte;
 if(threadIdx.x==0)cutlass::arch::ClusterBarrier::init(&bar,1);
 TMEM::Allocator2Sm allocator;
 if(warp==0)allocator.allocate(512,&tb);
 __syncthreads();
 if(warp==0)allocator.release_allocation_lock();
 if(warp<4){
   uint32_t row=tb+(warp*32u<<16),packed=uint32_t(input_byte)*0x01010101u;
   for(int col=0;col<256;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0u,row+col);
   for(int col=320;col<352;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0x7f7f7f7fu,row+col);
   for(int col=384;col<416;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(packed,row+col);
   cutlass::arch::fence_view_async_tmem_store();
 }
 cutlass::arch::fence_view_async_shared();cluster.sync();
 MMA mma;auto thr=mma.get_slice(0);
 auto ta=thr.make_fragment_A(make_tensor(make_smem_ptr(sa),LA{}))(_,_,_,0);
 auto tv=thr.make_fragment_B(make_tensor(make_smem_ptr(sb),LB{}))(_,_,_,0);
 auto sfa=make_tensor<typename MMA::FrgTypeSFA>(shape(typename MixedCollective::SmemLayoutAtomSFA{}));sfa.data()=tb+320;
 auto sfb=make_tensor<typename MMA::FrgTypeSFB>(shape(typename MixedCollective::SmemLayoutAtomSFB{}));sfb.data()=tb+336;
 if(rank==0 && warp==12){
   uint64_t da[4],db[4];uint32_t ids[4],fa[4],fb[4];
   #pragma unroll
   for(int k=0;k<4;k++){
     auto atom=mma.with(UMMA::ScaleOut::One,sfa(_,_,k),sfb(_,_,k));
     auto ak=ta(_,_,k);auto bk=tv(_,_,k);
     da[k]=ak(_0{});db[k]=bk(_0{});fa[k]=atom.tsfa_addr_;fb[k]=atom.tsfb_addr_;
     ids[k]=uint32_t(UMMA::make_runtime_instr_desc_block_scaled<>(atom.idesc_,fa[k],fb[k])>>32);
   }
   if(elect_one_sync()){
     int phase=0;
     uint64_t start;asm volatile("mov.u64 %0,%%clock64;":"=l"(start)::"memory");
     #pragma unroll 1
     for(int it=0;it<rounds;it++){
       #pragma unroll 1
       for(int base=0;base<tiles;base+=grouping){
         #pragma unroll 1
         for(int b=0;b<grouping;b++){
           #pragma unroll
           for(int k=0;k<4;k++){
             asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::2.kind::mxf8f6f4.block_scale [%0],%1,%2,%3,[%4],[%5],p;}"
              ::"r"(tb),"l"(da[k]),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));
           }
         }
         #pragma unroll 1
         for(int b=0;b<grouping;b++){
           #pragma unroll
           for(int k=0;k<4;k++){
             asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::2.kind::mxf8f6f4.block_scale [%0],[%1],%2,%3,[%4],[%5],p;}"
              ::"r"(tb+128),"r"(tb+384+k*8),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));
           }
         }
       }
       cutlass::arch::umma_arrive_multicast_2x1SM_no_elect(&bar,1);
       cutlass::arch::ClusterBarrier::wait(&bar,phase);phase^=1;
     }
     uint64_t end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
     if(threadIdx.x%32==0)cycles[0]=end-start;
   }
 }
 cluster.sync();
 if(warp<4){
   uint32_t row=tb+(warp*32u<<16);
   for(int col=0;col<256;col++){
     uint32_t value;SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b1x::copy(row+col,value);
     cutlass::arch::fence_view_async_tmem_load();
     output[(rank*128+threadIdx.x)*256+col]=__uint_as_float(value);
   }
 }
 cluster.sync();if(warp==0)allocator.free(tb,512);
}

int main(){
 float* output;unsigned long long* cycles;ck(cudaMalloc(&output,256*256*4));ck(cudaMalloc(&cycles,8));
 cudaFuncAttributes fn{};ck(cudaFuncGetAttributes(&fn,mma_mixed));
 const int padding=179632-int(fn.sharedSizeBytes);
 if(padding<0){fprintf(stderr,"invalid shared budget\n");return 3;}
 ck(cudaFuncSetAttribute(mma_mixed,cudaFuncAttributeMaxDynamicSharedMemorySize,padding));
 cudaLaunchConfig_t conf{};conf.gridDim=dim3(2);conf.blockDim=dim3(512);conf.dynamicSmemBytes=padding;
 cudaLaunchAttribute attr{};attr.id=cudaLaunchAttributeClusterDimension;attr.val.clusterDim={2,1,1};conf.attrs=&attr;conf.numAttrs=1;
 fprintf(stderr,"STATIC_SHARED=%zu DYNAMIC_SHARED=%d REGISTERS=%d\n",fn.sharedSizeBytes,padding,fn.numRegs);
 constexpr int rounds=8;
 for(int sweep=0;sweep<2;sweep++){
   std::vector<int> groups={1,4,16,64};if(sweep)std::reverse(groups.begin(),groups.end());
   for(int grouping:groups)for(int tiles:{64,128,256,512}){
     std::vector<unsigned long long> samples;
     for(int rep=0;rep<20;rep++){
       ck(cudaLaunchKernelEx(&conf,mma_mixed,output,cycles,rounds,tiles,grouping,(unsigned char)0x38));
       ck(cudaDeviceSynchronize());
       unsigned long long elapsed;ck(cudaMemcpy(&elapsed,cycles,8,cudaMemcpyDeviceToHost));
       std::vector<float> values(256*256);ck(cudaMemcpy(values.data(),output,values.size()*4,cudaMemcpyDeviceToHost));
       float expected=float(rounds*tiles*128);
       for(int j=0;j<int(values.size());j++)if(values[j]!=expected){fprintf(stderr,"FAILED group=%d tiles=%d index=%d actual=%g expected=%g\n",grouping,tiles,j,values[j],expected);return 2;}
       if(rep>=10)samples.push_back(elapsed);
     }
     auto sorted=samples;std::sort(sorted.begin(),sorted.end());
     printf("{\"sweep\":%d,\"grouping\":%d,\"tiles\":%d,\"rounds\":%d,\"min_cycles\":%llu,\"median_cycles\":%.1f,\"samples\":[",sweep,grouping,tiles,rounds,sorted[0],(sorted[4]+sorted[5])/2.0);
     for(int i=0;i<int(samples.size());i++)printf("%s%llu",i?",":"",samples[i]);
     printf("]}\n");fflush(stdout);
   }
 }
 ck(cudaFree(output));ck(cudaFree(cycles));
}
