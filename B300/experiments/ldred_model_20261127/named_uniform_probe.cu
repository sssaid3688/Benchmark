// Same-SM last-arrival named-barrier release. No whole-FA timing input.
#include <cuda_runtime.h>
#include <cuda.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA %s\n",cudaGetErrorString(e));exit(1);}}
#ifdef NAMED_UNIFORM_DRIVER
static CUfunction native_kernel;
static void dck(CUresult e){if(e!=CUDA_SUCCESS){const char* s=nullptr;cuGetErrorString(e,&s);fprintf(stderr,"%s\n",s);exit(6);}}
#endif
__global__ void named_uniform(uint64_t* times,uint32_t* checks,int rounds,int warps,int leader,int delay,int gate,unsigned mult){
 __shared__ volatile uint32_t values[16];
 int warp=threadIdx.x/32,lane=threadIdx.x%32;
 uint32_t count=warps*32,total=0;
 int uniform_gate=__all_sync(0xffffffff,gate!=0);
 #pragma unroll 1
 for(int it=0;it<rounds;it++){
   if(threadIdx.x<16)values[threadIdx.x]=0;
   __syncthreads();
   if(warp<warps){
     if(warp==leader){
       uint64_t a,b;asm volatile("mov.u64 %0,%%clock64;":"=l"(a)::"memory");
       do{asm volatile("mov.u64 %0,%%clock64;":"=l"(b)::"memory");}while(b-a<uint32_t(delay));
     }
     if(lane==0)values[warp]=it+1;
     uint64_t before,after;
     asm volatile("mov.u64 %0,%%clock64;":"=l"(before)::"memory");
     asm volatile("bar.sync 3,%0;"::"r"(count):"memory");
     if(uniform_gate){
       asm volatile("mov.u64 %0,%%clock64;":"=l"(after)::"memory");
       #pragma unroll
       for(int j=0;j<32;j++)asm volatile("mad.lo.u32 %0,%0,%1,1;":"+r"(total):"r"(mult));
     }else{
       asm volatile("not.b32 %0,%0;":"+r"(total));
       asm volatile("mov.u64 %0,%%clock64;":"=l"(after)::"memory");
       #pragma unroll
       for(int j=0;j<48;j++)asm volatile("mad.lo.u32 %0,%0,%1,2;":"+r"(total):"r"(mult));
     }
     total+=values[(warp+1)%warps];
     if(lane==0){times[(it*8+warp)*2]=before;times[(it*8+warp)*2+1]=after;}
   }
   __syncthreads();
 }
 checks[threadIdx.x]=total;
}
int main(int argc,char** argv){
 bool allow_early=true;
 int rounds=128;uint64_t* times;uint32_t* checks;
 int occupancy_padding;
 ck(cudaMalloc(&times,rounds*8*2*8));ck(cudaMalloc(&checks,512*4));
 #ifdef NAMED_UNIFORM_DRIVER
 if(argc<2||argc>3)return 7;CUmodule module;dck(cuModuleLoad(&module,argv[1]));
 dck(cuModuleGetFunction(&native_kernel,module,"_Z13named_uniformPmPjiiiiij"));
 int static_bytes,regs;dck(cuFuncGetAttribute(&static_bytes,CU_FUNC_ATTRIBUTE_SHARED_SIZE_BYTES,native_kernel));
 dck(cuFuncGetAttribute(&regs,CU_FUNC_ATTRIBUTE_NUM_REGS,native_kernel));occupancy_padding=179632-static_bytes;
 if(occupancy_padding<0)return 8;
 dck(cuFuncSetAttribute(native_kernel,CU_FUNC_ATTRIBUTE_MAX_DYNAMIC_SHARED_SIZE_BYTES,occupancy_padding));
 fprintf(stderr,"STATIC_SHARED=%d DYNAMIC_SHARED=%d REGISTERS=%d\n",static_bytes,occupancy_padding,regs);
#else
 cudaFuncAttributes fn{};ck(cudaFuncGetAttributes(&fn,named_uniform));occupancy_padding=179632-int(fn.sharedSizeBytes);
 ck(cudaFuncSetAttribute(named_uniform,cudaFuncAttributeMaxDynamicSharedMemorySize,occupancy_padding));
#endif
 for(int warps:{1,4,8})for(int which:{0,1}){
   if(warps==1&&which==1)continue;
   int leader=which?warps-1:0;
   for(int delay:{512,2048,8192})for(int gate:{1,0}){
     if(argc==3&&gate!=atoi(argv[2]))continue;
     std::vector<uint64_t> local,gaps;std::vector<int64_t> first,last;int early=0;
     for(int rep=0;rep<20;rep++){
       #ifdef NAMED_UNIFORM_DRIVER
       unsigned mult=1664525u;
       void* args[]={&times,&checks,&rounds,&warps,&leader,&delay,&gate,&mult};
       dck(cuLaunchKernel(native_kernel,1,1,1,512,1,1,occupancy_padding,nullptr,args,nullptr));
#else
       named_uniform<<<1,512,occupancy_padding>>>(times,checks,rounds,warps,leader,delay,gate,1664525u);
#endif
       ck(cudaGetLastError());ck(cudaDeviceSynchronize());
       std::vector<uint64_t> t(rounds*8*2);std::vector<uint32_t> c(512);
       ck(cudaMemcpy(t.data(),times,t.size()*8,cudaMemcpyDeviceToHost));
       ck(cudaMemcpy(c.data(),checks,c.size()*4,cudaMemcpyDeviceToHost));
       uint32_t golden=0;
       for(int it=1;it<=rounds;it++){
         if(!gate)golden=~golden;
         for(int j=0;j<(gate?32:48);j++)golden=golden*1664525u+(gate?1u:2u);
         golden+=it;
       }
       for(int i=0;i<512;i++)if(c[i]!=(i<warps*32?golden:0)){
         fprintf(stderr,"BAD DATA warp%d leader%d delay%d thread%d got%u\n",warps,leader,delay,i,c[i]);return 2;
       }
       for(int i=0;i<rounds;i++){
         uint64_t start=t[(i*8+leader)*2],leader_end=t[(i*8+leader)*2+1],lo=~uint64_t(0),hi=0,previous=0;
         for(int w=0;w<warps;w++){
           uint64_t a=t[(i*8+w)*2],b=t[(i*8+w)*2+1];
           if(!a||b<=a||(!allow_early&&b<=start)){fprintf(stderr,"BAD CLOCK\n");return 3;}
           if(b<=start)early++;
           if(w!=leader)previous=std::max(previous,a);
           lo=std::min(lo,b);hi=std::max(hi,b);
         }
         if(warps>1&&previous+128>=start){fprintf(stderr,"LEADER NOT DELAYED ENOUGH\n");return 4;}
         if(rep>=10&&i>=10){local.push_back(leader_end-start);first.push_back(int64_t(lo)-int64_t(start));last.push_back(int64_t(hi)-int64_t(start));if(warps>1)gaps.push_back(start-previous);}
       }
     }
     auto emit=[](const char* name,auto& v){std::sort(v.begin(),v.end());printf(",\"%s\":{\"min\":%lld,\"median\":%lld,\"p90\":%lld}",name,(long long)v[0],(long long)v[v.size()/2],(long long)v[v.size()*9/10]);};
     printf("{\"warps\":%d,\"leader\":%d,\"delay\":%d,\"gate\":%d,\"samples\":%zu,\"prearrival_end_count\":%d",warps,leader,delay,gate,local.size(),early);
     emit("leader_span",local);emit("first_release",first);emit("last_release",last);if(!gaps.empty())emit("arrival_gap",gaps);printf("}\n");fflush(stdout);
   }
 }
 ck(cudaFree(times));ck(cudaFree(checks));
}
