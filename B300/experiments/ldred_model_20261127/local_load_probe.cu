// Independent local-memory result dependency chain. No FA timing input.
// Explicit PTX local storage and volatile asm keep dependent LDL instructions.
// Default / last-use / L2-only are separately audited calibration domains.
#include <cuda_runtime.h>
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <vector>
#include <cstdint>
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"CUDA %s\n",cudaGetErrorString(e));exit(1);}}

template<int CACHE> __global__ void local_load_probe(uint64_t* output,uint64_t* spans,
 unsigned* bases,unsigned* sums,int iterations,int slots,unsigned active_warps,unsigned seed){
 int warp=threadIdx.x/32;
 if(!(active_warps&(1u<<warp)))return;
 unsigned base;
 asm volatile(".local .align 8 .b8 chain[512];\n mov.u32 %0,chain;":"=r"(base));
 for(int j=0;j<slots;j++){
   unsigned next=base+((j+1)%slots)*8;
   uint64_t value=uint64_t(next)|(uint64_t(seed+threadIdx.x+j)<<32);
   unsigned address=base+j*8;
   asm volatile("st.local.u64 [%0],%1;"::"r"(address),"l"(value):"memory");
 }
 __syncwarp();
 // Native spills address the same stack offset in all lanes. Preserve that
 // coalescing pattern; only the high-word checksum payload is lane-specific.
 unsigned initial=0;
 uint64_t current=base+initial*8;
 unsigned checksum=0;
 uint64_t begin;asm volatile("mov.u64 %0,%%clock64;":"=l"(begin)::"memory");
 #pragma unroll 1
 for(int it=0;it<iterations;it++){
   #pragma unroll
   for(int j=0;j<64;j++){
     if constexpr(CACHE==0)asm volatile("ld.local.u64 %0,[%1];":"=l"(current):"r"(unsigned(current)):"memory");
     if constexpr(CACHE==1)asm volatile("ld.local.lu.u64 %0,[%1];":"=l"(current):"r"(unsigned(current)):"memory");
     if constexpr(CACHE==2)asm volatile("ld.local.cg.u64 %0,[%1];":"=l"(current):"r"(unsigned(current)):"memory");
     // Keep both loaded words live at every step. This one-instruction sum
     // is explicitly included in the audited dependency-chain cost.
     asm volatile("add.u32 %0,%0,%1;":"+r"(checksum):"r"(unsigned(current>>32)));
   }
 }
 // Final data consumption precedes the end clock in PTX. The slope is taken
 // across lengths, so a constant final completion/clock cost is not a latency.
 asm volatile("st.global.u64 [%0],%1;"::"l"(output+threadIdx.x),"l"(current):"memory");
 uint64_t end;asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
 spans[threadIdx.x]=end-begin;bases[threadIdx.x]=base;sums[threadIdx.x]=checksum;
}

template<int CACHE> void run(uint64_t* out,uint64_t* cyc,unsigned* bases,unsigned* sums,int sweep){
 constexpr unsigned seed=0x45670000;
 ck(cudaFuncSetAttribute(local_load_probe<CACHE>,cudaFuncAttributeMaxDynamicSharedMemorySize,179632));
 cudaFuncAttributes a{};ck(cudaFuncGetAttributes(&a,local_load_probe<CACHE>));
 fprintf(stderr,"CACHE=%d REGS=%d LOCAL=%zu SHARED=%zu\n",CACHE,a.numRegs,a.localSizeBytes,a.sharedSizeBytes);
 std::vector<unsigned> masks={1u<<13,15u,255u};if(sweep)std::reverse(masks.begin(),masks.end());
 for(unsigned mask:masks)for(int slots:{2,8,16,64})for(int n:{32,128,512}){
   std::vector<uint64_t> samples;
   for(int rep=0;rep<20;rep++){
     ck(cudaMemset(out,0,512*8));ck(cudaMemset(cyc,0,512*8));ck(cudaMemset(bases,0,512*4));ck(cudaMemset(sums,0,512*4));
     local_load_probe<CACHE><<<1,512,179632>>>(out,cyc,bases,sums,n,slots,mask,seed);
     ck(cudaGetLastError());ck(cudaDeviceSynchronize());
     std::vector<uint64_t> got(512),time(512);std::vector<unsigned> base(512),sum(512);
     ck(cudaMemcpy(got.data(),out,512*8,cudaMemcpyDeviceToHost));
     ck(cudaMemcpy(time.data(),cyc,512*8,cudaMemcpyDeviceToHost));
     ck(cudaMemcpy(base.data(),bases,512*4,cudaMemcpyDeviceToHost));
     ck(cudaMemcpy(sum.data(),sums,512*4,cudaMemcpyDeviceToHost));
     uint64_t elapsed=0;
     for(int t=0;t<512;t++){
       bool active=mask&(1u<<(t/32));unsigned initial=0;
       unsigned last=(initial+64*n-1)%slots;
       uint64_t expected=active?uint64_t(base[t]+((last+1)%slots)*8)|(uint64_t(seed+t+last)<<32):0;
       unsigned expected_sum=active?unsigned(uint64_t(seed+t)*64*n+uint64_t(slots-1)*slots/2*(64*n/slots)):0;
       if(sum[t]!=expected_sum){fprintf(stderr,"BAD CHECKSUM cache=%d t=%d got=%u expected=%u\n",CACHE,t,sum[t],expected_sum);exit(3);}
       if(got[t]!=expected||(!active&&(time[t]||base[t]))||(active&&(!time[t]||time[t]>1000000000ull))){fprintf(stderr,"BAD cache=%d t=%d n=%d slots=%d got=%llx expected=%llx time=%llu\n",CACHE,t,n,slots,(unsigned long long)got[t],(unsigned long long)expected,(unsigned long long)time[t]);exit(2);}
       elapsed=std::max(elapsed,time[t]);
     }
     if(rep>=10)samples.push_back(elapsed);
   }
   auto sorted=samples;std::sort(sorted.begin(),sorted.end());
   printf("{\"sweep\":%d,\"cache\":%d,\"mask\":%u,\"slots\":%d,\"iterations\":%d,\"loads_per_iteration\":64,\"min\":%llu,\"median\":%.1f,\"samples\":[",sweep,CACHE,mask,slots,n,(unsigned long long)sorted[0],(sorted[4]+sorted[5])/2.0);
   for(int j=0;j<10;j++)printf("%s%llu",j?",":"",(unsigned long long)samples[j]);printf("]}\n");fflush(stdout);
 }
}
int main(int argc,char** argv){uint64_t *out,*cyc;unsigned *bases,*sums;ck(cudaMalloc(&out,512*8));ck(cudaMalloc(&cyc,512*8));ck(cudaMalloc(&bases,512*4));ck(cudaMalloc(&sums,512*4));
 // Keep the alternate spellings available for static inspection. ptxas made
 // their native code identical, so the default run measures only CACHE=0.
 run<0>(out,cyc,bases,sums,0);
 if(argc>1){run<1>(out,cyc,bases,sums,0);run<2>(out,cyc,bases,sums,0);run<2>(out,cyc,bases,sums,1);run<1>(out,cyc,bases,sums,1);}
 run<0>(out,cyc,bases,sums,1);
 ck(cudaFree(out));ck(cudaFree(cyc));ck(cudaFree(bases));ck(cudaFree(sums));}
