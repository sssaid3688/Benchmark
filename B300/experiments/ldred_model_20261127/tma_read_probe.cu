// Independent 4D 2-CTA TMA operand-read probe; all copied bytes checked.
// Clock placement/control is audited after compilation, before latency use.
#include <cuda.h>
#include <cuda_runtime.h>
#include <cooperative_groups.h>
#include <cute/tensor.hpp>
#include <cute/arch/copy_sm100_tma.hpp>
#include <cutlass/arch/barrier.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <vector>
using namespace cute;
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA %s\n",cudaGetErrorString(e));exit(1);}}
static void dc(CUresult e){if(e!=CUDA_SUCCESS){const char* s=nullptr;cuGetErrorString(e,&s);fprintf(stderr,"DRIVER %s\n",s?s:"unknown");exit(1);}}

template<int BYTES,bool MULTICAST>
__global__ void tma_read_probe(const __grid_constant__ CUtensorMap descriptor,
 unsigned char* output,unsigned long long* stamps,unsigned* phases,int rounds){
 constexpr int TOTAL=MULTICAST?2*BYTES:BYTES;
 __shared__ __align__(128) unsigned char data[TOTAL];
 __shared__ __align__(16) uint64_t barrier;
 auto cluster=cooperative_groups::this_cluster();
 int rank=cluster.block_rank(),warp=threadIdx.x/32;
 if(threadIdx.x==0)cutlass::arch::ClusterTransactionBarrier::init(&barrier,1);
 cutlass::arch::fence_barrier_init();
 cluster.sync();
 #pragma unroll 1
 for(int it=0;it<rounds;it++){
   if(rank==0 && threadIdx.x==0)
     cutlass::arch::ClusterTransactionBarrier::arrive_and_expect_tx(&barrier,MULTICAST?4*BYTES:2*BYTES);
   cluster.sync();
   if(warp==13 && elect_one_sync()){
     unsigned long long begin;
     asm volatile("mov.u64 %0,%%clock64;":"=l"(begin)::"memory");
     if constexpr(MULTICAST)
       SM100_TMA_2SM_LOAD_MULTICAST_4D::copy(&descriptor,&barrier,3,Sm100MemDescDefault,data+rank*BYTES,0,0,rank,it);
     else
       SM100_TMA_2SM_LOAD_4D::copy(&descriptor,&barrier,Sm100MemDescDefault,data,0,0,rank,it);
     unsigned long long end;
     asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
     stamps[(it*2+rank)*2]=begin;stamps[(it*2+rank)*2+1]=end;
   }
   if(rank==0 && warp==13)cutlass::arch::ClusterTransactionBarrier::wait(&barrier,it&1);
   cluster.sync();
   if(rank==0 && threadIdx.x==0){
     bool old_done=cutlass::arch::ClusterBarrier::test_wait(&barrier,it&1,1);
     bool next_done=cutlass::arch::ClusterBarrier::test_wait(&barrier,(it&1)^1,1);
     phases[it]=(old_done?1u:0u)|(next_done?2u:0u);
   }
   for(int j=threadIdx.x;j<TOTAL;j+=blockDim.x)output[(it*2+rank)*TOTAL+j]=data[j];
   cluster.sync();
 }
}

template<int BYTES,bool MULTICAST>void run(bool smoke,int sweep){
 constexpr int ROUNDS=128,TOTAL=MULTICAST?2*BYTES:BYTES;
 std::vector<unsigned char> input(2*ROUNDS*BYTES);
 for(size_t i=0;i<input.size();i++)input[i]=unsigned((i*37u)^(i>>7)^(i>>13)^0xa7u)&255u;
 unsigned char *source,*output;unsigned long long* stamps;unsigned* phases;
 ck(cudaMalloc(&source,input.size()));ck(cudaMalloc(&output,2*ROUNDS*TOTAL));ck(cudaMalloc(&stamps,ROUNDS*4*8));ck(cudaMalloc(&phases,ROUNDS*4));
 ck(cudaMemcpy(source,input.data(),input.size(),cudaMemcpyHostToDevice));
 CUtensorMap map{};uint64_t dims[4]={128,BYTES/128,2,ROUNDS};uint64_t strides[3]={128,BYTES,2*BYTES};
 uint32_t box[4]={128,BYTES/128,1,1},step[4]={1,1,1,1};
 dc(cuTensorMapEncodeTiled(&map,CU_TENSOR_MAP_DATA_TYPE_UINT8,4,source,dims,strides,box,step,
    CU_TENSOR_MAP_INTERLEAVE_NONE,CU_TENSOR_MAP_SWIZZLE_NONE,CU_TENSOR_MAP_L2_PROMOTION_NONE,CU_TENSOR_MAP_FLOAT_OOB_FILL_NONE));
 cudaFuncAttributes fn{};ck(cudaFuncGetAttributes(&fn,tma_read_probe<BYTES,MULTICAST>));
 int padding=179632-int(fn.sharedSizeBytes);if(padding<0)exit(3);
 ck(cudaFuncSetAttribute(tma_read_probe<BYTES,MULTICAST>,cudaFuncAttributeMaxDynamicSharedMemorySize,padding));
 cudaLaunchConfig_t conf{};conf.gridDim=dim3(2);conf.blockDim=dim3(512);conf.dynamicSmemBytes=padding;
 cudaLaunchAttribute attr{};attr.id=cudaLaunchAttributeClusterDimension;attr.val.clusterDim={2,1,1};conf.attrs=&attr;conf.numAttrs=1;
 fprintf(stderr,"CONFIG bytes=%d multicast=%d smoke=%d regs=%d static=%zu dynamic=%d\n",BYTES,int(MULTICAST),int(smoke),fn.numRegs,fn.sharedSizeBytes,padding);fflush(stderr);
 int rounds=smoke?4:ROUNDS;std::vector<unsigned long long> samples[2];
 for(int rep=0;rep<(smoke?1:20);rep++){
   ck(cudaMemset(output,0xcd,2*ROUNDS*TOTAL));ck(cudaMemset(stamps,0,ROUNDS*4*8));ck(cudaMemset(phases,0xff,ROUNDS*4));
   ck(cudaLaunchKernelEx(&conf,tma_read_probe<BYTES,MULTICAST>,map,output,stamps,phases,rounds));
   ck(cudaDeviceSynchronize());
   std::vector<unsigned char> got(2*rounds*TOTAL);std::vector<unsigned long long> times(rounds*4);std::vector<unsigned> ps(rounds);
   ck(cudaMemcpy(got.data(),output,got.size(),cudaMemcpyDeviceToHost));ck(cudaMemcpy(times.data(),stamps,times.size()*8,cudaMemcpyDeviceToHost));ck(cudaMemcpy(ps.data(),phases,ps.size()*4,cudaMemcpyDeviceToHost));
   for(int it=0;it<rounds;it++){
     if(ps[it]!=1){fprintf(stderr,"BAD PHASE it=%d state=%u\n",it,ps[it]);exit(4);}
     for(int rank=0;rank<2;rank++){
       for(int j=0;j<TOTAL;j++){
         unsigned char expected=input[(it*2+(MULTICAST?j/BYTES:rank))*BYTES+j%BYTES];
         if(got[(it*2+rank)*TOTAL+j]!=expected){fprintf(stderr,"BAD DATA bytes=%d mc=%d it=%d rank=%d at=%d got=%u expected=%u\n",BYTES,int(MULTICAST),it,rank,j,got[(it*2+rank)*TOTAL+j],expected);exit(5);}
       }
       auto begin=times[(it*2+rank)*2],end=times[(it*2+rank)*2+1];
       if(!begin||end<=begin||end-begin>1000000){fprintf(stderr,"BAD CLOCK\n");exit(6);}
       if(smoke||(rep>=10&&it>=10))samples[rank].push_back(end-begin);
     }
   }
 }
 for(int rank=0;rank<2;rank++){
   auto sorted=samples[rank];std::sort(sorted.begin(),sorted.end());
   printf("{\"sweep\":%d,\"bytes\":%d,\"multicast\":%d,\"smoke\":%d,\"rank\":%d,\"samples\":%zu,\"min\":%llu,\"median\":%llu,\"p90\":%llu,\"max\":%llu,\"counts\":{",sweep,BYTES,int(MULTICAST),int(smoke),rank,sorted.size(),sorted.front(),sorted[sorted.size()/2],sorted[sorted.size()*9/10],sorted.back());
   bool first=true;for(size_t i=0;i<sorted.size();){size_t j=i+1;while(j<sorted.size()&&sorted[j]==sorted[i])j++;printf("%s\"%llu\":%zu",first?"":",",sorted[i],j-i);first=false;i=j;}printf("}}\n");fflush(stdout);
 }
 ck(cudaFree(source));ck(cudaFree(output));ck(cudaFree(stamps));ck(cudaFree(phases));
}
int main(int argc,char** argv){bool smoke=argc>1 && !strcmp(argv[1],"smoke");
 run<256,false>(smoke,0);run<8192,false>(smoke,0);run<256,true>(smoke,0);
 if(!smoke){run<256,true>(false,1);run<8192,false>(false,1);run<256,false>(false,1);}}
