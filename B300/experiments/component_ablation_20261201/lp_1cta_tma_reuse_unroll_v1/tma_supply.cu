// Runtime resident/TMA mode; identical consumer code for each SS/TS + stage count.
// A and SFA resident; B + SFB arrive through real 2D tensor maps in TMA mode.
#include <cuda.h>
#include <cuda_runtime.h>
#include <cuda_profiler_api.h>
#include <cute/tensor.hpp>
#include <cute/arch/copy_sm90_tma.hpp>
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
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA %s\n",cudaGetErrorString(e));exit(1);}}
static void drv(CUresult e){if(e!=CUDA_SUCCESS){const char* msg=nullptr;cuGetErrorString(e,&msg);fprintf(stderr,"DRIVER %d %s\n",e,msg?msg:"");exit(1);}}
using KC=typename cutlass::gemm::collective::CollectiveBuilder<cutlass::arch::Sm100,cutlass::arch::OpClassBlockScaledTensorOp,
 cutlass::mx_float8_t<cutlass::float_e4m3_t>,Stride<int,_1,int>,16,
 cutlass::mx_float8_t<cutlass::float_e4m3_t>,Stride<int,_1,int>,16,float,Shape<_128,_128,_128>,Shape<_1,_1,_1>,
 cutlass::gemm::collective::StageCount<1>,cutlass::gemm::KernelTmaWarpSpecialized1SmMxf8f6f4Sm100>::CollectiveOp;
using MMA=typename KC::TiledMma;using LA=typename KC::SmemLayoutA;using LB=typename KC::SmemLayoutB;
constexpr int AB=16384, SF=512, SFA_OFF=AB, B_OFF=17408, STAGE_BYTES=17408;
constexpr int BAR_OFF=B_OFF+4*STAGE_BYTES, TB_OFF=BAR_OFF+64;
constexpr int MIN_SMEM=(TB_OFF+4+1023)/1024*1024, MATCHED_SMEM=190464;
static_assert(cosize_v<LA> == AB && cosize_v<LB> == AB);
__host__ __device__ int aval(int m,int k){return 1+((m*3+k/3+k/16)&1);}
__host__ __device__ int bval(int n,int k,int tile,int pattern){return 1+((n/3+k*5+k/16+(pattern?(tile*3+tile/3)*(1+n%3+k%5):0))&1);}
__host__ __device__ unsigned sfval(int tile,int pattern){return 127u+(pattern?((tile+tile/2)&1):0);}
__host__ __device__ unsigned char fp8byte(int x){return x==1?0x38:0x40;}

template<bool TS,int Stages> __global__ __launch_bounds__(512) void tma_supply(
 const __grid_constant__ CUtensorMap map_b,const __grid_constant__ CUtensorMap map_sf,
 float* output,unsigned long long* ticks,unsigned* smids,unsigned long long* descriptors,
 int groups,int pool,int pattern,int use_tma,int reuse){
 extern __shared__ __align__(1024) unsigned char storage[];
 auto full=reinterpret_cast<uint64_t*>(storage+BAR_OFF);
 auto empty=full+4;auto tb=reinterpret_cast<uint32_t*>(storage+TB_OFF);
 int tid=threadIdx.x,warp=tid/32;
 auto a=make_tensor(make_smem_ptr(reinterpret_cast<cutlass::float_e4m3_t*>(storage)),LA{});
 auto b0=make_tensor(make_smem_ptr(reinterpret_cast<cutlass::float_e4m3_t*>(storage+B_OFF)),LB{});
 for(int i=tid;i<128*128;i+=512){
   int row=i%128,k=i/128;a(make_coord(row,k%32),0,k/32,make_coord(0,0))=cutlass::float_e4m3_t(float(aval(row,k)));
   #pragma unroll
   for(int s=0;s<Stages;s++){
     auto b=make_tensor(make_smem_ptr(reinterpret_cast<cutlass::float_e4m3_t*>(storage+B_OFF+s*STAGE_BYTES)),LB{});
     b(make_coord(row,k%32),0,k/32,make_coord(0,0))=cutlass::float_e4m3_t(float(use_tma?0:bval(row,k,s%pool,pattern)));
   }
 }
 if(tid<SF){storage[SFA_OFF+tid]=127;
   #pragma unroll
   for(int s=0;s<Stages;s++)storage[B_OFF+s*STAGE_BYTES+AB+tid]=use_tma?0:sfval(s%pool,pattern);
 }
 if(tid==384){
   #pragma unroll
   for(int s=0;s<Stages;s++){cutlass::arch::ClusterBarrier::init(full+s,1);cutlass::arch::ClusterBarrier::init(empty+s,1);}
   asm volatile("fence.mbarrier_init.release.cluster;":::"memory");
 }
 TMEM::Allocator1Sm alloc;if(warp==12)alloc.allocate(512,tb);__syncthreads();if(warp==12)alloc.release_allocation_lock();
 if(warp<4){
   uint32_t row=*tb+(warp*32u<<16);
   for(int c=0;c<256;c++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0u,row+c);
   for(int c=320;c<352;c++)SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(0x7f7f7f7fu,row+c);
   for(int c=0;c<32;c++){
     uint32_t word=0;
     #pragma unroll
     for(int j=0;j<4;j++)word|=uint32_t(fp8byte(aval(tid,c*4+j)))<<(8*j);
     SM100::TMEM::STORE::SM100_TMEM_STORE_32dp32b1x::copy(word,row+384+c);
   }
   cutlass::arch::fence_view_async_tmem_store();asm volatile("tcgen05.fence::before_thread_sync;":::"memory");
 }
 cutlass::arch::fence_view_async_shared();__syncthreads();asm volatile("tcgen05.fence::after_thread_sync;":::"memory");
 // Producer uses exactly the same full/empty protocol when payload is resident.
 if(warp==13 && elect_one_sync()){
   #pragma unroll 1
   for(int it=0;it<groups;it++){
     int s=it%Stages;
     if(it>=Stages)cutlass::arch::ClusterBarrier::wait(empty+s,((it/Stages)-1)&1);
     if(use_tma){
       int tile=int(blockIdx.x)*pool+it%pool;
       cutlass::arch::ClusterTransactionBarrier::arrive_and_expect_tx(full+s,AB+SF);
       uint64_t hint=static_cast<uint64_t>(TMA::CacheHintSm90::EVICT_NORMAL);
       SM90_TMA_LOAD_2D::copy(&map_b,full+s,hint,storage+B_OFF+s*STAGE_BYTES,0,tile*128);
       SM90_TMA_LOAD_2D::copy(&map_sf,full+s,hint,storage+B_OFF+s*STAGE_BYTES+AB,0,tile*32);
     }else cutlass::arch::ClusterTransactionBarrier::arrive_and_expect_tx(full+s,0);
   }
 }
 if(warp==12){
   MMA mma;auto thr=mma.get_slice(0);auto ta=thr.make_fragment_A(a)(_,_,_,0);auto tv=thr.make_fragment_B(b0)(_,_,_,0);
   auto sfa=make_tensor<typename MMA::FrgTypeSFA>(shape(typename KC::SmemLayoutAtomSFA{}));sfa.data()=*tb+320;
   auto sfb=make_tensor<typename MMA::FrgTypeSFB>(shape(typename KC::SmemLayoutAtomSFB{}));sfb.data()=*tb+336;
   uint64_t da[4],db[4];uint32_t ids[4],fa[4],fb[4];uint32_t dst=*tb,src=*tb+384;
   #pragma unroll
   for(int k=0;k<4;k++){
     auto atom=mma.with(UMMA::ScaleOut::One,sfa(_,_,k),sfb(_,_,k));auto ak=ta(_,_,k);auto bk=tv(_,_,k);
     da[k]=ak(_0{});db[k]=bk(_0{});fa[k]=atom.tsfa_addr_;fb[k]=atom.tsfb_addr_;
     ids[k]=uint32_t(UMMA::make_runtime_instr_desc_block_scaled<>(atom.idesc_,fa[k],fb[k])>>32);
   }
   auto sfa_s=make_tensor(make_smem_ptr(storage+SFA_OFF),Layout<Shape<_32,_16>,Stride<_16,_1>>{});
   auto sfb_s=make_tensor(make_smem_ptr(storage+B_OFF+AB),Layout<Shape<_32,_16>,Stride<_16,_1>>{});
   uint64_t sfa_desc=UMMA::make_umma_desc<UMMA::Major::K>(sfa_s),sfb_desc=UMMA::make_umma_desc<UMMA::Major::K>(sfb_s);
   if(elect_one_sync()){
     unsigned long long start,end;asm volatile("mov.u64 %0,%%clock64;":"=l"(start)::"memory");
     #pragma unroll 1
     for(int it=0;it<groups;it++){
       int s=it%Stages;cutlass::arch::ClusterBarrier::wait(full+s,(it/Stages)&1);
       asm volatile("tcgen05.fence::after_thread_sync;":::"memory");
       uint64_t off=uint64_t(s)*(STAGE_BYTES/16);
       #pragma unroll
       for(int q=0;q<2;q++){
       if(q<reuse){
       uint32_t mdst=dst+q*128;
       SM100::TMEM::UTCCP::SM100_UTCCP_4x32dp128bit_1cta::copy(sfa_desc,dst+320);
       SM100::TMEM::UTCCP::SM100_UTCCP_4x32dp128bit_1cta::copy(sfb_desc+off,dst+336);
       #pragma unroll
       for(int k=0;k<4;k++){
         uint64_t bd=db[k]+off;
         if constexpr(!TS){asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::1.kind::mxf8f6f4.block_scale [%0],%1,%2,%3,[%4],[%5],p;}"
           ::"r"(mdst),"l"(da[k]),"l"(bd),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));}
         else {asm volatile("{.reg .pred p; setp.ne.b32 p,1,0; tcgen05.mma.cta_group::1.kind::mxf8f6f4.block_scale [%0],[%1],%2,%3,[%4],[%5],p;}"
           ::"r"(mdst),"r"(src+k*8),"l"(bd),"r"(ids[k]),"r"(fa[k]),"r"(fb[k]));}
       }
       }} // Both accumulators consume the same B before stage release.
       uint32_t barptr=cast_smem_ptr_to_uint(empty+s);
       asm volatile("tcgen05.commit.cta_group::1.mbarrier::arrive::one.shared::cluster.b64 [%0];"::"r"(barptr):"memory");
     }
     int last=groups-1;cutlass::arch::ClusterBarrier::wait(empty+last%Stages,(last/Stages)&1);
     asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");ticks[blockIdx.x]=end-start;
     unsigned sm;asm volatile("mov.u32 %0,%%smid;":"=r"(sm));smids[blockIdx.x]=sm;
     if(blockIdx.x==0){for(int k=0;k<4;k++){descriptors[5*k]=da[k];descriptors[5*k+1]=db[k];descriptors[5*k+2]=ids[k];descriptors[5*k+3]=fa[k];descriptors[5*k+4]=fb[k];}descriptors[20]=sfa_desc;descriptors[21]=sfb_desc;}
     asm volatile("tcgen05.fence::after_thread_sync; tcgen05.fence::before_thread_sync;":::"memory");
   }
 }
 __syncthreads();
 if(warp<4){
   asm volatile("tcgen05.fence::after_thread_sync;":::"memory");uint32_t row=*tb+(warp*32u<<16);
   for(int q=0;q<2;q++)for(int col=0;col<128;col++){uint32_t v;SM100::TMEM::LOAD::SM100_TMEM_LOAD_32dp32b1x::copy(row+q*128+col,v);cutlass::arch::fence_view_async_tmem_load();output[((blockIdx.x*2+q)*128+tid)*128+col]=__uint_as_float(v);}
   asm volatile("tcgen05.fence::before_thread_sync;":::"memory");
 }
 __syncthreads();if(warp==12)alloc.free(*tb,512);
}

struct Source{
 int grid,pool,pattern;unsigned char *b,*sf;alignas(64) CUtensorMap mb,ms;
 Source(int g,int p,int pat):grid(g),pool(p),pattern(pat){
   size_t tiles=size_t(grid)*pool;std::vector<unsigned char> hb(tiles*AB),hs(tiles*SF*2);
   for(size_t tile=0;tile<tiles;tile++){
     int local=int(tile)%pool;for(int n=0;n<128;n++)for(int k=0;k<128;k++)hb[tile*AB+n*128+k]=fp8byte(bval(n,k,local,pattern));
     std::fill(hs.begin()+tile*SF*2,hs.begin()+(tile+1)*SF*2,(unsigned char)sfval(local,pattern));
   }
   ck(cudaMalloc(&b,hb.size()));ck(cudaMalloc(&sf,hs.size()));ck(cudaMemcpy(b,hb.data(),hb.size(),cudaMemcpyHostToDevice));ck(cudaMemcpy(sf,hs.data(),hs.size(),cudaMemcpyHostToDevice));
   uint64_t dims_b[2]={128,tiles*128},strides_b[1]={128},dims_s[2]={32,tiles*32},strides_s[1]={32};
   uint32_t box_b[2]={128,128},box_s[2]={32,16},elem[2]={1,1};
   drv(cuTensorMapEncodeTiled(&mb,CU_TENSOR_MAP_DATA_TYPE_UINT8,2,b,dims_b,strides_b,box_b,elem,CU_TENSOR_MAP_INTERLEAVE_NONE,CU_TENSOR_MAP_SWIZZLE_128B,CU_TENSOR_MAP_L2_PROMOTION_NONE,CU_TENSOR_MAP_FLOAT_OOB_FILL_NONE));
   drv(cuTensorMapEncodeTiled(&ms,CU_TENSOR_MAP_DATA_TYPE_UINT8,2,sf,dims_s,strides_s,box_s,elem,CU_TENSOR_MAP_INTERLEAVE_NONE,CU_TENSOR_MAP_SWIZZLE_NONE,CU_TENSOR_MAP_L2_PROMOTION_NONE,CU_TENSOR_MAP_FLOAT_OOB_FILL_NONE));
 }
 ~Source(){ck(cudaFree(b));ck(cudaFree(sf));}
};

template<bool TS,int Stages> void run(Source& src,int groups,int use_tma,int reuse,bool profile){
 int grid=src.grid;float* output;unsigned long long *ticks,*descs;unsigned* ids;
 ck(cudaMalloc(&output,size_t(grid)*2*128*128*4));ck(cudaMalloc(&ticks,grid*8));ck(cudaMalloc(&ids,grid*4));ck(cudaMalloc(&descs,22*8));
 ck(cudaFuncSetAttribute(tma_supply<TS,Stages>,cudaFuncAttributeMaxDynamicSharedMemorySize,MATCHED_SMEM));
 std::vector<float> values(size_t(grid)*2*128*128),expected(128*128);std::vector<unsigned long long> clocks(grid),desc(22);std::vector<unsigned> smids(grid);
 int period=src.pattern?(use_tma?src.pool:Stages):1;
 for(int m=0;m<128;m++)for(int n=0;n<128;n++){
   int total=0;
   for(int j=0;j<period;j++){
     int tile=j%src.pool,dot=0;for(int k=0;k<128;k++)dot+=aval(m,k)*bval(n,k,tile,src.pattern);
     int count=groups/period+(j<groups%period);total+=dot*count*(1<<(sfval(tile,src.pattern)-127));
   }expected[m*128+n]=float(total);
 }
 int samples=profile?1:2;
 for(int rep=0;rep<10+samples;rep++){
   if(profile&&rep==10)ck(cudaProfilerStart());
   tma_supply<TS,Stages><<<grid,512,MATCHED_SMEM>>>(src.mb,src.ms,output,ticks,ids,descs,groups,src.pool,src.pattern,use_tma,reuse);
   ck(cudaGetLastError());ck(cudaDeviceSynchronize());if(profile&&rep==10)ck(cudaProfilerStop());
   ck(cudaMemcpy(values.data(),output,values.size()*4,cudaMemcpyDeviceToHost));
   for(size_t i=0;i<values.size();i++)if(values[i]!=(((i/(128*128))%2<reuse)?expected[i%(128*128)]:0.0f)){fprintf(stderr,"MISMATCH ts=%d stages=%d tma=%d groups=%d pool=%d pattern=%d rep=%d i=%zu got=%g expected=%g\n",TS,Stages,use_tma,groups,src.pool,src.pattern,rep,i,values[i],expected[i%(128*128)]);exit(2);}
   if(rep>=10){
     ck(cudaMemcpy(clocks.data(),ticks,grid*8,cudaMemcpyDeviceToHost));ck(cudaMemcpy(smids.data(),ids,grid*4,cudaMemcpyDeviceToHost));ck(cudaMemcpy(desc.data(),descs,22*8,cudaMemcpyDeviceToHost));std::set<unsigned> unique(smids.begin(),smids.end());
     printf("{\"reuse\":%d,\"ts\":%d,\"stages\":%d,\"tma\":%d,\"grid\":%d,\"threads\":512,\"smem\":%d,\"groups\":%d,\"pool\":%d,\"pattern\":%d,\"sample\":%d,\"warmup\":10,\"output_exact\":true,\"unique_sms\":%zu,\"source_bytes\":%llu,\"cycles\":[",reuse,TS,Stages,use_tma,grid,MATCHED_SMEM,groups,src.pool,src.pattern,rep-10,unique.size(),(unsigned long long)grid*src.pool*(AB+2*SF));
     for(int i=0;i<grid;i++)printf("%s%llu",i?",":"",clocks[i]);printf("],\"smids\":[");for(int i=0;i<grid;i++)printf("%s%u",i?",":"",smids[i]);printf("],\"descriptors\":[");for(int i=0;i<22;i++)printf("%s%llu",i?",":"",desc[i]);printf("]}\n");fflush(stdout);
   }
 }
 ck(cudaFree(output));ck(cudaFree(ticks));ck(cudaFree(ids));ck(cudaFree(descs));
}
void dispatch(Source& s,int ts,int stages,int groups,int mode,int reuse,bool profile){
 #define GO(N) if(stages==N){if(ts)run<true,N>(s,groups,mode,reuse,profile);else run<false,N>(s,groups,mode,reuse,profile);return;}
 GO(1) GO(2) GO(4)
 #undef GO
 exit(4);
}
int main(int argc,char** argv){
 if(argc==2&&!strcmp(argv[1],"--describe")){printf("MIN_SMEM=%d MATCHED_SMEM=%d B_OFF=%d STAGE_BYTES=%d BAR_OFF=%d\n",MIN_SMEM,MATCHED_SMEM,B_OFF,STAGE_BYTES,BAR_OFF);print(LA{});printf("\n");print(LB{});printf("\n");return 0;}
 cudaDeviceProp prop;ck(cudaGetDeviceProperties(&prop,0));if(prop.major!=10||prop.minor!=3||prop.multiProcessorCount!=148)return 5;
 if(argc==2&&!strcmp(argv[1],"--smoke")){
   for(int grid:{1,148})for(int pool:{1,8})for(int pat:{0,1}){Source src(grid,pool,pat);for(int ts:{0,1})for(int stages:{1,2,4})for(int mode:{0,1})for(int reuse:{1,2})dispatch(src,ts,stages,19,mode,reuse,false);}return 0;
 }
 if(argc==2&&!strcmp(argv[1],"--matrix")){
   for(int grid:{1,148})for(int pool:{1,8,64,256}){Source src(grid,pool,0);for(int ts:{0,1})for(int stages:{1,2,4})for(int mode:{0,1}){if(!mode&&pool!=1)continue;for(int reuse:{1,2})for(int groups:{256,1024,4096})dispatch(src,ts,stages,groups,mode,reuse,false);}}return 0;
 }
 if(argc!=10){fprintf(stderr,"Usage: ts stages grid groups pool pattern tma reuse profile\n");return 3;}
 int ts=atoi(argv[1]),stages=atoi(argv[2]),grid=atoi(argv[3]),groups=atoi(argv[4]),pool=atoi(argv[5]),pat=atoi(argv[6]),mode=atoi(argv[7]),reuse=atoi(argv[8]),profile=atoi(argv[9]);
 if((ts!=0&&ts!=1)||(stages!=1&&stages!=2&&stages!=4)||(grid!=1&&grid!=148)||groups<1||groups>8192||(pool!=1&&pool!=8&&pool!=64&&pool!=256)||(pat!=0&&pat!=1)||(mode!=0&&mode!=1)||(reuse!=1&&reuse!=2)||(profile!=0&&profile!=1))return 4;
 Source src(grid,pool,pat);dispatch(src,ts,stages,groups,mode,reuse,profile);return 0;
}
