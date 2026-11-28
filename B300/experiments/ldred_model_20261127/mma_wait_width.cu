// Independent Tensor Core commit-frequency experiment. Same binary, runtime
// predicate controls only whether four intermediate UTCBAR operations execute.
// No full-FA timing input. All MMA outputs and every notification state checked.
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

__device__ __forceinline__ void conditional_notify(uint64_t const* ptr,unsigned enabled,unsigned mask) {
 uint32_t addr=cute::cast_smem_ptr_to_uint(ptr);
 asm volatile("{ .reg .pred p; .reg .b16 lo,hi; mov.b32 {lo,hi},%2; setp.ne.u32 p,%1,0; @p tcgen05.commit.cta_group::2.mbarrier::arrive::one.shared::cluster.multicast::cluster.b64 [%0],lo;}"
    ::"r"(addr),"r"(enabled),"r"(mask):"memory");
}

__global__ void mma_wait_width(float* output,unsigned long long* cycles,unsigned* notifications,unsigned* participation,
 int tiles,unsigned flags,unsigned multicast,unsigned wait_mask,unsigned char input_byte){
 using MMA=typename MixedCollective::TiledMma;using LA=typename MixedCollective::SmemLayoutA;using LB=typename MixedCollective::SmemLayoutB;
 __shared__ __align__(128) cutlass::float_e4m3_t sa[cosize_v<LA>];
 __shared__ __align__(128) cutlass::float_e4m3_t sb[cosize_v<LB>];
 __shared__ __align__(16) uint64_t bar[5];
 __shared__ uint32_t tb;
 extern __shared__ unsigned char occupancy_padding[];
 auto cluster=cooperative_groups::this_cluster();
 int rank=cluster.block_rank(),warp=threadIdx.x/32;
 for(int i=threadIdx.x;i<cosize_v<LA>;i+=blockDim.x)reinterpret_cast<unsigned char*>(sa)[i]=input_byte;
 for(int i=threadIdx.x;i<cosize_v<LB>;i+=blockDim.x)reinterpret_cast<unsigned char*>(sb)[i]=input_byte;
 if(threadIdx.x==0){
   for(int i=0;i<4;i++)cutlass::arch::ClusterBarrier::init(&bar[i],tiles);
   cutlass::arch::ClusterBarrier::init(&bar[4],1);
 }
 cutlass::arch::fence_barrier_init();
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
   unsigned starter_mask=__activemask();
   uint64_t start;asm volatile("mov.u64 %0,%%clock64;":"=l"(start)::"memory");
   if(elect_one_sync()){
     unsigned emit_qk=flags&1,emit_pv=flags&2,emit_kv=flags&4;
     #pragma unroll 1
     for(int tile=0;tile<tiles;tile++) {
       #pragma unroll
       for(int k=0;k<4;k++) {
         asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::2.kind::mxf8f6f4.block_scale [%0],%1,%2,%3,[%4],[%5],p;}"
           ::"r"(tb),"l"(da[k]),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));
       }
       conditional_notify(&bar[0],emit_qk,multicast);
       #pragma unroll
       for(int k=0;k<4;k++) {
         asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::2.kind::mxf8f6f4.block_scale [%0],[%1],%2,%3,[%4],[%5],p;}"
           ::"r"(tb+128),"r"(tb+384+k*8),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));
       }
       conditional_notify(&bar[1],emit_pv,multicast);
       conditional_notify(&bar[2],emit_kv,multicast);
       conditional_notify(&bar[3],emit_kv,multicast);
     }
     cutlass::arch::umma_arrive_multicast_2x1SM_no_elect(&bar[4],3);
   }
   if(wait_mask & (1u<<(threadIdx.x%32))) {
     unsigned actual_wait_mask=__activemask();
     cutlass::arch::ClusterBarrier::wait(&bar[4],0);
     uint64_t end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
     if(threadIdx.x%32==0){cycles[0]=end-start;participation[0]=starter_mask;participation[1]=actual_wait_mask;}
   }
 }
 if(warp==12) {
   cutlass::arch::ClusterBarrier::wait(&bar[4],0);
   for(int i=0;i<4;i++) {
     unsigned enabled=(flags & (i==0?1u:i==1?2u:4u)) && (multicast&(1u<<rank));
     if(enabled)cutlass::arch::ClusterBarrier::wait(&bar[i],0);
     bool complete=cutlass::arch::ClusterBarrier::test_wait(&bar[i],0,1);
     bool next_complete=cutlass::arch::ClusterBarrier::test_wait(&bar[i],1,1);
     if(threadIdx.x%32==0)notifications[rank*4+i]=(complete?1u:0u)|(next_complete?2u:0u);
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
 float* output;unsigned long long* cycles;unsigned *notifications,*participation;
 ck(cudaMalloc(&output,256*256*4));ck(cudaMalloc(&cycles,8));ck(cudaMalloc(&notifications,8*4));ck(cudaMalloc(&participation,2*4));
 cudaFuncAttributes fn{};ck(cudaFuncGetAttributes(&fn,mma_wait_width));
 int padding=179632-int(fn.sharedSizeBytes);if(padding<0)return 3;
 ck(cudaFuncSetAttribute(mma_wait_width,cudaFuncAttributeMaxDynamicSharedMemorySize,padding));
 cudaLaunchConfig_t conf{};conf.gridDim=dim3(2);conf.blockDim=dim3(512);conf.dynamicSmemBytes=padding;
 cudaLaunchAttribute attr{};attr.id=cudaLaunchAttributeClusterDimension;attr.val.clusterDim={2,1,1};conf.attrs=&attr;conf.numAttrs=1;
 fprintf(stderr,"STATIC_SHARED=%zu DYNAMIC_SHARED=%d REGISTERS=%d\n",fn.sharedSizeBytes,padding,fn.numRegs);
 for(int sweep=0;sweep<2;sweep++) {
   std::vector<unsigned> modes={0,7},widths={1u,0xffffffffu};
   if(sweep){std::reverse(modes.begin(),modes.end());std::reverse(widths.begin(),widths.end());}
   for(unsigned flags:modes)for(unsigned wait_mask:widths)for(unsigned mask:{3})for(int tiles:{1,2,4,8,16,32,64,128,256,512}) {
     std::vector<unsigned long long> samples;
     for(int rep=0;rep<20;rep++) {
       ck(cudaMemset(cycles,0,8));ck(cudaMemset(notifications,0xff,8*4));
       ck(cudaLaunchKernelEx(&conf,mma_wait_width,output,cycles,notifications,participation,tiles,flags,mask,wait_mask,(unsigned char)0x38));
       ck(cudaDeviceSynchronize());
       unsigned long long elapsed;ck(cudaMemcpy(&elapsed,cycles,8,cudaMemcpyDeviceToHost));
       unsigned actual_masks[2];ck(cudaMemcpy(actual_masks,participation,8,cudaMemcpyDeviceToHost));
       if(actual_masks[0]!=0xffffffffu||actual_masks[1]!=wait_mask){fprintf(stderr,"BAD ACTIVE MASK start=%08x wait=%08x expected=%08x\n",actual_masks[0],actual_masks[1],wait_mask);return 6;}
       unsigned notices[8];ck(cudaMemcpy(notices,notifications,sizeof(notices),cudaMemcpyDeviceToHost));
       for(int r=0;r<2;r++)for(int i=0;i<4;i++) {
         bool enabled=(flags & (i==0?1u:i==1?2u:4u)) && (mask&(1u<<r));
         // A barrier's initial parity is zero: phase0 incomplete / phase1 old
         // already complete. After exactly tiles arrivals it has advanced once.
         unsigned expected=enabled?1u:2u;
         if(notices[r*4+i]!=expected){fprintf(stderr,"BAD NOTIFY flags=%u mask=%u tiles=%d rank=%d index=%d got=%u expected=%u\n",flags,mask,tiles,r,i,notices[r*4+i],expected);return 4;}
       }
       std::vector<float> values(256*256);ck(cudaMemcpy(values.data(),output,values.size()*4,cudaMemcpyDeviceToHost));
       float expected=float(tiles*128);
       for(int j=0;j<int(values.size());j++)if(values[j]!=expected){fprintf(stderr,"BAD MMA flags=%u mask=%u tiles=%d index=%d got=%g expected=%g\n",flags,mask,tiles,j,values[j],expected);return 2;}
       if(!elapsed||elapsed>1000000000ull){fprintf(stderr,"BAD CLOCK\n");return 5;}
       if(rep>=10)samples.push_back(elapsed);
     }
     auto sorted=samples;std::sort(sorted.begin(),sorted.end());
     printf("{\"sweep\":%d,\"flags\":%u,\"multicast\":%u,\"wait_mask\":%u,\"tiles\":%d,\"min_cycles\":%llu,\"median_cycles\":%.1f,\"samples\":[",sweep,flags,mask,wait_mask,tiles,sorted[0],(sorted[4]+sorted[5])/2.0);
     for(int i=0;i<int(samples.size());i++)printf("%s%llu",i?",":"",samples[i]);printf("]}\n");fflush(stdout);
   }
 }
 ck(cudaFree(output));ck(cudaFree(cycles));ck(cudaFree(notifications));ck(cudaFree(participation));
}
