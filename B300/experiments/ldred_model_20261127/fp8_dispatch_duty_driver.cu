// FP8 conversion resource overlap. Same binary and runtime group mask.
// Packed CVT output bits feed the next conversion without integer feedback.
// All target instruction counts must survive native-code audit.
// EX2:64 ops/loop; packed FMA and MAX3:128 ops/loop, equal isolated service.
#include <cuda_runtime.h>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <string>
#include <vector>
#ifdef PORT_DRIVER
#include <cuda.h>
static CUmodule module;
static void dk(CUresult e){if(e!=CUDA_SUCCESS){const char* s;cuGetErrorString(e,&s);fprintf(stderr,"Driver: %s\n",s);exit(1);}}
#endif
static void ck(cudaError_t e){if(e!=cudaSuccess){fprintf(stderr,"%s\n",cudaGetErrorString(e));exit(1);}}
union Bits{uint64_t u;float2 f;};
static uint8_t encode(float f){
 unsigned sign=std::signbit(f)?128:0,code=0;double best=1e300,a=std::fabs(double(f));
 for(unsigned c=0;c<127;c++){unsigned e=c>>3,m=c&7;
  double v=e?std::ldexp(1.0+m/8.0,int(e)-7):std::ldexp(double(m),-9),d=std::fabs(v-a);
  if(d<best||(d==best&&!(c&1))){best=d;code=c;}}
 return uint8_t(sign|code);
}

template<int O> __device__ __forceinline__ uint64_t step(uint64_t bits,float mul,float add,float ma,float mb){
 Bits a{bits},b=a;
 if constexpr(O==0)asm volatile("{.reg .f32 n;neg.f32 n,%1;ex2.approx.ftz.f32 %0,n;}" :"=f"(b.f.x):"f"(a.f.x));
 if constexpr(O==1){Bits m,d;m.f=make_float2(mul,mul);d.f=make_float2(add,add);
  asm volatile("fma.rn.ftz.f32x2 %0,%1,%2,%3;":"=l"(b.u):"l"(a.u),"l"(m.u),"l"(d.u));}
 if constexpr(O==2)asm volatile("max.ftz.f32 %0,%1,%2,%3;":"=f"(b.f.x):"f"(a.f.x),"f"(ma),"f"(mb));
 if constexpr(O==3){uint16_t packed;
  asm volatile("cvt.rn.satfinite.e4m3x2.f32 %0,%1,%2;":"=h"(packed):"f"(a.f.x),"f"(a.f.y));
  b.f.x=__uint_as_float(uint32_t(packed));}
 return b.u;
}
template<int O> __device__ __forceinline__ void body(uint64_t(&x)[8],int iterations,float mul,float add,float ma,float mb){
 #pragma unroll 1
 for(int it=0;it<iterations;it++){
  #pragma unroll
  for(int k=0;k<(O==0?64:128);k++)x[k%8]=step<O>(x[k%8],mul,add,ma,mb);
 }
}
template<int A,int B> __global__ void fp8_overlap(const uint64_t* in,uint64_t* out,uint64_t* clocks,
                                                 int iterations,int mask,float mul,float add,float ma,float mb){
 int warp=threadIdx.x/32,group=warp/4;
 uint64_t x[8];
 #pragma unroll
 for(int j=0;j<8;j++)x[j]=in[threadIdx.x*8+j];
 if(threadIdx.x%32==0){clocks[warp*2]=0;clocks[warp*2+1]=0;}
 __syncthreads();
 if(group<2 && (mask&(1<<group))){
  uint64_t begin,end;asm volatile("mov.u64 %0,%%clock64;":"=l"(begin)::"memory");
  if(group==0)body<A>(x,iterations,mul,add,ma,mb);else body<B>(x,iterations,mul,add,ma,mb);
  #pragma unroll
  for(int j=0;j<8;j++)asm volatile("st.global.u64 [%0],%1;"::"l"(out+threadIdx.x*8+j),"l"(x[j]):"memory");
  asm volatile("mov.u64 %0,%%clock64;":"=l"(end)::"memory");
  if(threadIdx.x%32==0){clocks[warp*2]=begin;clocks[warp*2+1]=end;}
 }else{
  #pragma unroll
  for(int j=0;j<8;j++)out[threadIdx.x*8+j]=x[j];
 }
}
template<int A,int B> void run(uint64_t* in,uint64_t* out,uint64_t* clocks){
#ifdef PORT_DRIVER
 char name[128];snprintf(name,sizeof(name),"_Z11fp8_overlapILi%dELi%dEEvPKmPmS2_iiffff",A,B);
 CUfunction fn;dk(cuModuleGetFunction(&fn,module,name));dk(cuFuncSetAttribute(fn,CU_FUNC_ATTRIBUTE_MAX_DYNAMIC_SHARED_SIZE_BYTES,179632));
#else
 ck(cudaFuncSetAttribute(fp8_overlap<A,B>,cudaFuncAttributeMaxDynamicSharedMemorySize,179632));
#endif
 for(int sweep=0;sweep<2;sweep++)for(int m=0;m<3;m++){
  int mask=sweep?3-m:m+1;
  for(int iterations:{128,512,2048}){
   const char* count=getenv("FP8_FMA_KEPT");if(!count){fprintf(stderr,"FMA count required\n");exit(8);}
   int kept=atoi(count);if(kept<0||kept>128||kept%32)exit(8);
   const char* cvt_count=getenv("FP8_CVT_KEPT");if(!cvt_count)exit(8);
   int cvt_kept=atoi(cvt_count);if(cvt_kept!=0&&cvt_kept!=128)exit(8);
   Bits expected[4][8];
   for(int op=0;op<4;op++)for(int j=0;j<8;j++){
    expected[op][j].f=make_float2(j+1,j+2);
    if(op==0)for(int k=0;k<iterations*8;k++)expected[op][j].f.x=exp2f(-expected[op][j].f.x);
    if(op==3&&cvt_kept){uint32_t v=encode(float(j+2));memcpy(&expected[op][j].f.x,&v,4);}
    if(op==1){expected[op][j].f.x+=iterations*(kept/8);expected[op][j].f.y+=iterations*(kept/8);}
   }
   std::vector<uint64_t> spans,group_spans[2],digests,last_output;float max_error=0;
   for(int rep=0;rep<20;rep++){
#ifdef PORT_DRIVER
    float mul=1,add=1,ma=0,mb=-1;void* args[]={&in,&out,&clocks,&iterations,&mask,&mul,&add,&ma,&mb};
    dk(cuLaunchKernel(fn,1,1,1,512,1,1,179632,nullptr,args,nullptr));
#else
    fp8_overlap<A,B><<<1,512,179632>>>(in,out,clocks,iterations,mask,1,1,0,-1);
#endif
    ck(cudaDeviceSynchronize());
    std::vector<uint64_t> got(512*8),times(32);ck(cudaMemcpy(got.data(),out,got.size()*8,cudaMemcpyDeviceToHost));ck(cudaMemcpy(times.data(),clocks,32*8,cudaMemcpyDeviceToHost));
    for(int t=0;t<512;t++)for(int j=0;j<8;j++){
     int g=t/128;Bits want;want.f=make_float2(j+1,j+2);
     if(g<2&&(mask&(1<<g)))want=expected[g==0?A:B][j];
     Bits value{got[t*8+j]};float err=fmaxf(fabsf(value.f.x-want.f.x),fabsf(value.f.y-want.f.y));max_error=fmaxf(max_error,err);
     if((g<2&&(mask&(1<<g))&&(g==0?A:B)==3)?value.u!=want.u:(!std::isfinite(value.f.x)||!std::isfinite(value.f.y)||err>1e-6f)){fprintf(stderr,"Incorrect A%d B%d mask%d thread%d j%d err%g\n",A,B,mask,t,j,err);exit(2);}
    }
    uint64_t digest=1469598103934665603ull;for(auto v:got)digest=(digest^v)*1099511628211ull;
    digests.push_back(digest);last_output=got;
    uint64_t start=~uint64_t(0),end=0;
    for(int g=0;g<2;g++)if(mask&(1<<g)){
     uint64_t gs=~uint64_t(0),ge=0;
     for(int w=g*4;w<(g+1)*4;w++){
      if(!times[w*2]||times[w*2+1]<=times[w*2]){fprintf(stderr,"Invalid active timestamps\n");exit(3);}
      gs=std::min(gs,times[w*2]);ge=std::max(ge,times[w*2+1]);
     }
     start=std::min(start,gs);end=std::max(end,ge);if(rep>=10)group_spans[g].push_back(ge-gs);
    }
    for(int w=0;w<16;w++)if(w/4>=2||!(mask&(1<<(w/4))))if(times[w*2]||times[w*2+1]){fprintf(stderr,"Inactive timer\n");exit(4);}
    if(rep>=10)spans.push_back(end-start);
   }
   auto raw_spans=spans;
   std::sort(spans.begin(),spans.end());auto minimum=[](std::vector<uint64_t> v){return v.empty()?uint64_t(0):*std::min_element(v.begin(),v.end());};
   const char* directory=getenv("FP8_ROTATION_OUTPUT_DIR");if(!directory){fprintf(stderr,"Output directory required\n");exit(8);}
   std::string name="b"+std::to_string(B)+"_s"+std::to_string(sweep)+"_m"+std::to_string(mask)+"_n"+std::to_string(iterations)+".bin";
   std::ofstream output(std::string(directory)+"/"+name,std::ios::binary);
   output.write(reinterpret_cast<const char*>(last_output.data()),last_output.size()*sizeof(uint64_t));
   if(!output){fprintf(stderr,"Output dump failed\n");exit(9);}output.close();
   printf("{\"a\":%d,\"b\":%d,\"sweep\":%d,\"mask\":%d,\"iterations\":%d,\"min_cycles\":%llu,\"median_cycles\":%llu,\"a_min\":%llu,\"b_min\":%llu,\"max_abs_error\":%.9g,\"output_file\":\"%s\"",A,B,sweep,mask,iterations,(unsigned long long)spans[0],(unsigned long long)spans[5],(unsigned long long)minimum(group_spans[0]),(unsigned long long)minimum(group_spans[1]),max_error,name.c_str());
   auto print_array=[](const char* label,const std::vector<uint64_t>& v){printf(",\"%s\":[",label);for(size_t i=0;i<v.size();i++)printf("%s%llu",i?",":"",(unsigned long long)v[i]);printf("]");};
   print_array("samples",raw_spans);print_array("a_samples",group_spans[0]);print_array("b_samples",group_spans[1]);print_array("launch_output_digests",digests);printf("}\n");fflush(stdout);
  }
 }
}
int main(int argc,char** argv){uint64_t *in,*out,*clocks;ck(cudaMalloc(&in,512*8*8));ck(cudaMalloc(&out,512*8*8));ck(cudaMalloc(&clocks,32*8));
#ifdef PORT_DRIVER
 if(argc!=2){fprintf(stderr,"Expected audited cubin path\n");return 1;}dk(cuModuleLoad(&module,argv[1]));
#endif
 std::vector<uint64_t> h(512*8);for(int t=0;t<512;t++)for(int j=0;j<8;j++){Bits x;x.f=make_float2(j+1,j+2);h[t*8+j]=x.u;}ck(cudaMemcpy(in,h.data(),h.size()*8,cudaMemcpyHostToDevice));
 run<3,1>(in,out,clocks);
 ck(cudaFree(in));ck(cudaFree(out));ck(cudaFree(clocks));
#ifdef PORT_DRIVER
 dk(cuModuleUnload(module));
#endif
}
