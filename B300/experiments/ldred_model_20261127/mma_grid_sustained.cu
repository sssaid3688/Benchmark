// Independent all-resident-cluster MXFP8 service test. No native FA timing input.
#include <cuda_runtime.h>
#include <cooperative_groups.h>
#include <cute/tensor.hpp>
#include <cute/arch/tmem_allocator_sm100.hpp>
#include <cutlass/gemm/collective/collective_builder.hpp>
#include <cutlass/arch/barrier.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstdint>
#include <cstring>
#include <set>
#include <string>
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

__global__ __launch_bounds__(512,1) void mma_grid_scale(float* output,unsigned long long* times,unsigned* meta,int rounds,int tiles){
 using MMA=typename Collective::TiledMma;using LA=typename Collective::SmemLayoutA;using LB=typename Collective::SmemLayoutB;
 __shared__ __align__(128) cutlass::float_e4m3_t sa[cosize_v<LA>],sb[cosize_v<LB>];
 __shared__ __align__(16) uint64_t bar;
 __shared__ uint32_t tb;
 auto cluster=cooperative_groups::this_cluster();auto grid=cooperative_groups::this_grid();
 unsigned rank=cluster.block_rank(),warp=threadIdx.x/32,cid=blockIdx.x/2;
 output+=size_t(cid)*65536;times+=size_t(cid)*rounds*4;meta+=blockIdx.x*6;
 if(threadIdx.x==0){unsigned sm;asm volatile("mov.u32 %0,%%smid;":"=r"(sm));meta[0]=sm;meta[2]=blockIdx.x;meta[3]=rank;meta[4]=cid;meta[5]=grid.is_valid();}
 for(int i=threadIdx.x;i<cosize_v<LA>;i+=blockDim.x)reinterpret_cast<unsigned char*>(sa)[i]=0x38;
 for(int i=threadIdx.x;i<cosize_v<LB>;i+=blockDim.x)reinterpret_cast<unsigned char*>(sb)[i]=0x38;
 if(threadIdx.x==0)cutlass::arch::ClusterBarrier::init(&bar,1);
 cutlass::arch::fence_barrier_init();TMEM::Allocator2Sm allocator;
 if(warp==0)allocator.allocate(512,&tb);
 __syncthreads();if(warp==0)allocator.release_allocation_lock();
 uint32_t row=tb+(warp*32u<<16);
 if(warp<4){
   for(int col=0;col<256;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0u,row+col);
   for(int col=320;col<352;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0x7f7f7f7fu,row+col);
   for(int col=384;col<416;col++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0x38383838u,row+col);
   cutlass::arch::fence_view_async_tmem_store();
 }
 cutlass::arch::fence_view_async_shared();
 asm volatile("tcgen05.fence::before_thread_sync;":::"memory");cluster.sync();asm volatile("tcgen05.fence::after_thread_sync;":::"memory");
 MMA mma;auto thr=mma.get_slice(0);
 auto ta=thr.make_fragment_A(make_tensor(make_smem_ptr(sa),LA{}))(_,_,_,0);
 auto tv=thr.make_fragment_B(make_tensor(make_smem_ptr(sb),LB{}))(_,_,_,0);
 auto sfa=make_tensor<typename MMA::FrgTypeSFA>(shape(typename Collective::SmemLayoutAtomSFA{}));sfa.data()=tb+320;
 auto sfb=make_tensor<typename MMA::FrgTypeSFB>(shape(typename Collective::SmemLayoutAtomSFB{}));sfb.data()=tb+336;
 uint64_t da[4],db[4];uint32_t ids[4],fa[4],fb[4];
 if(rank==0 && warp==12){
   #pragma unroll
   for(int k=0;k<4;k++){
     auto atom=mma.with(UMMA::ScaleOut::One,sfa(_,_,k),sfb(_,_,k));auto ak=ta(_,_,k);auto bk=tv(_,_,k);
     da[k]=ak(_0{});db[k]=bk(_0{});fa[k]=atom.tsfa_addr_;fb[k]=atom.tsfb_addr_;
     ids[k]=uint32_t(UMMA::make_runtime_instr_desc_block_scaled<>(atom.idesc_,fa[k],fb[k])>>32);
   }
 }
 #pragma unroll 1
 for(int it=0;it<rounds;it++){
   // All clusters coexist at this cooperative barrier. It is outside timing.
   asm volatile("tcgen05.fence::before_thread_sync;":::"memory");grid.sync();asm volatile("tcgen05.fence::after_thread_sync;":::"memory");
   if(rank==0 && warp==12){
     unsigned sm0;asm volatile("mov.u32 %0,%%smid;":"=r"(sm0));
     uint64_t begin;asm volatile("mov.u64 %0,%%clock64;":"=l"(begin)::"memory");
     if(elect_one_sync()){
       #pragma unroll 1
       for(int tile=0;tile<tiles;tile++){
         #pragma unroll
         for(int k=0;k<4;k++){
           asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::2.kind::mxf8f6f4.block_scale [%0],%1,%2,%3,[%4],[%5],p;}"
             ::"r"(tb),"l"(da[k]),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));
         }
         #pragma unroll
         for(int k=0;k<4;k++){
           asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::2.kind::mxf8f6f4.block_scale [%0],[%1],%2,%3,[%4],[%5],p;}"
             ::"r"(tb+128),"r"(tb+384+k*8),"l"(db[k]),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));
         }
       }
       cutlass::arch::umma_arrive_multicast_2x1SM_no_elect(&bar,3);
     }
     // Entire producer warp waits; no single-lane completion extrapolation.
     cutlass::arch::ClusterBarrier::wait(&bar,it&1);
     uint64_t end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
     unsigned sm1;asm volatile("mov.u32 %0,%%smid;":"=r"(sm1));
     if(threadIdx.x%32==0){times[it*4]=begin;times[it*4+1]=end;times[it*4+2]=sm0;times[it*4+3]=sm1;}
   }
   if(warp==12)cutlass::arch::ClusterBarrier::wait(&bar,it&1);
   asm volatile("tcgen05.fence::before_thread_sync;":::"memory");cluster.sync();asm volatile("tcgen05.fence::after_thread_sync;":::"memory");
 }
 if(warp<4)for(int col=0;col<256;col++){
   uint32_t v;SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b1x::copy(row+col,v);
   cutlass::arch::fence_view_async_tmem_load();output[(rank*128+threadIdx.x)*256+col]=__uint_as_float(v);
 }
 if(threadIdx.x==0){unsigned sm;asm volatile("mov.u32 %0,%%smid;":"=r"(sm));meta[1]=sm;}
 // All TMEM readers must finish before paired deallocation.
 asm volatile("tcgen05.fence::before_thread_sync;":::"memory");cluster.sync();asm volatile("tcgen05.fence::after_thread_sync;":::"memory");if(warp==0)allocator.free(tb,512);
}

static uint64_t fnv(const void* ptr,size_t bytes){uint64_t h=14695981039346656037ull;auto p=(const unsigned char*)ptr;for(size_t i=0;i<bytes;i++)h=(h^p[i])*1099511628211ull;return h;}
static void write_all(FILE* f,const void* p,size_t n){if(fwrite(p,1,n,f)!=n){perror("write");exit(10);}}
int main(int argc,char** argv){
 if(argc<2)return 2;std::string dir=argv[1];bool smoke=argc>2&&!strcmp(argv[2],"smoke");int rounds=smoke?2:512;
 cudaDeviceProp prop{};ck(cudaGetDeviceProperties(&prop,0));if(prop.multiProcessorCount!=148||!prop.cooperativeLaunch)return 3;
 float* output;unsigned long long* times;unsigned* meta;
 ck(cudaMalloc(&output,20ull*74*65536*4));ck(cudaMalloc(&times,20ull*74*rounds*4*8));ck(cudaMalloc(&meta,20ull*148*6*4));
 cudaFuncAttributes fn{};ck(cudaFuncGetAttributes(&fn,mma_grid_scale));int padding=179632-int(fn.sharedSizeBytes);if(padding<0)return 4;
 ck(cudaFuncSetAttribute(mma_grid_scale,cudaFuncAttributeMaxDynamicSharedMemorySize,padding));
 cudaLaunchAttribute attrs[2]{};attrs[0].id=cudaLaunchAttributeClusterDimension;attrs[0].val.clusterDim={2,1,1};attrs[1].id=cudaLaunchAttributeCooperative;attrs[1].val.cooperative=1;
 cudaLaunchConfig_t cfg{};cfg.blockDim=dim3(512);cfg.dynamicSmemBytes=padding;cfg.attrs=attrs;cfg.numAttrs=2;cfg.gridDim=dim3(148);
 int maxclusters=0;ck(cudaOccupancyMaxActiveClusters(&maxclusters,mma_grid_scale,&cfg));
 fprintf(stderr,"SM=%d REGS=%d LOCAL=%zu STATIC=%zu DYNAMIC=%d MAXCLUSTERS=%d COOPERATIVE=1\n",prop.multiProcessorCount,fn.numRegs,fn.localSizeBytes,fn.sharedSizeBytes,padding,maxclusters);fflush(stderr);
 if(maxclusters<74)return 5;
 for(int sweep=0;sweep<(smoke?1:2);sweep++){
   std::vector<int> grids=smoke?std::vector<int>{1,74}:std::vector<int>{1,74};
   std::vector<int> lengths=smoke?std::vector<int>{64}:std::vector<int>{512};
   if(sweep){std::reverse(grids.begin(),grids.end());std::reverse(lengths.begin(),lengths.end());}
   for(int clusters:grids)for(int tiles:lengths){
     cfg.gridDim=dim3(2*clusters);
     std::string stem=dir+"/s"+std::to_string(sweep)+"_c"+std::to_string(clusters)+"_n"+std::to_string(tiles);
     FILE* trace=fopen((stem+"_trace.bin").c_str(),"wb");if(!trace)return 9;
     std::vector<uint64_t> digests,trace_digests;
     std::vector<float> values(size_t(clusters)*65536);
     std::vector<unsigned long long> stamps(size_t(clusters)*rounds*4);
     std::vector<unsigned> ids(size_t(clusters)*2*6);
     int total=smoke?1:20;
     ck(cudaMemset(output,0xff,total*values.size()*4));ck(cudaMemset(times,0,total*stamps.size()*8));ck(cudaMemset(meta,0xff,total*ids.size()*4));
     // Enqueue all 20 independent launches before any host readback. Ten warmups,
     // ten measured launches; each has its own output, timestamps and metadata.
     for(int rep=0;rep<total;rep++)ck(cudaLaunchKernelEx(&cfg,mma_grid_scale,output+rep*values.size(),times+rep*stamps.size(),meta+rep*ids.size(),rounds,tiles));
     ck(cudaDeviceSynchronize());
     for(int rep=0;rep<total;rep++){
       ck(cudaMemcpy(values.data(),output+rep*values.size(),values.size()*4,cudaMemcpyDeviceToHost));
       ck(cudaMemcpy(stamps.data(),times+rep*stamps.size(),stamps.size()*8,cudaMemcpyDeviceToHost));ck(cudaMemcpy(ids.data(),meta+rep*ids.size(),ids.size()*4,cudaMemcpyDeviceToHost));
       float expected=float(rounds*tiles*128);for(size_t i=0;i<values.size();i++)if(values[i]!=expected){fprintf(stderr,"BAD_ACCUM c%d n%d rep%d i%zu value%.9g expected%.9g\n",clusters,tiles,rep,i,values[i],expected);return 6;}
       std::set<unsigned> sms;
       for(int block=0;block<2*clusters;block++){
         unsigned* v=&ids[block*6];if(v[0]!=v[1]||v[2]!=unsigned(block)||v[3]!=unsigned(block%2)||v[4]!=unsigned(block/2)||v[5]!=1)return 7;sms.insert(v[0]);
       }
       if(int(sms.size())!=2*clusters){fprintf(stderr,"BAD_SM_COVERAGE %zu expected%d\n",sms.size(),2*clusters);return 7;}
       for(int c=0;c<clusters;c++)for(int it=0;it<rounds;it++){
         auto at=(c*rounds+it)*4;auto a=stamps[at],b=stamps[at+1];
         if(a==0||b<=a||b-a>10000000||stamps[at+2]!=stamps[at+3]||stamps[at+2]!=ids[c*12])return 8;
         if(it&&a<=stamps[at-3])return 8;
       }
       digests.push_back(fnv(values.data(),values.size()*4));trace_digests.push_back(fnv(stamps.data(),stamps.size()*8));
       write_all(trace,stamps.data(),stamps.size()*8);write_all(trace,ids.data(),ids.size()*4);
     }
     fclose(trace);FILE* vf=fopen((stem+"_values.bin").c_str(),"wb");if(!vf)return 9;write_all(vf,values.data(),values.size()*4);fclose(vf);
     printf("{\"sweep\":%d,\"clusters\":%d,\"tiles\":%d,\"rounds\":%d,\"warmups\":%d,\"samples\":%d,\"unique_sms_per_launch\":%d,\"stem\":\"%s\",\"pass\":true,\"digests\":[",sweep,clusters,tiles,rounds,smoke?0:10,smoke?1:10,clusters*2,stem.c_str());
     for(size_t i=0;i<digests.size();i++)printf("%s%llu",i?",":"",(unsigned long long)digests[i]);printf("],\"trace_digests\":[");
     for(size_t i=0;i<trace_digests.size();i++)printf("%s%llu",i?",":"",(unsigned long long)trace_digests[i]);printf("]}\n");fflush(stdout);
   }
 }
 ck(cudaFree(output));ck(cudaFree(times));ck(cudaFree(meta));printf("MMA_GRID_SCALE_ALL_PASS\n");
}
