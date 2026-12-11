// SF modes: 0 resident, 1 live refresh, 2 alternating-live check, 3 scratch refresh.
// All modes of each SS/TS path use the same kernel machine code.
// Initialization, output checking, and host launch overhead are outside clock64.
#include <cuda_runtime.h>
#include <cuda_profiler_api.h>
#include <cute/tensor.hpp>
#include <cute/arch/tmem_allocator_sm100.hpp>
#include <cutlass/gemm/collective/collective_builder.hpp>
#include <cutlass/arch/barrier.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <set>
#include <vector>
using namespace cute;
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA: %s\n",cudaGetErrorString(e));exit(1);}}

template<bool TS> using CollectiveFor=typename cutlass::gemm::collective::CollectiveBuilder<
 cutlass::arch::Sm100,cutlass::arch::OpClassBlockScaledTensorOp,
 cutlass::mx_float8_t<cutlass::float_e4m3_t>,Stride<int,_1,int>,16,
 cutlass::mx_float8_t<cutlass::float_e4m3_t>,Stride<int,_1,int>,16,
 float,Shape<Int<(TS ? 128 : 128)>,_128,_128>,Shape<_1,_1,_1>,
 cutlass::gemm::collective::StageCount<1>,
 cutlass::gemm::KernelTmaWarpSpecialized1SmMxf8f6f4Sm100>::CollectiveOp;
using SupplyCollective=CollectiveFor<false>;
using MMA=typename SupplyCollective::TiledMma;using LA=typename SupplyCollective::SmemLayoutA;using LB=typename SupplyCollective::SmemLayoutB;
constexpr int A_BYTES=cosize_v<LA>,B_BYTES=cosize_v<LB>;
constexpr int SF_OFFSET=A_BYTES+B_BYTES, SF_BANK_BYTES=512;
constexpr int BAR_OFFSET=(SF_OFFSET+2*SF_BANK_BYTES+15)/16*16;
constexpr int MIN_SMEM=(BAR_OFFSET+20+127)/128*128;

__host__ __device__ int av(int m,int k,int pattern){return pattern==0?1:1+(m/16+k/32+pattern)%3;}
__host__ __device__ int bv(int n,int k,int pattern){return pattern==0?1:1+(n/16+k/32+pattern)%2;}
__device__ unsigned char byte_of(int x){return x==1?0x38:x==2?0x40:0x44;}

template<bool TS> __global__ __launch_bounds__(512) void mma_supply(
 float* output,unsigned long long* ticks,unsigned* smids,unsigned long long* descriptors,
 int iterations,int batch,int pattern,unsigned scale_byte,int sf_mode){
 using KC=CollectiveFor<TS>;using KMMA=typename KC::TiledMma;using KLA=typename KC::SmemLayoutA;using KLB=typename KC::SmemLayoutB;
 extern __shared__ __align__(128) unsigned char storage[];
 auto sa=reinterpret_cast<cutlass::float_e4m3_t*>(storage);
 auto sb=reinterpret_cast<cutlass::float_e4m3_t*>(storage+A_BYTES);
 auto bar=reinterpret_cast<uint64_t*>(storage+BAR_OFFSET);
 auto tb=reinterpret_cast<uint32_t*>(storage+BAR_OFFSET+16);
 int tid=threadIdx.x,warp=tid/32;
 auto a=make_tensor(make_smem_ptr(sa),KLA{});
 auto b=make_tensor(make_smem_ptr(sb),KLB{});
 for(int i=tid;i<128*128;i+=blockDim.x){
   int row=i%128,k=i/128;
   a(make_coord(row,k%32),0,k/32,make_coord(0,0))=cutlass::float_e4m3_t(float(av(row,k,pattern)));
   b(make_coord(row,k%32),0,k/32,make_coord(0,0))=cutlass::float_e4m3_t(float(bv(row,k,pattern)));
 }
 for(int i=tid;i<2*SF_BANK_BYTES;i+=blockDim.x)storage[SF_OFFSET+i]=scale_byte+i/SF_BANK_BYTES;
 if(tid==384){cutlass::arch::ClusterBarrier::init(bar,1);asm volatile("fence.mbarrier_init.release.cluster;":::"memory");}
 TMEM::Allocator1Sm allocator;
 if(warp==12)allocator.allocate(512,tb);
 __syncthreads();
 if(warp==12)allocator.release_allocation_lock();
 if(warp<4){
   uint32_t row=*tb+(warp*32u<<16);
   for(int col=0;col<128;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0u,row+col);
   uint32_t scales=scale_byte*0x01010101u;
   for(int col=320;col<352;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(scales,row+col);
   for(int col=0;col<32;col++){
     uint32_t word=0;
     #pragma unroll
     for(int j=0;j<4;j++)word|=uint32_t(byte_of(av(tid,col*4+j,pattern)))<<(8*j);
     SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(word,row+384+col);
   }
   cutlass::arch::fence_view_async_tmem_store();
   asm volatile("tcgen05.fence::before_thread_sync;":::"memory");
 }
 cutlass::arch::fence_view_async_shared();
 __syncthreads();
 asm volatile("tcgen05.fence::after_thread_sync;":::"memory");
 KMMA mma;auto thr=mma.get_slice(0);
 auto ta=thr.make_fragment_A(a)(_,_,_,0);auto tv=thr.make_fragment_B(b)(_,_,_,0);
 auto sfa=make_tensor<typename KMMA::FrgTypeSFA>(shape(typename KC::SmemLayoutAtomSFA{}));sfa.data()=*tb+320;
 auto sfb=make_tensor<typename KMMA::FrgTypeSFB>(shape(typename KC::SmemLayoutAtomSFB{}));sfb.data()=*tb+336;
 if(warp==12){
   uint64_t da[4],db[4];uint32_t ids[4],fa[4],fb[4];
   uint32_t dst=*tb,src=*tb+384,bar_ptr=cute::cast_smem_ptr_to_uint(bar);
   #pragma unroll
   for(int k=0;k<4;k++){
     auto atom=mma.with(UMMA::ScaleOut::One,sfa(_,_,k),sfb(_,_,k));
     auto ak=ta(_,_,k);auto bk=tv(_,_,k);
     da[k]=ak(_0{});db[k]=bk(_0{});fa[k]=atom.tsfa_addr_;fb[k]=atom.tsfb_addr_;
     ids[k]=uint32_t(UMMA::make_runtime_instr_desc_block_scaled<>(atom.idesc_,fa[k],fb[k])>>32);
   }
   auto sf_tensor=make_tensor(make_smem_ptr(storage+SF_OFFSET),Layout<Shape<_32,_16>,Stride<_16,_1>>{});
   uint64_t sf_desc=UMMA::make_umma_desc<UMMA::Major::K>(sf_tensor);
   if(elect_one_sync()){
     int phase=0;unsigned long long start,end;
     asm volatile("mov.u64 %0,%%clock64;":"=l"(start)::"memory");
     #pragma unroll 1
     for(int it=0;it<iterations;it++){
       #pragma unroll 1
       for(int bi=0;bi<batch;bi++){
         if(sf_mode){
           uint64_t selected=sf_desc+uint64_t(sf_mode==2 ? (bi&1)*(SF_BANK_BYTES/16) : 0);
           SM100::TMEM::UTCCP::SM100_UTCCP_4x32dp128bit_1cta::copy(selected,dst+320+(sf_mode==3 ? 32 : 0));
           SM100::TMEM::UTCCP::SM100_UTCCP_4x32dp128bit_1cta::copy(selected,dst+336+(sf_mode==3 ? 32 : 0));
         }
         #pragma unroll
         for(int k=0;k<4;k++){
           if constexpr(!TS){
             asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::1.kind::mxf8f6f4.block_scale [%0],%1,%2,%3,[%4],[%5],p;}"
               ::"r"(dst),"l"(da[k]),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));
           }else{
             asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::1.kind::mxf8f6f4.block_scale [%0],[%1],%2,%3,[%4],[%5],p;}"
               ::"r"(dst),"r"(src+k*8),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));
           }
         }
       }
       asm volatile("tcgen05.commit.cta_group::1.mbarrier::arrive::one.shared::cluster.b64 [%0];"::"r"(bar_ptr):"memory");
       cutlass::arch::ClusterBarrier::wait(bar,phase);phase^=1;
     }
     asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
     ticks[blockIdx.x]=end-start;
     unsigned sm;asm volatile("mov.u32 %0,%%smid;":"=r"(sm));smids[blockIdx.x]=sm;
     if(blockIdx.x==0){for(int k=0;k<4;k++){
       descriptors[k*5]=da[k];descriptors[k*5+1]=db[k];descriptors[k*5+2]=ids[k];
       descriptors[k*5+3]=fa[k];descriptors[k*5+4]=fb[k];
     }descriptors[20]=sf_desc;descriptors[21]=sf_desc+SF_BANK_BYTES/16;}
     asm volatile("tcgen05.fence::after_thread_sync; tcgen05.fence::before_thread_sync;":::"memory");
   }
 }
 __syncthreads();
 if(warp<4){
   asm volatile("tcgen05.fence::after_thread_sync;":::"memory");
   uint32_t row=*tb+(warp*32u<<16);
   for(int col=0;col<128;col++){
     uint32_t value;SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b1x::copy(row+col,value);
     cutlass::arch::fence_view_async_tmem_load();
     output[(blockIdx.x*128+tid)*128+col]=__uint_as_float(value);
   }
   if(sf_mode==3){
     for(int side=0;side<2;side++)for(int col=0;col<4;col++){
       uint32_t value;SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b1x::copy(row+352+side*16+col,value);
       cutlass::arch::fence_view_async_tmem_load();
       if(value!=scale_byte*0x01010101u)output[(blockIdx.x*128+tid)*128]=__uint_as_float(0x7fc00000u);
     }
   }
   asm volatile("tcgen05.fence::before_thread_sync;":::"memory");
 }
 __syncthreads();if(warp==12)allocator.free(*tb,512);
}

template<bool TS>void run(int grid,int smem,int iterations,int batch,int pattern,unsigned sf,bool profile,int sf_mode){
 float* output;unsigned long long *ticks,*descs;unsigned* ids;
 ck(cudaMalloc(&output,size_t(grid)*128*128*4));ck(cudaMalloc(&ticks,grid*8));ck(cudaMalloc(&ids,grid*4));ck(cudaMalloc(&descs,22*8));
 ck(cudaFuncSetAttribute(mma_supply<TS>,cudaFuncAttributeMaxDynamicSharedMemorySize,190464));
 std::vector<float> values(size_t(grid)*128*128);std::vector<unsigned long long> clocks(grid),desc(22);std::vector<unsigned> smids(grid);
 std::vector<float> expected(128*128);
 for(int m=0;m<128;m++)for(int n=0;n<128;n++){
   int dot=0;for(int k=0;k<128;k++)dot+=av(m,k,pattern)*bv(n,k,pattern);
   expected[m*128+n]=float(dot*iterations*(sf_mode==2 ? (batch+1)/2+4*(batch/2) : batch))*(sf==127?1.0f:4.0f);
 }
 int samples=profile?1:2;
 for(int rep=0;rep<10+samples;rep++){
   if(profile&&rep==10)ck(cudaProfilerStart());
   mma_supply<TS><<<grid,512,smem>>>(output,ticks,ids,descs,iterations,batch,pattern,sf,sf_mode);
   ck(cudaGetLastError());ck(cudaDeviceSynchronize());
   if(profile&&rep==10)ck(cudaProfilerStop());
   ck(cudaMemcpy(values.data(),output,values.size()*4,cudaMemcpyDeviceToHost));
   for(size_t j=0;j<values.size();j++)if(values[j]!=expected[j%(128*128)]){
     fprintf(stderr,"OUTPUT_MISMATCH ts=%d grid=%d smem=%d it=%d batch=%d pattern=%d sf=%u rep=%d index=%zu actual=%g expected=%g\n",TS,grid,smem,iterations,batch,pattern,sf,rep,j,values[j],expected[j%(128*128)]);exit(2);
   }
   if(rep>=10){
     ck(cudaMemcpy(clocks.data(),ticks,grid*8,cudaMemcpyDeviceToHost));ck(cudaMemcpy(smids.data(),ids,grid*4,cudaMemcpyDeviceToHost));ck(cudaMemcpy(desc.data(),descs,176,cudaMemcpyDeviceToHost));
     std::set<unsigned> unique(smids.begin(),smids.end());
     printf("{\"sf_mode\":%d,\"ts\":%d,\"grid\":%d,\"threads\":512,\"smem\":%d,\"iterations\":%d,\"batch\":%d,\"pattern\":%d,\"sf_byte\":%u,\"sample\":%d,\"warmup\":10,\"output_exact\":true,\"unique_sms\":%zu,\"cycles\":[",sf_mode,TS,grid,smem,iterations,batch,pattern,sf,rep-10,unique.size());
     for(int i=0;i<grid;i++)printf("%s%llu",i?",":"",clocks[i]);printf("],\"smids\":[");
     for(int i=0;i<grid;i++)printf("%s%u",i?",":"",smids[i]);printf("],\"descriptors\":[");
     for(int i=0;i<22;i++)printf("%s%llu",i?",":"",desc[i]);printf("]}\n");fflush(stdout);
   }
 }
 ck(cudaFree(output));ck(cudaFree(ticks));ck(cudaFree(ids));ck(cudaFree(descs));
}

int main(int argc,char** argv){
 if(argc==2&&!strcmp(argv[1],"--describe")){
   printf("MIN_SMEM=%d A_BYTES=%d B_BYTES=%d\n",MIN_SMEM,A_BYTES,B_BYTES);print(LA{});printf("\n");print(LB{});printf("\n");print(shape(typename SupplyCollective::SmemLayoutAtomSFA{}));printf("\n");return 0;
 }
 if(argc==2&&(!strcmp(argv[1],"--smoke")||!strcmp(argv[1],"--matrix"))){
   cudaDeviceProp prop;ck(cudaGetDeviceProperties(&prop,0));if(prop.major!=10||prop.minor!=3||prop.multiProcessorCount!=148)return 5;
   bool smoke=!strcmp(argv[1],"--smoke");
   for(int ts:{0,1})for(int grid:{1,148})for(int smem:{MIN_SMEM,190464})for(int mode=0;mode<4;mode++){
     if(smoke){
       for(int pattern:{0,1,3})for(unsigned sf:{127u,128u}){
         if(ts)run<true>(grid,smem,8,4,pattern,sf,false,mode);else run<false>(grid,smem,8,4,pattern,sf,false,mode);
       }
     }else{
       if(mode==2)continue;
       for(int batch:{1,4,16,64})for(int it:{8,32,128}){
         if(ts)run<true>(grid,smem,it,batch,1,127,false,mode);else run<false>(grid,smem,it,batch,1,127,false,mode);
       }
     }
   }
   return 0;
 }
 if(argc!=10){fprintf(stderr,"Usage: ts grid smem iterations batch pattern sf_byte profile sf_mode\n");return 3;}
 int ts=atoi(argv[1]),grid=atoi(argv[2]),smem=atoi(argv[3]),it=atoi(argv[4]),batch=atoi(argv[5]),pattern=atoi(argv[6]),sf=atoi(argv[7]),profile=atoi(argv[8]),mode=atoi(argv[9]);
 if((ts!=0&&ts!=1)||(grid!=1&&grid!=148)||(smem!=MIN_SMEM&&smem!=190464)||it<1||it>128||batch<1||batch>64||pattern<0||pattern>3||(sf!=127&&sf!=128)||(profile!=0&&profile!=1)||mode<0||mode>3)return 4;
 cudaDeviceProp prop;ck(cudaGetDeviceProperties(&prop,0));if(prop.major!=10||prop.minor!=3||prop.multiProcessorCount!=148){fprintf(stderr,"Unexpected GPU\n");return 5;}
 if(ts)run<true>(grid,smem,it,batch,pattern,sf,profile,mode);else run<false>(grid,smem,it,batch,pattern,sf,profile,mode);
 return 0;
}
