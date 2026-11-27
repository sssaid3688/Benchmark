// Same-SM last-arrival named-barrier release. No whole-FA timing input.
#include <cuda_runtime.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <vector>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA %s\n",cudaGetErrorString(e));exit(1);}}
__global__ void named_branch(uint64_t* times,uint32_t* checks,int rounds,int warps,int leader,int delay){
 __shared__ volatile uint32_t values[16];
 int warp=threadIdx.x/32,lane=threadIdx.x%32;
 uint32_t count=warps*32,total=0;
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
     if(delay>0){
       asm volatile("mov.u64 %0,%%clock64;":"=l"(after)::"memory");
       #pragma unroll
       for(int j=0;j<32;j++)asm volatile("add.u32 %0,%0,1;":"+r"(total));
     }else{
       asm volatile("bar.warp.sync 0xffffffff;":::"memory");
       asm volatile("mov.u64 %0,%%clock64;":"=l"(after)::"memory");
       #pragma unroll
       for(int j=0;j<32;j++)asm volatile("add.u32 %0,%0,2;":"+r"(total));
     }
     total+=values[(warp+1)%warps];
     if(lane==0){times[(it*8+warp)*2]=before;times[(it*8+warp)*2+1]=after;}
   }
   __syncthreads();
 }
 checks[threadIdx.x]=total;
}
int main(int argc,char** argv){
 bool allow_early=argc==2;
 constexpr int rounds=128;uint64_t* times;uint32_t* checks;
 ck(cudaMalloc(&times,rounds*8*2*8));ck(cudaMalloc(&checks,512*4));
 ck(cudaFuncSetAttribute(named_branch,cudaFuncAttributeMaxDynamicSharedMemorySize,179568));
 for(int warps:{1,4,8})for(int which:{0,1}){
   if(warps==1&&which==1)continue;
   int leader=which?warps-1:0;
   for(int delay:{512,2048,8192}){
     std::vector<uint64_t> local,gaps;std::vector<int64_t> first,last;int early=0;
     for(int rep=0;rep<20;rep++){
       named_branch<<<1,512,179568>>>(times,checks,rounds,warps,leader,delay);
       ck(cudaGetLastError());ck(cudaDeviceSynchronize());
       std::vector<uint64_t> t(rounds*8*2);std::vector<uint32_t> c(512);
       ck(cudaMemcpy(t.data(),times,t.size()*8,cudaMemcpyDeviceToHost));
       ck(cudaMemcpy(c.data(),checks,c.size()*4,cudaMemcpyDeviceToHost));
       for(int i=0;i<512;i++)if(c[i]!=(i<warps*32?rounds*(rounds+1)/2+32*rounds:0)){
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
     printf("{\"warps\":%d,\"leader\":%d,\"delay\":%d,\"samples\":%zu,\"prearrival_end_count\":%d",warps,leader,delay,local.size(),early);
     emit("leader_span",local);emit("first_release",first);emit("last_release",last);if(!gaps.empty())emit("arrival_gap",gaps);printf("}\n");fflush(stdout);
   }
 }
 ck(cudaFree(times));ck(cudaFree(checks));
}
