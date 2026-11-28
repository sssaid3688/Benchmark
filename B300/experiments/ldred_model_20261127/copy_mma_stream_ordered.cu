// Independent CP/MMA stream windows. No scale slot is overwritten while in use.
// Runtime mode: 0 no copy; 1 copy unused scales; 2 copy consumed scales.
// Every window first clears copy targets and later checks every copied word.
#include <cuda_runtime.h>
#include <cooperative_groups.h>
#include <cute/tensor.hpp>
#include <cute/arch/tmem_allocator_sm100.hpp>
#include <cutlass/gemm/collective/collective_builder.hpp>
#include <cutlass/arch/barrier.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
using namespace cute;
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA: %s\n",cudaGetErrorString(e));exit(1);}}
using Collective=typename cutlass::gemm::collective::CollectiveBuilder<
 cutlass::arch::Sm100,cutlass::arch::OpClassBlockScaledTensorOp,
 cutlass::mx_float8_t<cutlass::float_e4m3_t>,Stride<int,_1,int>,16,
 cutlass::mx_float8_t<cutlass::float_e4m3_t>,Stride<int,_1,int>,16,
 float,Shape<_256,_128,_128>,Shape<_2,_1,_1>,
 cutlass::gemm::collective::StageCount<1>,
 cutlass::gemm::KernelTmaWarpSpecialized2SmMxf8f6f4Sm100>::CollectiveOp;

__device__ __forceinline__ void cp_if(uint32_t dst,uint64_t desc,unsigned mode){
 asm volatile("{.reg .pred p; setp.ne.u32 p,%2,0; @p tcgen05.cp.cta_group::2.32x128b.warpx4 [%0],%1;}"
   ::"r"(dst),"l"(desc),"r"(mode):"memory");
}

__global__ void copy_mma_stream(float* output,unsigned long long* times,unsigned* checks,
 unsigned* metadata,int rounds,int tiles,unsigned mode){
 using MMA=typename Collective::TiledMma;using LA=typename Collective::SmemLayoutA;using LB=typename Collective::SmemLayoutB;
 __shared__ __align__(128) cutlass::float_e4m3_t sa[cosize_v<LA>],sb[cosize_v<LB>];
 __shared__ __align__(128) unsigned char scales[4096];
 __shared__ __align__(16) uint64_t bar;
 __shared__ uint32_t tb;
 auto cluster=cooperative_groups::this_cluster();int rank=cluster.block_rank(),warp=threadIdx.x/32;
 for(int i=threadIdx.x;i<cosize_v<LA>;i+=blockDim.x)reinterpret_cast<unsigned char*>(sa)[i]=0x38;
 for(int i=threadIdx.x;i<cosize_v<LB>;i+=blockDim.x)reinterpret_cast<unsigned char*>(sb)[i]=0x38;
 for(int i=threadIdx.x;i<4096;i+=blockDim.x)scales[i]=i<2048?0x7f:0x80;
 if(threadIdx.x==0)cutlass::arch::ClusterBarrier::init(&bar,1);
 cutlass::arch::fence_barrier_init();TMEM::Allocator2Sm allocator;
 if(warp==0)allocator.allocate(512,&tb);
 __syncthreads();if(warp==0)allocator.release_allocation_lock();
 uint32_t row=tb+(warp*32u<<16);
 if(warp<4){
   for(int col=0;col<256;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0u,row+col);
   for(int col=256;col<288;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0x38383838u,row+col);
   for(int col=288;col<304;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0x7f7f7f7fu,row+col);
   cutlass::arch::fence_view_async_tmem_store();
 }
 cutlass::arch::fence_view_async_shared();asm volatile("tcgen05.fence::before_thread_sync;":::"memory");cluster.sync();asm volatile("tcgen05.fence::after_thread_sync;":::"memory");
 MMA mma;auto thr=mma.get_slice(0);
 auto ta=thr.make_fragment_A(make_tensor(make_smem_ptr(sa),LA{}))(_,_,_,0);
 auto tv=thr.make_fragment_B(make_tensor(make_smem_ptr(sb),LB{}))(_,_,_,0);
 auto sfa=make_tensor<typename MMA::FrgTypeSFA>(shape(typename Collective::SmemLayoutAtomSFA{}));sfa.data()=tb+288;
 auto sfb=make_tensor<typename MMA::FrgTypeSFB>(shape(typename Collective::SmemLayoutAtomSFB{}));sfb.data()=tb+304;
 uint64_t da[4],db[4];uint32_t ids[4],fa[4],fb[4];
 #pragma unroll
 for(int k=0;k<4;k++){
   auto atom=mma.with(UMMA::ScaleOut::One,sfa(_,_,k),sfb(_,_,k));
   auto ak=ta(_,_,k);auto bk=tv(_,_,k);da[k]=ak(_0{});db[k]=bk(_0{});
   fa[k]=atom.tsfa_addr_;fb[k]=atom.tsfb_addr_;
   ids[k]=uint32_t(UMMA::make_runtime_instr_desc_block_scaled<>(atom.idesc_,fa[k],fb[k])>>32);
   if(rank==0 && threadIdx.x==0){metadata[k]=fa[k];metadata[4+k]=fb[k];metadata[8+k]=ids[k];}
 }
 unsigned errors=0,words=0;
 #pragma unroll 1
 for(int it=0;it<rounds;it++){
   // The preceding window's completion and cluster sync precede all reuse.
   if(warp<4){
     for(int col=304;col<304+tiles*8;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0u,row+col);
     // All modes consume the same numerical scales. Only address/dependency
     // differs: fixed scale is prepared before timing, copied scale during it.
     uint32_t fixed=(it&1)?0x80808080u:0x7f7f7f7fu;
     for(int col=496;col<512;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(fixed,row+col);
     cutlass::arch::fence_view_async_tmem_store();
   }
   asm volatile("tcgen05.fence::before_thread_sync;":::"memory");cluster.sync();asm volatile("tcgen05.fence::after_thread_sync;":::"memory");
   if(rank==0 && warp==12){
     UMMA::SmemDescriptor d{};d.start_address_=cute::cast_smem_ptr_to_uint(scales+(it&1)*2048)>>4;
     d.stride_byte_offset_=8;d.version_=1;uint64_t desc=d;
     uint64_t begin;asm volatile("mov.u64 %0,%%clock64;":"=l"(begin)::"memory");
     if(elect_one_sync()){
       #pragma unroll 1
       for(int tile=0;tile<tiles;tile++){
         uint32_t copy_dst=tb+304+tile*8;
         uint32_t qdelta=mode==2?tile*8:192;
         uint32_t vdelta=mode==2?tile*8+4:192;
         cp_if(copy_dst,desc,mode);
         #pragma unroll
         for(int k=0;k<4;k++){
           asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::2.kind::mxf8f6f4.block_scale [%0],%1,%2,%3,[%4],[%5],p;}"
             ::"r"(tb),"l"(da[k]),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]+qdelta));
         }
         cp_if(copy_dst+4,desc,mode);
         #pragma unroll
         for(int k=0;k<4;k++){
           asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::2.kind::mxf8f6f4.block_scale [%0],[%1],%2,%3,[%4],[%5],p;}"
             ::"r"(tb+128),"r"(tb+256+k*8),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]+vdelta));
         }
       }
       cutlass::arch::umma_arrive_multicast_2x1SM_no_elect(&bar,3);
     }
     cutlass::arch::ClusterBarrier::wait(&bar,it&1);
     uint64_t end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
     if(threadIdx.x%32==0){times[it*2]=begin;times[it*2+1]=end;}
   }
   if(warp==12)cutlass::arch::ClusterBarrier::wait(&bar,it&1);
   asm volatile("tcgen05.fence::before_thread_sync;":::"memory");cluster.sync();asm volatile("tcgen05.fence::after_thread_sync;":::"memory");
   if(warp<4){
     uint32_t expected=mode?((it&1)?0x80808080u:0x7f7f7f7fu):0u;
     for(int col=304;col<304+tiles*8;col++){
       uint32_t v;SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b1x::copy(row+col,v);
       cutlass::arch::fence_view_async_tmem_load();errors+=(v!=expected);words++;
     }
   }
   asm volatile("tcgen05.fence::before_thread_sync;":::"memory");cluster.sync();asm volatile("tcgen05.fence::after_thread_sync;":::"memory");
 }
 checks[(rank*512+threadIdx.x)*2]=errors;checks[(rank*512+threadIdx.x)*2+1]=words;
 if(warp<4)for(int col=0;col<256;col++){
   uint32_t v;SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b1x::copy(row+col,v);
   cutlass::arch::fence_view_async_tmem_load();output[(rank*128+threadIdx.x)*256+col]=__uint_as_float(v);
 }
 asm volatile("tcgen05.fence::before_thread_sync;":::"memory");cluster.sync();asm volatile("tcgen05.fence::after_thread_sync;":::"memory");if(warp==0)allocator.free(tb,512);
}

int main(int argc,char** argv){
 bool negative=argc>1&&!strcmp(argv[1],"negative");
 bool smoke=negative||(argc>1&&!strcmp(argv[1],"smoke"));int rounds=smoke?4:128;
 float* output;unsigned long long* times;unsigned *checks,*meta;
 ck(cudaMalloc(&output,256*256*4));ck(cudaMalloc(&times,128*2*8));ck(cudaMalloc(&checks,1024*2*4));ck(cudaMalloc(&meta,12*4));
 cudaFuncAttributes fn{};ck(cudaFuncGetAttributes(&fn,copy_mma_stream));int padding=179632-int(fn.sharedSizeBytes);if(padding<0)return 3;
 ck(cudaFuncSetAttribute(copy_mma_stream,cudaFuncAttributeMaxDynamicSharedMemorySize,padding));
 cudaLaunchConfig_t cfg{};cfg.gridDim=dim3(2);cfg.blockDim=dim3(512);cfg.dynamicSmemBytes=padding;
 cudaLaunchAttribute attr{};attr.id=cudaLaunchAttributeClusterDimension;attr.val.clusterDim={2,1,1};cfg.attrs=&attr;cfg.numAttrs=1;
 fprintf(stderr,"REGS=%d STATIC=%zu DYNAMIC=%d\n",fn.numRegs,fn.sharedSizeBytes,padding);fflush(stderr);
 for(int sweep=0;sweep<(smoke?1:2);sweep++){
   std::vector<unsigned> modes={0,1,2};std::vector<int> sizes=smoke?std::vector<int>{1,2,16}:std::vector<int>{1,2,4,8,16};
   if(negative){modes={2};sizes={1};}
   if(sweep){std::reverse(modes.begin(),modes.end());std::reverse(sizes.begin(),sizes.end());}
   for(unsigned mode:modes)for(int tiles:sizes){
     std::vector<unsigned long long> samples;
     for(int rep=0;rep<(smoke?1:20);rep++){
       ck(cudaMemset(times,0,128*2*8));ck(cudaMemset(checks,0xff,1024*2*4));
       ck(cudaLaunchKernelEx(&cfg,copy_mma_stream,output,times,checks,meta,rounds,tiles,mode));ck(cudaDeviceSynchronize());
       std::vector<unsigned long long> stamps(rounds*2);ck(cudaMemcpy(stamps.data(),times,stamps.size()*8,cudaMemcpyDeviceToHost));
       std::vector<unsigned> status(2048);ck(cudaMemcpy(status.data(),checks,status.size()*4,cudaMemcpyDeviceToHost));
       for(int rank=0;rank<2;rank++)for(int t=0;t<512;t++){
         int i=(rank*512+t)*2;unsigned expected=t<128?rounds*tiles*8:0;
         if(status[i]||status[i+1]!=expected){float first;ck(cudaMemcpy(&first,output,4,cudaMemcpyDeviceToHost));fprintf(stderr,"BAD COPY mode%u tiles%d rank%d t%d errors%u words%u expected%u FIRST_ACCUM %.9g EXPECTED_ACCUM %.9g\n",mode,tiles,rank,t,status[i],status[i+1],expected,first,128.f*tiles*(rounds+rounds/2));return 4;}
       }
       std::vector<float> values(256*256);ck(cudaMemcpy(values.data(),output,values.size()*4,cudaMemcpyDeviceToHost));
       float expected=128.f*tiles*(rounds+rounds/2);
       for(int i=0;i<int(values.size());i++)if(values[i]!=expected){fprintf(stderr,"BAD MMA mode%u tiles%d i%d got%g expected%g\n",mode,tiles,i,values[i],expected);return 5;}
       unsigned layout[12];ck(cudaMemcpy(layout,meta,sizeof(layout),cudaMemcpyDeviceToHost));
       for(int k=0;k<4;k++)if((layout[k]&0x3fffffffu)!=288u||(layout[k+4]&0x3fffffffu)!=304u){fprintf(stderr,"BAD SCALE LAYOUT k%d A%x B%x\n",k,layout[k],layout[4+k]);return 6;}
       for(int it=0;it<rounds;it++){
         auto a=stamps[it*2],b=stamps[it*2+1];if(!a||b<=a||b-a>1000000){fprintf(stderr,"BAD CLOCK\n");return 7;}
         if(smoke||(rep>=10&&it>=10))samples.push_back(b-a);
       }
     }
     std::sort(samples.begin(),samples.end());
     printf("{\"sweep\":%d,\"mode\":%u,\"tiles\":%d,\"smoke\":%d,\"samples\":%zu,\"min\":%llu,\"median\":%llu,\"p90\":%llu,\"max\":%llu,\"counts\":{",sweep,mode,tiles,int(smoke),samples.size(),samples.front(),samples[samples.size()/2],samples[samples.size()*9/10],samples.back());
     bool first=true;for(size_t i=0;i<samples.size();){size_t j=i+1;while(j<samples.size()&&samples[j]==samples[i])j++;printf("%s\"%llu\":%zu",first?"":",",samples[i],j-i);first=false;i=j;}printf("}}\n");fflush(stdout);
   }
 }
 ck(cudaFree(output));ck(cudaFree(times));ck(cudaFree(checks));ck(cudaFree(meta));
}
